"""GitHub Enterprise Cloud Webhook verification and synchronization service."""

from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from typing import Any

from app.config import PortalConfig
from app.domain import (
    AttachmentMeta,
    CommentRecord,
    CustomerRequestRecord,
    MilestoneRecord,
    SignatureVerificationError,
    utc_now_iso,
)
from app.repositories.store import PortalRepository
from app.services.github_client import GitHubClient
from app.services.markdown_converter import (
    extract_portal_request_id,
    is_portal_echo_comment,
)
from app.services.s3_attachments import AttachmentStorage

MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((https?://[^\s)]+)\)")
HTML_IMG_RE = re.compile(r'<img\s+[^>]*src=["\'](https?://[^"\']+)["\'][^>]*>', re.IGNORECASE)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def verify_github_signature(
    payload_bytes: bytes, signature_header: str | None, webhook_secret: str
) -> None:
    """Verify X-Hub-Signature-256 header using constant-time HMAC-SHA256 comparison."""
    if not webhook_secret:
        raise SignatureVerificationError("Webhook secret is not configured.")
    if not signature_header or not signature_header.startswith("sha256="):
        raise SignatureVerificationError("Missing or invalid X-Hub-Signature-256 header.")

    expected = "sha256=" + hmac.new(
        webhook_secret.encode("utf-8"), payload_bytes, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature_header.strip()):
        raise SignatureVerificationError("Webhook HMAC signature mismatch.")


def extract_public_comment_body(raw_body: str | None, prefixes: list[str]) -> str | None:
    """Return stripped public comment body if it starts with an opt-in prefix, else None."""
    if not raw_body:
        return None
    trimmed = raw_body.lstrip()
    for prefix in prefixes:
        if trimmed.startswith(prefix):
            remainder = trimmed[len(prefix) :].lstrip(" \t\r\n:")
            return remainder.strip() if remainder.strip() else None
    return None


def sanitize_agency_issue_body(raw_body: str | None) -> str:
    """Strip internal HTML comments from agency-created GitHub issue bodies."""
    if not raw_body:
        return ""
    cleaned = HTML_COMMENT_RE.sub("", raw_body)
    return cleaned.strip()


class WebhookSyncService:
    """Synchronizes eligible GitHub Enterprise Cloud events into isolated DynamoDB tables."""

    def __init__(
        self,
        *,
        portal_config: PortalConfig,
        repository: PortalRepository,
        github_client: GitHubClient,
        attachment_storage: AttachmentStorage,
        developer_display_name: str = "開発チーム",
        expected_repo_full_name: str = "",
    ) -> None:
        self.config = portal_config
        self.repo = repository
        self.github = github_client
        self.attachments = attachment_storage
        self.developer_display_name = developer_display_name
        self.expected_repo_full_name = expected_repo_full_name.strip().lower()

    def handle_event(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self.expected_repo_full_name:
            repo_obj = payload.get("repository")
            if isinstance(repo_obj, dict) and repo_obj.get("full_name"):
                actual_repo = str(repo_obj["full_name"]).strip().lower()
                if actual_repo != self.expected_repo_full_name:
                    return {
                        "status": "ignored",
                        "action": "ignored_mismatched_repository",
                    }
        if event_type == "ping":
            return {"status": "ok", "action": "pong"}
        if event_type == "issues":
            return self._handle_issues_event(payload)
        if event_type == "issue_comment":
            return self._handle_issue_comment_event(payload)
        if event_type == "milestone":
            return self._handle_milestone_event(payload)
        return {"status": "ignored", "action": f"unsupported_event:{event_type}"}

    def _mirror_images_to_s3(
        self, markdown_text: str
    ) -> tuple[str, list[AttachmentMeta]]:
        """Download private GHEC images referenced in Markdown and rewrite to attachment://<id>."""
        mirrored: list[AttachmentMeta] = []
        url_to_placeholder: dict[str, str] = {}

        def mirror_url(url: str) -> str:
            if url in url_to_placeholder:
                return url_to_placeholder[url]
            asset = self.github.download_private_asset(url)
            if asset is None:
                return url
            meta = self.attachments.store_bytes(
                filename=asset.filename,
                content_type=asset.content_type,
                data=asset.data,
                prefix="github-mirror",
            )
            mirrored.append(meta)
            placeholder = f"attachment://{meta.attachment_id}"
            url_to_placeholder[url] = placeholder
            return placeholder

        def replace_md_img(match: re.Match[str]) -> str:
            alt_text, url = match.group(1), match.group(2)
            new_url = mirror_url(url)
            return f"![{alt_text}]({new_url})"

        def replace_html_img(match: re.Match[str]) -> str:
            url = match.group(1)
            new_url = mirror_url(url)
            if new_url.startswith("attachment://"):
                return f"![添付画像]({new_url})"
            return match.group(0)

        rewritten = MARKDOWN_IMAGE_RE.sub(replace_md_img, markdown_text)
        rewritten = HTML_IMG_RE.sub(replace_html_img, rewritten)
        return rewritten, mirrored

    def _upsert_milestone_from_payload(
        self, ms_obj: dict[str, Any] | None
    ) -> tuple[int | None, str | None, str | None]:
        if not ms_obj or ms_obj.get("number") is None:
            return None, None, None
        ms_id = int(ms_obj["number"])
        title = str(ms_obj.get("title", ""))
        due_on = ms_obj.get("due_on")
        due_date = str(due_on)[:10] if due_on else None
        record = MilestoneRecord(
            milestone_id=ms_id,
            title=title,
            description=str(ms_obj.get("description") or ""),
            state=str(ms_obj.get("state", "open")),
            due_on=due_date,
            updated_at=utc_now_iso(),
        )
        self.repo.save_milestone(record)
        return ms_id, title, due_date

    def _handle_issues_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action", ""))
        issue = payload.get("issue") or {}
        if not issue or issue.get("number") is None:
            return {"status": "ignored", "action": "missing_issue"}

        # Ignore pull requests (GitHub sends PRs under issues API sometimes)
        if "pull_request" in issue:
            return {"status": "ignored", "action": "ignore_pull_request"}

        issue_number = int(issue["number"])
        labels = [
            str(lbl.get("name", ""))
            for lbl in (issue.get("labels") or [])
            if isinstance(lbl, dict) and lbl.get("name")
        ]
        has_portal_label = self.config.portal_label in labels
        category = self.config.get_category_by_label(labels)

        # Try locating existing tracked request
        portal_req_id = extract_portal_request_id(issue.get("body"))
        existing = (
            self.repo.get_request(portal_req_id)
            if portal_req_id
            else None
        ) or self.repo.get_request_by_issue_number(issue_number)

        # Security boundary: Non-portal issues without existing tracking are strictly discarded
        if existing is None and not (has_portal_label and category is not None):
            return {"status": "ignored", "action": "ignored_non_portal_issue"}

        now = utc_now_iso()

        # If customer-portal label was removed (or issue deleted), hide immediately
        if existing is not None and (not has_portal_label or action == "deleted"):
            existing.is_visible = False
            existing.updated_at = now
            self.repo.save_request(existing)
            return {
                "status": "ok",
                "action": "hidden_request",
                "request_id": existing.request_id,
            }

        gh_state = str(issue.get("state", "open"))
        resolved_status = self.config.resolve_status_from_labels(labels, gh_state)
        ms_id, ms_title, ms_due = self._upsert_milestone_from_payload(issue.get("milestone"))

        if existing is not None:
            existing.title = str(issue.get("title", existing.title))
            if category is not None:
                existing.category_id = category.id
            existing.github_state = gh_state
            existing.status = resolved_status
            existing.milestone_id = ms_id
            existing.milestone_title = ms_title
            existing.milestone_due_on = ms_due
            existing.is_visible = True
            existing.updated_at = now
            self.repo.save_request(existing)
            return {
                "status": "ok",
                "action": "updated_request",
                "request_id": existing.request_id,
            }

        # Agency-created issue on GHEC explicitly tagged with customer-portal + category:*
        assert category is not None
        raw_body = sanitize_agency_issue_body(issue.get("body"))
        rewritten_body, mirrored_atts = self._mirror_images_to_s3(raw_body)
        new_req_id = f"req_{uuid.uuid4().hex[:12]}"
        created_at = str(issue.get("created_at") or now)
        new_record = CustomerRequestRecord(
            request_id=new_req_id,
            title=str(issue.get("title", "（無題の要望）")),
            category_id=category.id,
            status=resolved_status,
            github_issue_number=issue_number,
            github_state=gh_state,
            form_answers={},
            customer_markdown=rewritten_body,
            created_by_email="",
            created_by_name=self.developer_display_name,
            source="github",
            is_visible=True,
            milestone_id=ms_id,
            milestone_title=ms_title,
            milestone_due_on=ms_due,
            attachments=mirrored_atts,
            comment_count=0,
            created_at=created_at,
            updated_at=now,
        )
        self.repo.save_request(new_record)
        return {
            "status": "ok",
            "action": "imported_agency_issue",
            "request_id": new_req_id,
        }

    def _handle_issue_comment_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action", ""))
        issue = payload.get("issue") or {}
        comment = payload.get("comment") or {}
        if issue.get("number") is None or comment.get("id") is None:
            return {"status": "ignored", "action": "missing_comment_or_issue"}

        issue_number = int(issue["number"])
        tracked_req = self.repo.get_request_by_issue_number(issue_number)
        if tracked_req is None or not tracked_req.is_visible:
            return {"status": "ignored", "action": "ignored_untracked_issue_comment"}

        raw_body = str(comment.get("body") or "")
        # Loop prevention: ignore comments posted by the portal itself
        if is_portal_echo_comment(raw_body):
            return {"status": "ignored", "action": "ignored_portal_echo_comment"}

        gh_comment_id = int(comment["id"])
        existing_comment = self.repo.get_comment_by_github_id(gh_comment_id)
        now = utc_now_iso()

        if action == "deleted":
            if existing_comment is not None:
                self.repo.delete_comment(tracked_req.request_id, existing_comment.sort_key)
                self._refresh_comment_count(tracked_req, now)
                return {"status": "ok", "action": "deleted_public_comment"}
            return {"status": "ignored", "action": "deleted_untracked_comment"}

        if action not in ("created", "edited"):
            return {"status": "ignored", "action": f"ignored_comment_action:{action}"}

        # Opt-in visibility check: must start with /public or [顧客共有]
        public_body = extract_public_comment_body(raw_body, self.config.public_comment_prefixes)
        if public_body is None:
            if existing_comment is not None:
                # Developer removed /public prefix on edit -> retract immediately!
                self.repo.delete_comment(tracked_req.request_id, existing_comment.sort_key)
                self._refresh_comment_count(tracked_req, now)
                return {"status": "ok", "action": "retracted_public_comment"}
            return {"status": "ignored", "action": "ignored_internal_comment"}

        rewritten_body, mirrored_atts = self._mirror_images_to_s3(public_body)
        if existing_comment is not None:
            existing_comment.body = rewritten_body
            if mirrored_atts:
                existing_comment.attachments.extend(mirrored_atts)
            existing_comment.updated_at = now
            self.repo.save_comment(existing_comment)
            tracked_req.updated_at = now
            self.repo.save_request(tracked_req)
            return {"status": "ok", "action": "updated_public_comment"}

        new_comment = CommentRecord(
            comment_id=f"cmt_{uuid.uuid4().hex[:12]}",
            request_id=tracked_req.request_id,
            author_type="developer",
            author_name=self.developer_display_name,
            body=rewritten_body,
            github_comment_id=gh_comment_id,
            attachments=mirrored_atts,
            created_at=str(comment.get("created_at") or now),
            updated_at=now,
        )
        self.repo.save_comment(new_comment)
        self._refresh_comment_count(tracked_req, now)
        return {
            "status": "ok",
            "action": "synced_public_comment",
            "comment_id": new_comment.comment_id,
        }

    def _refresh_comment_count(self, req: CustomerRequestRecord, now: str) -> None:
        comments = self.repo.list_comments(req.request_id)
        req.comment_count = len(comments)
        req.updated_at = now
        self.repo.save_request(req)

    def _handle_milestone_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action", ""))
        ms = payload.get("milestone") or {}
        if ms.get("number") is None:
            return {"status": "ignored", "action": "missing_milestone"}

        ms_id = int(ms["number"])
        if action == "deleted":
            self.repo.delete_milestone(ms_id)
            for req in self.repo.list_visible_requests(milestone_id=ms_id):
                req.milestone_id = None
                req.milestone_title = None
                req.milestone_due_on = None
                req.updated_at = utc_now_iso()
                self.repo.save_request(req)
            return {"status": "ok", "action": "deleted_milestone"}

        _, title, due_date = self._upsert_milestone_from_payload(ms)
        # Propagate renamed milestone title / due_on to linked requests
        for req in self.repo.list_visible_requests(milestone_id=ms_id):
            req.milestone_title = title
            req.milestone_due_on = due_date
            req.updated_at = utc_now_iso()
            self.repo.save_request(req)
        return {"status": "ok", "action": f"synced_milestone:{action}"}
