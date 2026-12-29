"""Repository implementations for DynamoDB and in-memory testing."""

from __future__ import annotations

import time
from threading import RLock
from typing import Any, Protocol

from app.domain import (
    AttachmentMeta,
    CommentRecord,
    CustomerRequestRecord,
    IssuedAttachmentRecord,
    MilestoneRecord,
)


def _matches_status_filter(
    rec: CustomerRequestRecord, status_filter: str | None
) -> bool:
    if not status_filter:
        return True
    effective_status = rec.effective_status
    is_released = effective_status == "released"
    is_not_planned = effective_status == "not_planned"
    is_closed = rec.is_closed

    if status_filter == "active":
        return not is_closed
    if status_filter in ("closed_all", "closed"):
        return is_closed
    if status_filter in ("released", "completed"):
        return is_released
    if status_filter == "not_planned":
        return is_not_planned
    return rec.status == status_filter and not is_closed


class PortalRepository(Protocol):
    def save_request(self, record: CustomerRequestRecord) -> None: ...

    def save_request_if_version(
        self, record: CustomerRequestRecord, expected_revision: int
    ) -> bool: ...

    def create_request_if_absent(self, record: CustomerRequestRecord) -> bool: ...

    def get_request(self, request_id: str) -> CustomerRequestRecord | None: ...

    def get_request_by_issue_number(self, issue_number: int) -> CustomerRequestRecord | None: ...

    def get_pending_merged_pr_number(self, issue_number: int) -> int | None: ...

    def save_pending_merged_pr_number(self, issue_number: int, pr_number: int) -> None: ...

    def delete_pending_merged_pr_number(self, issue_number: int, pr_number: int) -> None: ...

    def update_request_comment_count(
        self, request_id: str, comment_count: int, updated_at: str
    ) -> None: ...

    def set_request_body_sync_pending(self, request_id: str, pending: bool) -> None: ...

    def update_request_milestone(
        self,
        request_id: str,
        milestone_id: int | None,
        milestone_title: str | None,
        milestone_due_on: str | None,
        updated_at: str,
    ) -> None: ...

    def set_request_visibility(
        self, request_id: str, is_visible: bool, updated_at: str
    ) -> None: ...

    def list_visible_requests(
        self,
        *,
        category_id: str | None = None,
        milestone_id: int | None = None,
        unassigned_milestone: bool = False,
        status: str | None = None,
        query: str | None = None,
        consistent_read: bool = False,
    ) -> list[CustomerRequestRecord]: ...

    def save_comment(self, comment: CommentRecord) -> None: ...

    def list_comments(self, request_id: str) -> list[CommentRecord]: ...

    def get_comment_by_github_id(self, github_comment_id: int) -> CommentRecord | None: ...

    def delete_comment(self, request_id: str, sort_key: str) -> None: ...

    def save_milestone(self, milestone: MilestoneRecord) -> None: ...

    def list_milestones(self) -> list[MilestoneRecord]: ...

    def delete_milestone(self, milestone_id: int) -> None: ...

    def save_issued_attachment(self, record: IssuedAttachmentRecord) -> None: ...

    def consume_issued_attachment(
        self, attachment_id: str, owner_sub: str
    ) -> AttachmentMeta | None: ...


class InMemoryRepository:
    """In-memory repository for unit/integration testing and local offline runs."""

    def __init__(self) -> None:
        self._requests: dict[str, CustomerRequestRecord] = {}
        self._request_lock = RLock()
        self._pending_merged_prs: dict[int, tuple[int, int]] = {}
        self._comments: dict[str, dict[str, CommentRecord]] = {}
        self._milestones: dict[int, MilestoneRecord] = {}
        self._issued_attachments: dict[str, IssuedAttachmentRecord] = {}

    def save_request(self, record: CustomerRequestRecord) -> None:
        with self._request_lock:
            existing = self._requests.get(record.request_id)
            saved = CustomerRequestRecord.from_dict(record.to_dict())
            if existing is not None:
                saved.revision = existing.revision + 1
            self._requests[record.request_id] = saved

    def save_request_if_version(
        self, record: CustomerRequestRecord, expected_revision: int
    ) -> bool:
        with self._request_lock:
            existing = self._requests.get(record.request_id)
            if existing is None or existing.revision != expected_revision:
                return False
            saved = CustomerRequestRecord.from_dict(record.to_dict())
            saved.revision = expected_revision + 1
            self._requests[record.request_id] = saved
            return True

    def create_request_if_absent(self, record: CustomerRequestRecord) -> bool:
        with self._request_lock:
            if record.request_id in self._requests:
                return False
            self._requests[record.request_id] = CustomerRequestRecord.from_dict(record.to_dict())
            return True

    def get_request(self, request_id: str) -> CustomerRequestRecord | None:
        with self._request_lock:
            rec = self._requests.get(request_id)
            return CustomerRequestRecord.from_dict(rec.to_dict()) if rec else None

    def get_request_by_issue_number(self, issue_number: int) -> CustomerRequestRecord | None:
        with self._request_lock:
            for rec in self._requests.values():
                if rec.github_issue_number == issue_number:
                    return CustomerRequestRecord.from_dict(rec.to_dict())
            return None

    def get_pending_merged_pr_number(self, issue_number: int) -> int | None:
        with self._request_lock:
            pending = self._pending_merged_prs.get(issue_number)
            if pending is None:
                return None
            pr_number, expires_at = pending
            if expires_at <= int(time.time()):
                del self._pending_merged_prs[issue_number]
                return None
            return pr_number

    def save_pending_merged_pr_number(self, issue_number: int, pr_number: int) -> None:
        with self._request_lock:
            current = self._pending_merged_prs.get(issue_number)
            now = int(time.time())
            if current is None or current[1] <= now:
                self._pending_merged_prs[issue_number] = (
                    pr_number,
                    now + 30 * 24 * 60 * 60,
                )
            elif current[0] <= pr_number:
                self._pending_merged_prs[issue_number] = (
                    pr_number,
                    now + 30 * 24 * 60 * 60,
                )

    def delete_pending_merged_pr_number(self, issue_number: int, pr_number: int) -> None:
        with self._request_lock:
            if self.get_pending_merged_pr_number(issue_number) == pr_number:
                del self._pending_merged_prs[issue_number]

    def update_request_comment_count(
        self, request_id: str, comment_count: int, updated_at: str
    ) -> None:
        with self._request_lock:
            rec = self._requests.get(request_id)
            if rec is None:
                return
            rec.comment_count = comment_count
            rec.updated_at = updated_at
            rec.revision += 1

    def set_request_body_sync_pending(self, request_id: str, pending: bool) -> None:
        rec = self._requests.get(request_id)
        if rec is None:
            return
        rec.github_body_sync_pending = pending

    def update_request_milestone(
        self,
        request_id: str,
        milestone_id: int | None,
        milestone_title: str | None,
        milestone_due_on: str | None,
        updated_at: str,
    ) -> None:
        with self._request_lock:
            rec = self._requests.get(request_id)
            if rec is None:
                return
            rec.milestone_id = milestone_id
            rec.milestone_title = milestone_title
            rec.milestone_due_on = milestone_due_on
            rec.updated_at = updated_at
            rec.revision += 1

    def set_request_visibility(
        self, request_id: str, is_visible: bool, updated_at: str
    ) -> None:
        with self._request_lock:
            rec = self._requests.get(request_id)
            if rec is None:
                return
            rec.is_visible = is_visible
            rec.updated_at = updated_at
            rec.revision += 1

    def list_visible_requests(
        self,
        *,
        category_id: str | None = None,
        milestone_id: int | None = None,
        unassigned_milestone: bool = False,
        status: str | None = None,
        query: str | None = None,
        consistent_read: bool = False,
    ) -> list[CustomerRequestRecord]:
        results: list[CustomerRequestRecord] = []
        q_lower = query.strip().lower() if query else ""
        for rec in self._requests.values():
            if not rec.is_visible:
                continue
            if category_id and rec.category_id != category_id:
                continue
            if unassigned_milestone and rec.milestone_id is not None:
                continue
            if milestone_id is not None and rec.milestone_id != milestone_id:
                continue
            if status and not _matches_status_filter(rec, status):
                continue
            if q_lower and (
                q_lower not in rec.title.lower()
                and q_lower not in rec.customer_markdown.lower()
            ):
                continue
            results.append(CustomerRequestRecord.from_dict(rec.to_dict()))
        results.sort(key=lambda r: r.created_at, reverse=True)
        return results

    def save_comment(self, comment: CommentRecord) -> None:
        bucket = self._comments.setdefault(comment.request_id, {})
        existing_keys = [k for k, v in bucket.items() if v.comment_id == comment.comment_id]
        for k in existing_keys:
            del bucket[k]
        bucket[comment.sort_key] = CommentRecord.from_dict(comment.to_dict())

    def list_comments(self, request_id: str) -> list[CommentRecord]:
        bucket = self._comments.get(request_id, {})
        items = [CommentRecord.from_dict(c.to_dict()) for c in bucket.values()]
        items.sort(key=lambda c: c.sort_key)
        return items

    def get_comment_by_github_id(self, github_comment_id: int) -> CommentRecord | None:
        for bucket in self._comments.values():
            for c in bucket.values():
                if c.github_comment_id == github_comment_id:
                    return CommentRecord.from_dict(c.to_dict())
        return None

    def delete_comment(self, request_id: str, sort_key: str) -> None:
        bucket = self._comments.get(request_id, {})
        bucket.pop(sort_key, None)

    def save_milestone(self, milestone: MilestoneRecord) -> None:
        self._milestones[milestone.milestone_id] = MilestoneRecord.from_dict(milestone.to_dict())

    def list_milestones(self) -> list[MilestoneRecord]:
        items = [MilestoneRecord.from_dict(m.to_dict()) for m in self._milestones.values()]
        items.sort(key=lambda m: (m.due_on or "9999-99-99", m.title))
        return items

    def delete_milestone(self, milestone_id: int) -> None:
        self._milestones.pop(milestone_id, None)

    def save_issued_attachment(self, record: IssuedAttachmentRecord) -> None:
        self._issued_attachments[record.attachment.attachment_id] = IssuedAttachmentRecord.from_dict(
            record.to_dict()
        )

    def consume_issued_attachment(
        self, attachment_id: str, owner_sub: str
    ) -> AttachmentMeta | None:
        rec = self._issued_attachments.get(attachment_id)
        if rec is None or rec.consumed or rec.owner_sub != owner_sub:
            return None
        rec.consumed = True
        return AttachmentMeta.from_dict(rec.attachment.to_dict())


class DynamoDBRepository:
    """Amazon DynamoDB implementation using 3 pay-per-request tables."""

    ISSUE_NUMBER_GSI = "github_issue_number-index"
    GH_COMMENT_ID_GSI = "github_comment_id-index"

    def __init__(
        self,
        *,
        requests_table_name: str,
        comments_table_name: str,
        milestones_table_name: str,
        region: str = "ap-northeast-1",
        endpoint_url: str = "",
        dynamodb_resource: Any | None = None,
    ) -> None:
        self.requests_table_name = requests_table_name
        self.comments_table_name = comments_table_name
        self.milestones_table_name = milestones_table_name
        self.region = region
        self.endpoint_url = endpoint_url.strip()
        self._ddb = dynamodb_resource

    @property
    def ddb(self) -> Any:
        if self._ddb is None:
            import boto3

            self._ddb = boto3.resource(
                "dynamodb",
                region_name=self.region,
                endpoint_url=self.endpoint_url or None,
            )
        return self._ddb

    @property
    def requests_table(self) -> Any:
        return self.ddb.Table(self.requests_table_name)

    @property
    def comments_table(self) -> Any:
        return self.ddb.Table(self.comments_table_name)

    @property
    def milestones_table(self) -> Any:
        return self.ddb.Table(self.milestones_table_name)

    @staticmethod
    def _is_request_item(item: dict[str, Any]) -> bool:
        return item.get("record_type") not in {"issued_attachment", "pending_merged_pr"}

    def save_request(self, record: CustomerRequestRecord) -> None:
        item = {k: v for k, v in record.to_dict().items() if v is not None}
        self.requests_table.put_item(Item=item)

    def save_request_if_version(
        self, record: CustomerRequestRecord, expected_revision: int
    ) -> bool:
        from botocore.exceptions import ClientError

        item = {k: v for k, v in record.to_dict().items() if v is not None}
        item["revision"] = expected_revision + 1
        condition = "attribute_exists(request_id) AND #revision = :expected"
        values: dict[str, Any] = {":expected": expected_revision}
        if expected_revision == 0:
            condition = (
                "attribute_exists(request_id) AND "
                "(attribute_not_exists(#revision) OR #revision = :expected)"
            )
        try:
            self.requests_table.put_item(
                Item=item,
                ConditionExpression=condition,
                ExpressionAttributeNames={"#revision": "revision"},
                ExpressionAttributeValues=values,
            )
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise

    def create_request_if_absent(self, record: CustomerRequestRecord) -> bool:
        from botocore.exceptions import ClientError

        item = {k: v for k, v in record.to_dict().items() if v is not None}
        try:
            self.requests_table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(request_id)",
            )
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise

    def get_request(self, request_id: str) -> CustomerRequestRecord | None:
        resp = self.requests_table.get_item(
            Key={"request_id": request_id},
            ConsistentRead=True,
        )
        item = resp.get("Item")
        if not item or not self._is_request_item(item):
            return None
        return CustomerRequestRecord.from_dict(item)

    @staticmethod
    def _pending_merged_pr_key(issue_number: int) -> dict[str, str]:
        return {"request_id": f"pending-merged-pr#{issue_number}"}

    def get_pending_merged_pr_number(self, issue_number: int) -> int | None:
        resp = self.requests_table.get_item(
            Key=self._pending_merged_pr_key(issue_number),
            ConsistentRead=True,
        )
        item = resp.get("Item")
        if not item or item.get("record_type") != "pending_merged_pr":
            return None
        if int(item.get("expires_at", 0)) <= int(time.time()):
            self.delete_pending_merged_pr_number(issue_number, int(item["merged_pr_number"]))
            return None
        return int(item["merged_pr_number"])

    def save_pending_merged_pr_number(self, issue_number: int, pr_number: int) -> None:
        from botocore.exceptions import ClientError

        try:
            self.requests_table.update_item(
                Key=self._pending_merged_pr_key(issue_number),
                UpdateExpression=(
                    "SET #record_type = :record_type, #merged_pr_number = :pr, "
                    "#expires_at = :expires_at"
                ),
                ConditionExpression=(
                    "attribute_not_exists(#merged_pr_number) OR #merged_pr_number <= :pr "
                    "OR #expires_at < :now"
                ),
                ExpressionAttributeNames={
                    "#record_type": "record_type",
                    "#merged_pr_number": "merged_pr_number",
                    "#expires_at": "expires_at",
                },
                ExpressionAttributeValues={
                    ":record_type": "pending_merged_pr",
                    ":pr": pr_number,
                    ":expires_at": int(time.time()) + 30 * 24 * 60 * 60,
                    ":now": int(time.time()),
                },
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def delete_pending_merged_pr_number(self, issue_number: int, pr_number: int) -> None:
        from botocore.exceptions import ClientError

        try:
            self.requests_table.delete_item(
                Key=self._pending_merged_pr_key(issue_number),
                ConditionExpression=(
                    "#record_type = :record_type AND #merged_pr_number = :pr"
                ),
                ExpressionAttributeNames={
                    "#record_type": "record_type",
                    "#merged_pr_number": "merged_pr_number",
                },
                ExpressionAttributeValues={
                    ":record_type": "pending_merged_pr",
                    ":pr": pr_number,
                },
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def get_request_by_issue_number(self, issue_number: int) -> CustomerRequestRecord | None:
        from boto3.dynamodb.conditions import Key

        resp = self.requests_table.query(
            IndexName=self.ISSUE_NUMBER_GSI,
            KeyConditionExpression=Key("github_issue_number").eq(issue_number),
            Limit=1,
        )
        items = resp.get("Items") or []
        if not items or not self._is_request_item(items[0]):
            return None
        return CustomerRequestRecord.from_dict(items[0])

    def update_request_comment_count(
        self, request_id: str, comment_count: int, updated_at: str
    ) -> None:
        from botocore.exceptions import ClientError

        try:
            self.requests_table.update_item(
                Key={"request_id": request_id},
                UpdateExpression=(
                    "SET comment_count = :cc, updated_at = :ua, "
                    "#revision = if_not_exists(#revision, :zero) + :one"
                ),
                ConditionExpression="attribute_exists(request_id)",
                ExpressionAttributeNames={"#revision": "revision"},
                ExpressionAttributeValues={
                    ":cc": comment_count,
                    ":ua": updated_at,
                    ":zero": 0,
                    ":one": 1,
                },
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def set_request_body_sync_pending(self, request_id: str, pending: bool) -> None:
        from botocore.exceptions import ClientError

        try:
            self.requests_table.update_item(
                Key={"request_id": request_id},
                UpdateExpression="SET #body_sync_pending = :pending",
                ConditionExpression="attribute_exists(#request_id)",
                ExpressionAttributeNames={
                    "#body_sync_pending": "github_body_sync_pending",
                    "#request_id": "request_id",
                },
                ExpressionAttributeValues={":pending": pending},
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def update_request_milestone(
        self,
        request_id: str,
        milestone_id: int | None,
        milestone_title: str | None,
        milestone_due_on: str | None,
        updated_at: str,
    ) -> None:
        from botocore.exceptions import ClientError

        try:
            if milestone_id is None:
                self.requests_table.update_item(
                    Key={"request_id": request_id},
                    UpdateExpression=(
                        "SET updated_at = :ua, "
                        "#revision = if_not_exists(#revision, :zero) + :one "
                        "REMOVE milestone_id, milestone_title, milestone_due_on"
                    ),
                    ConditionExpression="attribute_exists(request_id)",
                    ExpressionAttributeNames={"#revision": "revision"},
                    ExpressionAttributeValues={
                        ":ua": updated_at,
                        ":zero": 0,
                        ":one": 1,
                    },
                )
            else:
                set_parts = [
                    "milestone_id = :mid",
                    "updated_at = :ua",
                    "#revision = if_not_exists(#revision, :zero) + :one",
                ]
                values: dict[str, Any] = {
                    ":mid": milestone_id,
                    ":ua": updated_at,
                    ":zero": 0,
                    ":one": 1,
                }
                remove_parts: list[str] = []
                if milestone_title is not None:
                    set_parts.append("milestone_title = :mt")
                    values[":mt"] = milestone_title
                else:
                    remove_parts.append("milestone_title")
                if milestone_due_on is not None:
                    set_parts.append("milestone_due_on = :md")
                    values[":md"] = milestone_due_on
                else:
                    remove_parts.append("milestone_due_on")
                expr = f"SET {', '.join(set_parts)}"
                if remove_parts:
                    expr += f" REMOVE {', '.join(remove_parts)}"
                self.requests_table.update_item(
                    Key={"request_id": request_id},
                    UpdateExpression=expr,
                    ConditionExpression="attribute_exists(request_id)",
                    ExpressionAttributeNames={"#revision": "revision"},
                    ExpressionAttributeValues=values,
                )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def set_request_visibility(
        self, request_id: str, is_visible: bool, updated_at: str
    ) -> None:
        from botocore.exceptions import ClientError

        try:
            self.requests_table.update_item(
                Key={"request_id": request_id},
                UpdateExpression=(
                    "SET is_visible = :vis, updated_at = :ua, "
                    "#revision = if_not_exists(#revision, :zero) + :one"
                ),
                ConditionExpression="attribute_exists(request_id)",
                ExpressionAttributeNames={"#revision": "revision"},
                ExpressionAttributeValues={
                    ":vis": is_visible,
                    ":ua": updated_at,
                    ":zero": 0,
                    ":one": 1,
                },
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise

    def list_visible_requests(
        self,
        *,
        category_id: str | None = None,
        milestone_id: int | None = None,
        unassigned_milestone: bool = False,
        status: str | None = None,
        query: str | None = None,
        consistent_read: bool = False,
    ) -> list[CustomerRequestRecord]:
        items: list[dict[str, Any]] = []
        scan_kwargs: dict[str, Any] = {"ConsistentRead": consistent_read}
        while True:
            resp = self.requests_table.scan(**scan_kwargs)
            items.extend(resp.get("Items") or [])
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key

        q_lower = query.strip().lower() if query else ""
        results: list[CustomerRequestRecord] = []
        for raw in items:
            if not self._is_request_item(raw):
                continue
            rec = CustomerRequestRecord.from_dict(raw)
            if not rec.is_visible:
                continue
            if category_id and rec.category_id != category_id:
                continue
            if unassigned_milestone and rec.milestone_id is not None:
                continue
            if milestone_id is not None and rec.milestone_id != milestone_id:
                continue
            if status and not _matches_status_filter(rec, status):
                continue
            if q_lower and (
                q_lower not in rec.title.lower()
                and q_lower not in rec.customer_markdown.lower()
            ):
                continue
            results.append(rec)

        results.sort(key=lambda r: r.created_at, reverse=True)
        return results

    def save_comment(self, comment: CommentRecord) -> None:
        item = {k: v for k, v in comment.to_dict().items() if v is not None}
        self.comments_table.put_item(Item=item)

    def list_comments(self, request_id: str) -> list[CommentRecord]:
        from boto3.dynamodb.conditions import Key

        items: list[dict[str, Any]] = []
        query_kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("request_id").eq(request_id),
            "ScanIndexForward": True,
            "ConsistentRead": True,
        }
        while True:
            resp = self.comments_table.query(**query_kwargs)
            items.extend(resp.get("Items") or [])
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            query_kwargs["ExclusiveStartKey"] = last_key
        return [CommentRecord.from_dict(i) for i in items]

    def get_comment_by_github_id(self, github_comment_id: int) -> CommentRecord | None:
        from boto3.dynamodb.conditions import Key

        resp = self.comments_table.query(
            IndexName=self.GH_COMMENT_ID_GSI,
            KeyConditionExpression=Key("github_comment_id").eq(github_comment_id),
            Limit=1,
        )
        items = resp.get("Items") or []
        return CommentRecord.from_dict(items[0]) if items else None

    def delete_comment(self, request_id: str, sort_key: str) -> None:
        self.comments_table.delete_item(Key={"request_id": request_id, "sort_key": sort_key})

    def save_milestone(self, milestone: MilestoneRecord) -> None:
        item = {k: v for k, v in milestone.to_dict().items() if v is not None}
        self.milestones_table.put_item(Item=item)

    def list_milestones(self) -> list[MilestoneRecord]:
        items: list[dict[str, Any]] = []
        scan_kwargs: dict[str, Any] = {}
        while True:
            resp = self.milestones_table.scan(**scan_kwargs)
            items.extend(resp.get("Items") or [])
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
        records = [MilestoneRecord.from_dict(i) for i in items]
        records.sort(key=lambda m: (m.due_on or "9999-99-99", m.title))
        return records

    def delete_milestone(self, milestone_id: int) -> None:
        self.milestones_table.delete_item(Key={"milestone_id": milestone_id})

    def save_issued_attachment(self, record: IssuedAttachmentRecord) -> None:
        self.requests_table.put_item(Item=record.to_dict())

    def consume_issued_attachment(
        self, attachment_id: str, owner_sub: str
    ) -> AttachmentMeta | None:
        from botocore.exceptions import ClientError

        try:
            resp = self.requests_table.update_item(
                Key={"request_id": f"att#{attachment_id}"},
                UpdateExpression="SET #consumed = :true",
                ConditionExpression=(
                    "#record_type = :rt AND #owner_sub = :sub AND #consumed = :false"
                ),
                ExpressionAttributeNames={
                    "#consumed": "consumed",
                    "#record_type": "record_type",
                    "#owner_sub": "owner_sub",
                },
                ExpressionAttributeValues={
                    ":true": True,
                    ":false": False,
                    ":rt": "issued_attachment",
                    ":sub": owner_sub,
                },
                ReturnValues="ALL_NEW",
            )
            item = resp.get("Attributes")
            if not item or "attachment" not in item:
                return None
            return AttachmentMeta.from_dict(item["attachment"])
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return None
            raise
