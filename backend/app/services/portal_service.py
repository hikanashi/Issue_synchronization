"""Customer Portal application service coordinating forms, storage, and GitHub sync."""

from __future__ import annotations

import logging
import re
from dataclasses import asdict
from typing import Any

from app.config import PortalConfig
from app.domain import (
    AttachmentMeta,
    CommentRecord,
    CustomerRequestRecord,
    IssuedAttachmentRecord,
    NotFoundError,
    ValidationError,
    utc_now_iso,
)
from app.repositories.store import PortalRepository
from app.services.github_client import GitHubClient, GitHubClientError
from app.services.markdown_converter import (
    render_customer_markdown,
    render_github_customer_comment,
    render_github_issue_markdown,
    validate_form_answers,
)
from app.services.s3_attachments import AttachmentStorage, PresignedUpload

ATTACHMENT_PLACEHOLDER_RE = re.compile(r"attachment://([A-Za-z0-9_-]+)")
logger = logging.getLogger(__name__)


class PortalService:
    """Handles customer portal read/write operations without exposing private GitHub data."""

    def __init__(
        self,
        *,
        portal_config: PortalConfig,
        repository: PortalRepository,
        github_client: GitHubClient,
        attachment_storage: AttachmentStorage,
        portal_base_url: str = "",
    ) -> None:
        self.config = portal_config
        self.repo = repository
        self.github = github_client
        self.attachments = attachment_storage
        self.portal_base_url = portal_base_url

    def list_categories(self) -> list[dict[str, Any]]:
        return [
            {
                "id": cat.id,
                "name": cat.name,
                "description": cat.description,
                "fields": [asdict(f) for f in cat.fields],
            }
            for cat in self.config.categories
        ]

    def list_milestones(self) -> list[dict[str, Any]]:
        visible_requests = self.repo.list_visible_requests(consistent_read=True)
        linked_milestone_ids = {
            r.milestone_id for r in visible_requests if r.milestone_id is not None
        }
        if not linked_milestone_ids:
            return []
        return [
            m.to_dict()
            for m in self.repo.list_milestones()
            if m.milestone_id in linked_milestone_ids
        ]

    def list_requests(
        self,
        *,
        category_id: str | None = None,
        milestone_id: int | None = None,
        unassigned_milestone: bool = False,
        status: str | None = None,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        records = self.repo.list_visible_requests(
            category_id=category_id,
            milestone_id=milestone_id,
            unassigned_milestone=unassigned_milestone,
            status=status,
            query=query,
        )
        return [self._serialize_request_summary(r) for r in records]

    def create_presigned_upload(
        self,
        *,
        filename: str,
        content_type: str,
        size_bytes: int,
        user_sub: str,
    ) -> PresignedUpload:
        upload = self.attachments.create_presigned_upload(
            filename=filename, content_type=content_type, size_bytes=size_bytes
        )
        self.repo.save_issued_attachment(
            IssuedAttachmentRecord(
                attachment=upload.attachment,
                owner_sub=user_sub,
                consumed=False,
                created_at=utc_now_iso(),
            )
        )
        return upload

    def _consume_attachments(
        self, attachment_ids: list[str], *, user_sub: str
    ) -> list[AttachmentMeta]:
        resolved: list[AttachmentMeta] = []
        seen: set[str] = set()
        for raw_id in attachment_ids:
            att_id = raw_id.strip()
            if not att_id or att_id in seen:
                continue
            seen.add(att_id)
            meta = self.repo.consume_issued_attachment(att_id, owner_sub=user_sub)
            if meta is None:
                raise ValidationError(
                    f"添付ファイルIDが無効、使用済み、または権限がありません: {att_id}"
                )
            resolved.append(meta)
        return resolved

    def create_request(
        self,
        *,
        title: str,
        category_id: str,
        answers: dict[str, Any],
        attachment_ids: list[str],
        user_email: str,
        user_name: str,
        user_sub: str = "",
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValidationError("件名（タイトル）を入力してください。")
        if len(clean_title) > 200:
            raise ValidationError("件名は200文字以内で入力してください。")

        category = self.config.get_category(category_id)
        if category is None:
            raise ValidationError(f"不正なカテゴリIDです: {category_id}")

        normalized_answers = validate_form_answers(category, answers)
        attachments = self._consume_attachments(attachment_ids, user_sub=user_sub)
        now = utc_now_iso()

        customer_md = render_customer_markdown(category, normalized_answers)
        gh_issue_md = render_github_issue_markdown(
            request_id="pending",
            category=category,
            normalized_answers=normalized_answers,
            created_by_name=user_name,
            created_by_email=user_email,
            created_at=now,
            attachments=attachments,
            portal_base_url=self.portal_base_url,
        )

        labels = [self.config.portal_label, category.github_label]
        created_issue = self.github.create_issue(
            title=f"[{category.name}] {clean_title}",
            body=gh_issue_md,
            labels=labels,
        )

        # Deterministic primary key derived from GitHub issue number avoids portal/webhook duplicates
        request_id = f"req_{created_issue.issue_number}"
        record = CustomerRequestRecord(
            request_id=request_id,
            title=clean_title,
            category_id=category.id,
            status="open",
            github_issue_number=created_issue.issue_number,
            github_state="open",
            form_answers=normalized_answers,
            customer_markdown=customer_md,
            created_by_email=user_email,
            created_by_name=user_name,
            source="portal",
            is_visible=True,
            attachments=attachments,
            comment_count=0,
            github_body_sync_pending=True,
            created_at=now,
            updated_at=now,
        )
        self.repo.save_request(record)

        return self.get_request_detail(request_id)

    def _retry_github_issue_body_sync(self, rec: CustomerRequestRecord) -> None:
        if not rec.github_body_sync_pending:
            return

        category = self.config.get_category(rec.category_id)
        if category is None:
            raise RuntimeError(
                f"Cannot retry GitHub issue body sync for unknown category {rec.category_id}"
            )

        body = render_github_issue_markdown(
            request_id=rec.request_id,
            category=category,
            normalized_answers=rec.form_answers,
            created_by_name=rec.created_by_name,
            created_by_email=rec.created_by_email,
            created_at=rec.created_at,
            attachments=rec.attachments,
            portal_base_url=self.portal_base_url,
        )
        try:
            self.github.update_issue_body(
                issue_number=rec.github_issue_number,
                body=body,
            )
        except GitHubClientError:
            logger.warning(
                "GitHub issue body sync remains pending for request %s (issue #%s)",
                rec.request_id,
                rec.github_issue_number,
                exc_info=True,
            )
            return

        self.repo.set_request_body_sync_pending(rec.request_id, pending=False)
        rec.github_body_sync_pending = False

    def get_request_detail(self, request_id: str) -> dict[str, Any]:
        rec = self.repo.get_request(request_id)
        if rec is None or not rec.is_visible:
            raise NotFoundError("指定された要望が見つかりません。")

        self._retry_github_issue_body_sync(rec)

        comments = self.repo.list_comments(request_id)
        req_att_payload, req_url_map = self._resolve_attachments(rec.attachments)
        resolved_body = self._replace_attachment_placeholders(
            rec.customer_markdown, req_url_map
        )

        serialized_comments: list[dict[str, Any]] = []
        for c in comments:
            c_atts, c_url_map = self._resolve_attachments(c.attachments)
            c_body = self._replace_attachment_placeholders(c.body, c_url_map)
            serialized_comments.append(
                {
                    "comment_id": c.comment_id,
                    "request_id": c.request_id,
                    "author_type": c.author_type,
                    "author_name": c.author_name,
                    "body": c_body,
                    "attachments": c_atts,
                    "created_at": c.created_at,
                    "updated_at": c.updated_at,
                }
            )

        summary = self._serialize_request_summary(rec)
        summary.update(
            {
                "form_answers": rec.form_answers,
                "customer_markdown": resolved_body,
                "attachments": req_att_payload,
                "comments": serialized_comments,
            }
        )
        return summary

    def add_customer_comment(
        self,
        *,
        request_id: str,
        body: str,
        attachment_ids: list[str],
        user_email: str,
        user_name: str,
        user_sub: str = "",
    ) -> dict[str, Any]:
        rec = self.repo.get_request(request_id)
        if rec is None or not rec.is_visible:
            raise NotFoundError("指定された要望が見つかりません。")

        clean_body = body.strip()
        if not clean_body and not attachment_ids:
            raise ValidationError("コメント本文または添付ファイルを指定してください。")

        attachments = self._consume_attachments(attachment_ids, user_sub=user_sub)
        now = utc_now_iso()
        gh_body = render_github_customer_comment(
            comment_id="pending",
            request_id=request_id,
            author_name=user_name,
            author_email=user_email,
            body=clean_body,
            attachments=attachments,
            portal_base_url=self.portal_base_url,
        )
        gh_res = self.github.create_issue_comment(
            issue_number=rec.github_issue_number,
            body=gh_body,
        )

        comment_id = f"gh_{gh_res.comment_id}"
        comment = CommentRecord(
            comment_id=comment_id,
            request_id=request_id,
            author_type="customer",
            author_name=user_name,
            body=clean_body,
            github_comment_id=gh_res.comment_id,
            attachments=attachments,
            created_at=now,
            updated_at=now,
        )
        self.repo.save_comment(comment)

        # Field-specific atomic update avoids clobbering concurrent is_visible/status changes
        comment_count = len(self.repo.list_comments(request_id))
        self.repo.update_request_comment_count(request_id, comment_count, now)

        c_atts, _ = self._resolve_attachments(attachments)
        return {
            "comment_id": comment.comment_id,
            "request_id": comment.request_id,
            "author_type": comment.author_type,
            "author_name": comment.author_name,
            "body": comment.body,
            "attachments": c_atts,
            "created_at": comment.created_at,
            "updated_at": comment.updated_at,
        }

    def _serialize_request_summary(self, rec: CustomerRequestRecord) -> dict[str, Any]:
        cat = self.config.get_category(rec.category_id)
        reason = (rec.github_state_reason or "").strip().lower()
        effective_status = rec.status
        if effective_status == "closed":
            effective_status = (
                "not_planned" if reason in ("not_planned", "duplicate") else "released"
            )
        # 「クローズ済み」は GitHub 上の state のみで判定（ラベルだけの released は未クローズ）
        is_closed = rec.github_state == "closed" or rec.status == "closed"
        close_reason: str | None = None
        if is_closed:
            close_reason = (
                "not_planned" if effective_status == "not_planned" else "completed"
            )
        return {
            "request_id": rec.request_id,
            "title": rec.title,
            "category_id": rec.category_id,
            "category_name": cat.name if cat else rec.category_id,
            "status": effective_status,
            "status_label": self._status_display_label(effective_status),
            "github_state": rec.github_state,
            "is_closed": is_closed,
            "close_reason": close_reason,
            "milestone_id": rec.milestone_id,
            "milestone_title": rec.milestone_title,
            "milestone_due_on": rec.milestone_due_on,
            "created_by_name": rec.created_by_name,
            "comment_count": rec.comment_count,
            "attachment_count": len(rec.attachments),
            "created_at": rec.created_at,
            "updated_at": rec.updated_at,
        }

    def _status_display_label(self, status_id: str) -> str:
        for mapping in self.config.status_label_mapping.values():
            if mapping.id == status_id:
                return mapping.label
        defaults = {
            "open": "受付済",
            "released": "完了（リリース済）",
            "not_planned": "完了（対応見送り）",
            "closed": "完了（リリース済）",
        }
        return defaults.get(status_id, status_id)

    def _resolve_attachments(
        self, attachments: list[AttachmentMeta]
    ) -> tuple[list[dict[str, Any]], dict[str, str]]:
        payloads: list[dict[str, Any]] = []
        url_map: dict[str, str] = {}
        for att in attachments:
            dl_url = self.attachments.create_presigned_download_url(att)
            url_map[att.attachment_id] = dl_url
            d = att.to_dict()
            d.pop("s3_key", None)
            d["download_url"] = dl_url
            payloads.append(d)
        return payloads, url_map

    @staticmethod
    def _replace_attachment_placeholders(
        markdown_text: str, url_map: dict[str, str]
    ) -> str:
        def repl(match: re.Match[str]) -> str:
            att_id = match.group(1)
            return url_map.get(att_id, match.group(0))

        return ATTACHMENT_PLACEHOLDER_RE.sub(repl, markdown_text)
