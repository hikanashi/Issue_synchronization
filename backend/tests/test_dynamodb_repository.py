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

from app.domain import AttachmentMeta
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

    def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self.last_update_kwargs = kwargs
        if self.fail_code:
            raise _FakeClientError({"Error": {"Code": self.fail_code}}, "UpdateItem")
        if self.attachment is None:
            return {}
        return {"Attributes": {"attachment": self.attachment.to_dict()}}


class _FakeDdbResource:
    def __init__(self, table: _FakeRequestsTable) -> None:
        self._table = table

    def Table(self, _name: str) -> _FakeRequestsTable:
        return self._table


class DynamoDBRepositoryAttachmentTestCase(unittest.TestCase):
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
