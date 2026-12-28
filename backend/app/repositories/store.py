"""Repository implementations for DynamoDB and in-memory testing."""

from __future__ import annotations

from typing import Any, Protocol

from app.domain import CommentRecord, CustomerRequestRecord, MilestoneRecord


class PortalRepository(Protocol):
    def save_request(self, record: CustomerRequestRecord) -> None: ...

    def get_request(self, request_id: str) -> CustomerRequestRecord | None: ...

    def get_request_by_issue_number(self, issue_number: int) -> CustomerRequestRecord | None: ...

    def list_visible_requests(
        self,
        *,
        category_id: str | None = None,
        milestone_id: int | None = None,
        unassigned_milestone: bool = False,
        status: str | None = None,
        query: str | None = None,
    ) -> list[CustomerRequestRecord]: ...

    def save_comment(self, comment: CommentRecord) -> None: ...

    def list_comments(self, request_id: str) -> list[CommentRecord]: ...

    def get_comment_by_github_id(self, github_comment_id: int) -> CommentRecord | None: ...

    def delete_comment(self, request_id: str, sort_key: str) -> None: ...

    def save_milestone(self, milestone: MilestoneRecord) -> None: ...

    def list_milestones(self) -> list[MilestoneRecord]: ...

    def delete_milestone(self, milestone_id: int) -> None: ...


class InMemoryRepository:
    """Thread-safe-ish in-memory repository for unit/integration testing and local dev."""

    def __init__(self) -> None:
        self._requests: dict[str, CustomerRequestRecord] = {}
        self._comments: dict[str, dict[str, CommentRecord]] = {}
        self._milestones: dict[int, MilestoneRecord] = {}

    def save_request(self, record: CustomerRequestRecord) -> None:
        self._requests[record.request_id] = CustomerRequestRecord.from_dict(record.to_dict())

    def get_request(self, request_id: str) -> CustomerRequestRecord | None:
        rec = self._requests.get(request_id)
        return CustomerRequestRecord.from_dict(rec.to_dict()) if rec else None

    def get_request_by_issue_number(self, issue_number: int) -> CustomerRequestRecord | None:
        for rec in self._requests.values():
            if rec.github_issue_number == issue_number:
                return CustomerRequestRecord.from_dict(rec.to_dict())
        return None

    def list_visible_requests(
        self,
        *,
        category_id: str | None = None,
        milestone_id: int | None = None,
        unassigned_milestone: bool = False,
        status: str | None = None,
        query: str | None = None,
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
            if status and rec.status != status:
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
        # Remove old entry if comment_id existed with different sort_key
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

    def save_request(self, record: CustomerRequestRecord) -> None:
        item = {k: v for k, v in record.to_dict().items() if v is not None}
        self.requests_table.put_item(Item=item)

    def get_request(self, request_id: str) -> CustomerRequestRecord | None:
        resp = self.requests_table.get_item(Key={"request_id": request_id})
        item = resp.get("Item")
        return CustomerRequestRecord.from_dict(item) if item else None

    def get_request_by_issue_number(self, issue_number: int) -> CustomerRequestRecord | None:
        from boto3.dynamodb.conditions import Key

        resp = self.requests_table.query(
            IndexName=self.ISSUE_NUMBER_GSI,
            KeyConditionExpression=Key("github_issue_number").eq(issue_number),
            Limit=1,
        )
        items = resp.get("Items") or []
        return CustomerRequestRecord.from_dict(items[0]) if items else None

    def list_visible_requests(
        self,
        *,
        category_id: str | None = None,
        milestone_id: int | None = None,
        unassigned_milestone: bool = False,
        status: str | None = None,
        query: str | None = None,
    ) -> list[CustomerRequestRecord]:
        items: list[dict[str, Any]] = []
        scan_kwargs: dict[str, Any] = {}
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
            rec = CustomerRequestRecord.from_dict(raw)
            if not rec.is_visible:
                continue
            if category_id and rec.category_id != category_id:
                continue
            if unassigned_milestone and rec.milestone_id is not None:
                continue
            if milestone_id is not None and rec.milestone_id != milestone_id:
                continue
            if status and rec.status != status:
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

        resp = self.comments_table.query(
            KeyConditionExpression=Key("request_id").eq(request_id),
            ScanIndexForward=True,
        )
        return [CommentRecord.from_dict(i) for i in (resp.get("Items") or [])]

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
        resp = self.milestones_table.scan()
        items = [MilestoneRecord.from_dict(i) for i in (resp.get("Items") or [])]
        items.sort(key=lambda m: (m.due_on or "9999-99-99", m.title))
        return items

    def delete_milestone(self, milestone_id: int) -> None:
        self.milestones_table.delete_item(Key={"milestone_id": milestone_id})
