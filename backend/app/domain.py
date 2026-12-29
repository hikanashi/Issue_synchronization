"""Core domain entities and validation exceptions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class ValidationError(ValueError):
    """Raised when customer input or attachment metadata fails validation."""


class NotFoundError(LookupError):
    """Raised when a requested resource does not exist or is hidden from customers."""


class SignatureVerificationError(PermissionError):
    """Raised when GitHub Webhook HMAC signature verification fails."""


@dataclass
class AttachmentMeta:
    attachment_id: str
    filename: str
    content_type: str
    s3_key: str
    size_bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AttachmentMeta:
        return cls(
            attachment_id=str(data["attachment_id"]),
            filename=str(data["filename"]),
            content_type=str(data.get("content_type", "application/octet-stream")),
            s3_key=str(data["s3_key"]),
            size_bytes=int(data.get("size_bytes", 0)),
        )


@dataclass
class CustomerRequestRecord:
    request_id: str
    title: str
    category_id: str
    status: str  # open | in_review | planned | in_progress | released | not_planned | closed
    github_issue_number: int
    github_state: str  # open | closed
    form_answers: dict[str, Any]
    customer_markdown: str
    created_by_email: str
    created_by_name: str
    source: str  # portal | github
    is_visible: bool = True
    github_state_reason: str | None = None
    merged_pr_number: int | None = None
    milestone_id: int | None = None
    milestone_title: str | None = None
    milestone_due_on: str | None = None
    attachments: list[AttachmentMeta] = field(default_factory=list)
    comment_count: int = 0
    github_body_sync_pending: bool = False
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    revision: int = 0

    @property
    def effective_status(self) -> str:
        if self.github_state == "closed" or self.status == "closed":
            if self.status == "released" or self.merged_pr_number is not None:
                return "released"
            reason = (self.github_state_reason or "").strip().lower()
            if self.status == "not_planned" or reason in ("not_planned", "duplicate"):
                return "not_planned"
            return "not_planned"
        return self.status

    @property
    def is_closed(self) -> bool:
        return self.github_state == "closed" or self.status == "closed"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["attachments"] = [a.to_dict() for a in self.attachments]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CustomerRequestRecord:
        return cls(
            request_id=str(data["request_id"]),
            title=str(data["title"]),
            category_id=str(data["category_id"]),
            status=str(data.get("status", "open")),
            github_issue_number=int(data["github_issue_number"]),
            github_state=str(data.get("github_state", "open")),
            form_answers=dict(data.get("form_answers") or {}),
            customer_markdown=str(data.get("customer_markdown", "")),
            created_by_email=str(data.get("created_by_email", "")),
            created_by_name=str(data.get("created_by_name", "")),
            source=str(data.get("source", "portal")),
            is_visible=bool(data.get("is_visible", True)),
            github_state_reason=(
                str(data["github_state_reason"])
                if data.get("github_state_reason") is not None
                else None
            ),
            merged_pr_number=(
                int(data["merged_pr_number"])
                if data.get("merged_pr_number") is not None
                else None
            ),
            milestone_id=int(data["milestone_id"]) if data.get("milestone_id") is not None else None,
            milestone_title=data.get("milestone_title"),
            milestone_due_on=data.get("milestone_due_on"),
            attachments=[
                AttachmentMeta.from_dict(a) for a in (data.get("attachments") or [])
            ],
            comment_count=int(data.get("comment_count", 0)),
            github_body_sync_pending=bool(data.get("github_body_sync_pending", False)),
            created_at=str(data.get("created_at", utc_now_iso())),
            updated_at=str(data.get("updated_at", utc_now_iso())),
            revision=int(data.get("revision", 0)),
        )


@dataclass
class CommentRecord:
    comment_id: str
    request_id: str
    author_type: str  # customer | developer
    author_name: str
    body: str
    github_comment_id: int | None = None
    attachments: list[AttachmentMeta] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    @property
    def sort_key(self) -> str:
        return f"{self.created_at}#{self.comment_id}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["sort_key"] = self.sort_key
        data["attachments"] = [a.to_dict() for a in self.attachments]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CommentRecord:
        return cls(
            comment_id=str(data["comment_id"]),
            request_id=str(data["request_id"]),
            author_type=str(data["author_type"]),
            author_name=str(data["author_name"]),
            body=str(data["body"]),
            github_comment_id=(
                int(data["github_comment_id"])
                if data.get("github_comment_id") is not None
                else None
            ),
            attachments=[
                AttachmentMeta.from_dict(a) for a in (data.get("attachments") or [])
            ],
            created_at=str(data.get("created_at", utc_now_iso())),
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )


@dataclass
class MilestoneRecord:
    milestone_id: int
    title: str
    description: str = ""
    state: str = "open"  # open | closed
    due_on: str | None = None
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MilestoneRecord:
        return cls(
            milestone_id=int(data["milestone_id"]),
            title=str(data["title"]),
            description=str(data.get("description") or ""),
            state=str(data.get("state", "open")),
            due_on=data.get("due_on"),
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )


@dataclass
class IssuedAttachmentRecord:
    attachment: AttachmentMeta
    owner_sub: str
    consumed: bool = False
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": f"att#{self.attachment.attachment_id}",
            "record_type": "issued_attachment",
            "attachment": self.attachment.to_dict(),
            "owner_sub": self.owner_sub,
            "consumed": self.consumed,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IssuedAttachmentRecord:
        return cls(
            attachment=AttachmentMeta.from_dict(data["attachment"]),
            owner_sub=str(data["owner_sub"]),
            consumed=bool(data.get("consumed", False)),
            created_at=str(data.get("created_at", utc_now_iso())),
        )
