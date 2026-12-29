"""Unit tests for DynamoDBRepository expression safety without requiring botocore installed."""

from __future__ import annotations

import re
import sys
import types
import unittest
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.domain import AttachmentMeta, CustomerRequestRecord
from app.repositories.store import DynamoDBRepository


class _FakeClientError(Exception):
    def __init__(self, error_response: dict[str, Any], operation_name: str) -> None:
        super().__init__(f"{operation_name}: {error_response}")
        self.response = error_response
        self.operation_name = operation_name


def _install_botocore_stub() -> tuple[Any, Any]:
    prev_botocore = sys.modules.get("botocore")
    prev_exceptions = sys.modules.get("botocore.exceptions")
    fake_botocore = types.ModuleType("botocore")
    fake_exceptions = types.ModuleType("botocore.exceptions")
    fake_exceptions.ClientError = _FakeClientError  # type: ignore[attr-defined]
    fake_botocore.exceptions = fake_exceptions  # type: ignore[attr-defined]
    sys.modules["botocore"] = fake_botocore
    sys.modules["botocore.exceptions"] = fake_exceptions
    return prev_botocore, prev_exceptions


def _restore_botocore_stub(prev_botocore: Any, prev_exceptions: Any) -> None:
    if prev_botocore is None:
        sys.modules.pop("botocore", None)
    else:
        sys.modules["botocore"] = prev_botocore
    if prev_exceptions is None:
        sys.modules.pop("botocore.exceptions", None)
    else:
        sys.modules["botocore.exceptions"] = prev_exceptions


class _FakeRequestsTable:
    def __init__(self, *, attachment: AttachmentMeta | None = None, fail_code: str | None = None) -> None:
        self.attachment = attachment
        self.fail_code = fail_code
        self.last_update_kwargs: dict[str, Any] = {}
        self.last_put_kwargs: dict[str, Any] = {}
        self.last_delete_kwargs: dict[str, Any] = {}
        self.last_get_kwargs: dict[str, Any] = {}
        self.item_response: dict[str, Any] = {}

    def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self.last_update_kwargs = kwargs
        if self.fail_code:
            raise _FakeClientError({"Error": {"Code": self.fail_code}}, "UpdateItem")
        if self.attachment is None:
            return {}
        return {"Attributes": {"attachment": self.attachment.to_dict()}}

    def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self.last_put_kwargs = kwargs
        if self.fail_code:
            raise _FakeClientError({"Error": {"Code": self.fail_code}}, "PutItem")
        return {}

    def delete_item(self, **kwargs: Any) -> dict[str, Any]:
        self.last_delete_kwargs = kwargs
        if self.fail_code:
            raise _FakeClientError({"Error": {"Code": self.fail_code}}, "DeleteItem")
        return {}

    def get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.last_get_kwargs = kwargs
        return self.item_response


class _FakeDdbResource:
    def __init__(self, table: _FakeRequestsTable) -> None:
        self._table = table

    def Table(self, _name: str) -> _FakeRequestsTable:
        return self._table


class DynamoDBRepositoryAttachmentTestCase(unittest.TestCase):
    def test_pending_merged_pr_reads_consistent_item_and_discards_expired_item(self) -> None:
        prev = _install_botocore_stub()
        try:
            table = _FakeRequestsTable()
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )
            table.item_response = {
                "Item": {
                    "record_type": "pending_merged_pr",
                    "merged_pr_number": 12,
                    "expires_at": 4_102_444_800,
                }
            }

            self.assertEqual(repo.get_pending_merged_pr_number(101), 12)
            self.assertTrue(table.last_get_kwargs["ConsistentRead"])

            table.item_response = {
                "Item": {
                    "record_type": "pending_merged_pr",
                    "merged_pr_number": 12,
                    "expires_at": 0,
                }
            }
            self.assertIsNone(repo.get_pending_merged_pr_number(101))
            self.assertEqual(
                table.last_delete_kwargs["ConditionExpression"],
                "#record_type = :record_type AND #merged_pr_number = :pr",
            )
        finally:
            _restore_botocore_stub(*prev)

    def test_pending_merged_pr_expressions_alias_attribute_names(self) -> None:
        prev = _install_botocore_stub()
        try:
            table = _FakeRequestsTable()
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )

            repo.save_pending_merged_pr_number(101, 12)
            update = table.last_update_kwargs
            self.assertEqual(update["Key"], {"request_id": "pending-merged-pr#101"})
            self.assertEqual(
                update["ExpressionAttributeNames"],
                {
                    "#record_type": "record_type",
                    "#merged_pr_number": "merged_pr_number",
                    "#expires_at": "expires_at",
                },
            )
            for name in ("record_type", "merged_pr_number", "expires_at"):
                self.assertNotRegex(
                    update["UpdateExpression"] + update["ConditionExpression"],
                    rf"(?<![#A-Za-z0-9_:]){name}(?![A-Za-z0-9_])",
                )

            repo.delete_pending_merged_pr_number(101, 12)
            delete = table.last_delete_kwargs
            self.assertEqual(
                delete["ExpressionAttributeNames"],
                {
                    "#record_type": "record_type",
                    "#merged_pr_number": "merged_pr_number",
                },
            )
            self.assertIn("#record_type", delete["ConditionExpression"])
            self.assertIn("#merged_pr_number", delete["ConditionExpression"])
        finally:
            _restore_botocore_stub(*prev)

    def test_save_request_if_version_uses_revision_condition(self) -> None:
        prev = _install_botocore_stub()
        try:
            table = _FakeRequestsTable()
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )
            record = CustomerRequestRecord(
                request_id="req_101",
                title="Versioned request",
                category_id="feature",
                status="open",
                github_issue_number=101,
                github_state="open",
                form_answers={},
                customer_markdown="",
                created_by_email="",
                created_by_name="",
                source="portal",
                revision=4,
            )

            self.assertTrue(repo.save_request_if_version(record, expected_revision=4))
            kwargs = table.last_put_kwargs
            self.assertEqual(kwargs["Item"]["revision"], 5)
            self.assertEqual(
                kwargs["ConditionExpression"],
                "attribute_exists(request_id) AND #revision = :expected",
            )
            self.assertEqual(kwargs["ExpressionAttributeNames"], {"#revision": "revision"})
            self.assertEqual(kwargs["ExpressionAttributeValues"], {":expected": 4})
        finally:
            _restore_botocore_stub(*prev)

    def test_save_request_if_version_returns_false_on_conflict(self) -> None:
        prev = _install_botocore_stub()
        try:
            table = _FakeRequestsTable(fail_code="ConditionalCheckFailedException")
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )
            record = CustomerRequestRecord(
                request_id="req_101",
                title="Legacy request",
                category_id="feature",
                status="open",
                github_issue_number=101,
                github_state="open",
                form_answers={},
                customer_markdown="",
                created_by_email="",
                created_by_name="",
                source="portal",
            )

            self.assertFalse(repo.save_request_if_version(record, expected_revision=0))
            self.assertEqual(
                table.last_put_kwargs["ConditionExpression"],
                "attribute_exists(request_id) AND "
                "(attribute_not_exists(#revision) OR #revision = :expected)",
            )
        finally:
            _restore_botocore_stub(*prev)

    def test_atomic_request_update_increments_revision(self) -> None:
        prev = _install_botocore_stub()
        try:
            table = _FakeRequestsTable()
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )

            repo.update_request_comment_count("req_101", 2, "2026-01-01T00:00:00Z")

            kwargs = table.last_update_kwargs
            self.assertIn("#revision", kwargs["UpdateExpression"])
            self.assertEqual(kwargs["ExpressionAttributeNames"], {"#revision": "revision"})
            self.assertEqual(kwargs["ExpressionAttributeValues"][":zero"], 0)
            self.assertEqual(kwargs["ExpressionAttributeValues"][":one"], 1)
        finally:
            _restore_botocore_stub(*prev)

    def test_set_request_body_sync_pending_aliases_attribute_names(self) -> None:
        prev = _install_botocore_stub()
        try:
            table = _FakeRequestsTable()
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )

            repo.set_request_body_sync_pending("req_123", False)

            kwargs = table.last_update_kwargs
            self.assertEqual(kwargs["Key"], {"request_id": "req_123"})
            self.assertEqual(
                kwargs["ExpressionAttributeNames"],
                {
                    "#body_sync_pending": "github_body_sync_pending",
                    "#request_id": "request_id",
                },
            )
            self.assertIn("#body_sync_pending", kwargs["UpdateExpression"])
            self.assertIn("#request_id", kwargs["ConditionExpression"])
            self.assertEqual(
                kwargs["ExpressionAttributeValues"],
                {":pending": False},
            )
        finally:
            _restore_botocore_stub(*prev)

    def test_consume_issued_attachment_escapes_reserved_keyword_consumed(self) -> None:
        prev = _install_botocore_stub()
        try:
            att = AttachmentMeta(
                attachment_id="att123",
                filename="shot.png",
                content_type="image/png",
                s3_key="uploads/att123/shot.png",
                size_bytes=512,
            )
            table = _FakeRequestsTable(attachment=att)
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )

            consumed = repo.consume_issued_attachment("att123", owner_sub="sub-user")
            self.assertEqual(consumed, att)

            kwargs = table.last_update_kwargs
            self.assertEqual(kwargs["Key"], {"request_id": "att#att123"})
            self.assertEqual(
                kwargs["ExpressionAttributeNames"],
                {
                    "#consumed": "consumed",
                    "#record_type": "record_type",
                    "#owner_sub": "owner_sub",
                },
            )
            # Ensure bare reserved keyword `consumed` (without `#`) is never used in expressions
            self.assertIsNone(re.search(r"(?<![#:])\bconsumed\b", kwargs["UpdateExpression"]))
            self.assertIsNone(re.search(r"(?<![#:])\bconsumed\b", kwargs["ConditionExpression"]))
            self.assertIn("#consumed", kwargs["UpdateExpression"])
            self.assertIn("#consumed", kwargs["ConditionExpression"])
        finally:
            _restore_botocore_stub(*prev)

    def test_consume_issued_attachment_returns_none_on_conditional_check_failure(self) -> None:
        prev = _install_botocore_stub()
        try:
            table = _FakeRequestsTable(fail_code="ConditionalCheckFailedException")
            repo = DynamoDBRepository(
                requests_table_name="req",
                comments_table_name="cmt",
                milestones_table_name="ms",
                dynamodb_resource=_FakeDdbResource(table),
            )
            result = repo.consume_issued_attachment("att123", owner_sub="sub-other")
            self.assertIsNone(result)
        finally:
            _restore_botocore_stub(*prev)


if __name__ == "__main__":
    unittest.main()
