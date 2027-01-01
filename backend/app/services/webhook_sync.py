"""GitHub Enterprise Cloud Webhook verification and synchronization service."""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any

from app.config import PortalConfig
from app.domain import (
    AttachmentMeta,
    CommentRecord,
    CustomerRequestRecord,
    MilestoneRecord,
    SignatureVerificationError,
    ValidationError,
    utc_now_iso,
)
from app.repositories.store import PortalRepository
from app.services.github_client import GitHubClient
from app.services.markdown_converter import (
    extract_portal_request_id,
    is_portal_echo_comment,
    is_portal_origin_issue,
)
from app.services.s3_attachments import AttachmentStorage

MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((https?://[^\s)]+)\)")
HTML_IMG_RE = re.compile(r'<img\s+[^>]*src=["\'](https?://[^"\']+)["\'][^>]*>', re.IGNORECASE)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


CLOSING_KEYWORD_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+"
    r"(?:(?P<repository>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#|#)"
    r"(?P<issue_number>\d+)\b",
    re.IGNORECASE,
)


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

    REQUEST_UPDATE_ATTEMPTS = 5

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
        if event_type == "ping":
            return {"status": "ok", "action": "pong"}

        # Fail-closed repository verification when expected_repo_full_name is configured
        if self.expected_repo_full_name:
            repo_obj = payload.get("repository")
            actual_repo = (
                str(repo_obj.get("full_name", "")).strip().lower()
                if isinstance(repo_obj, dict)
                else ""
            )
            if not actual_repo or actual_repo != self.expected_repo_full_name:
                return {
                    "status": "ignored",
                    "action": "ignored_mismatched_repository",
                }

        if event_type == "issues":
            return self._handle_issues_event(payload)
        if event_type == "issue_comment":
            return self._handle_issue_comment_event(payload)
        if event_type == "milestone":
            return self._handle_milestone_event(payload)
        if event_type == "pull_request":
            return self._handle_pull_request_event(payload)
        return {"status": "ignored", "action": f"unsupported_event:{event_type}"}

    def _find_tracked_request(
        self, issue_number: int, issue_body: str | None = None
    ) -> CustomerRequestRecord | None:
        # 1. Deterministic primary key (ConsistentRead in DynamoDB)
        rec = self.repo.get_request(f"req_{issue_number}")
        if rec is not None and rec.github_issue_number == issue_number:
            return rec

        # 2. Legacy portal marker lookup ONLY if github_issue_number matches
        portal_req_id = extract_portal_request_id(issue_body)
        if portal_req_id:
            candidate = self.repo.get_request(portal_req_id)
            if candidate is not None and candidate.github_issue_number == issue_number:
                return candidate

        # 3. Secondary index fallback
        return self.repo.get_request_by_issue_number(issue_number)

    def _apply_merged_pr_number(
        self,
        record: CustomerRequestRecord,
        pr_number: int,
        updated_at: str,
    ) -> CustomerRequestRecord | None:
        for attempt in range(self.REQUEST_UPDATE_ATTEMPTS):
            if record.merged_pr_number is None or record.merged_pr_number < pr_number:
                record.merged_pr_number = pr_number
            if record.github_state == "closed":
                record.status = "released"
            record.updated_at = updated_at
            if self.repo.save_request_if_version(record, record.revision):
                return record
            record = self.repo.get_request(record.request_id)
            if record is None:
                return None
        raise RuntimeError(
            f"Could not update request {record.request_id} after "
            f"{self.REQUEST_UPDATE_ATTEMPTS} revision conflicts"
        )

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
            try:
                meta = self.attachments.store_bytes(
                    filename=asset.filename,
                    content_type=asset.content_type,
                    data=asset.data,
                    prefix="github-mirror",
                )
            except ValidationError:
                return url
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

    @staticmethod
    def _extract_milestone_fields(
        ms_obj: dict[str, Any] | None
    ) -> tuple[int | None, str | None, str | None]:
        if not ms_obj or ms_obj.get("number") is None:
            return None, None, None
        ms_id = int(ms_obj["number"])
        title = str(ms_obj.get("title", ""))
        due_on = ms_obj.get("due_on")
        due_date = str(due_on)[:10] if due_on else None
        return ms_id, title, due_date

    def _upsert_milestone_from_payload(
        self, ms_obj: dict[str, Any] | None
    ) -> tuple[int | None, str | None, str | None]:
        ms_id, title, due_date = self._extract_milestone_fields(ms_obj)
        if ms_id is None or ms_obj is None:
            return None, None, None
        record = MilestoneRecord(
            milestone_id=ms_id,
            title=title or "",
            description=str(ms_obj.get("description") or ""),
            state=str(ms_obj.get("state", "open")),
            due_on=due_date,
            updated_at=utc_now_iso(),
        )
        self.repo.save_milestone(record)
        return ms_id, title, due_date

    def _prune_milestone_if_unlinked(self, milestone_id: int) -> None:
        if not self.repo.list_visible_requests(
            milestone_id=milestone_id, consistent_read=True
        ):
            self.repo.delete_milestone(milestone_id)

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
        is_eligible = has_portal_label and category is not None

        existing = self._find_tracked_request(issue_number, issue.get("body"))

        # Untracked deleted event must never create a new visible record
        if existing is None and action == "deleted":
            return {"status": "ignored", "action": "ignored_deleted_untracked_issue"}

        # Security boundary: Non-portal issues without existing tracking are strictly discarded
        if existing is None and not is_eligible:
            return {"status": "ignored", "action": "ignored_non_portal_issue"}

        now = utc_now_iso()

        # Hide tracked request whenever either whitelist label is missing or issue is deleted
        if existing is not None and (not is_eligible or action == "deleted"):
            self.repo.set_request_visibility(existing.request_id, False, now)
            if existing.milestone_id is not None:
                self._prune_milestone_if_unlinked(existing.milestone_id)
            return {
                "status": "ok",
                "action": "hidden_request",
                "request_id": existing.request_id,
            }

        if existing is not None:
            pending_pr_number = self.repo.get_pending_merged_pr_number(issue_number)
            if pending_pr_number is not None:
                existing = self._apply_merged_pr_number(existing, pending_pr_number, now)
                if existing is None:
                    return {"status": "ignored", "action": "request_removed_during_update"}
                self.repo.delete_pending_merged_pr_number(issue_number, pending_pr_number)

        pending_pr_number = (
            self.repo.get_pending_merged_pr_number(issue_number)
            if existing is None
            else None
        )
        assert category is not None
        gh_state = str(issue.get("state", "open"))
        raw_reason = issue.get("state_reason")
        gh_state_reason = str(raw_reason).strip() if raw_reason else None
        resolved_status = self.config.resolve_status_from_labels(
            labels,
            gh_state,
            gh_state_reason,
            bool(
                (existing and existing.merged_pr_number)
                or pending_pr_number is not None
            ),
        )

        if existing is not None:
            ms_id, ms_title, ms_due = self._upsert_milestone_from_payload(
                issue.get("milestone")
            )
            rewritten_body: str | None = None
            mirrored_atts: list[AttachmentMeta] | None = None
            if existing.source == "github" and action in (
                "edited",
                "opened",
                "labeled",
                "reopened",
            ):
                raw_body = sanitize_agency_issue_body(issue.get("body"))
                rewritten_body, mirrored_atts = self._mirror_images_to_s3(raw_body)

            updated_record: CustomerRequestRecord | None = None
            previous_milestone_id: int | None = None
            record = existing
            for attempt in range(self.REQUEST_UPDATE_ATTEMPTS):
                previous_milestone_id = record.milestone_id
                resolved_status = self.config.resolve_status_from_labels(
                    labels,
                    gh_state,
                    gh_state_reason,
                    bool(record.merged_pr_number),
                )
                record.title = str(issue.get("title", record.title))
                record.category_id = category.id
                record.github_state = gh_state
                record.github_state_reason = gh_state_reason
                record.status = resolved_status
                record.milestone_id = ms_id
                record.milestone_title = ms_title
                record.milestone_due_on = ms_due
                record.is_visible = True
                record.updated_at = now
                if rewritten_body is not None and mirrored_atts is not None:
                    record.customer_markdown = rewritten_body
                    record.attachments = mirrored_atts
                if self.repo.save_request_if_version(record, record.revision):
                    updated_record = record
                    break
                record = self.repo.get_request(existing.request_id)
                if record is None:
                    break
            else:
                raise RuntimeError(
                    f"Could not update request {existing.request_id} after "
                    f"{self.REQUEST_UPDATE_ATTEMPTS} revision conflicts"
                )

            if updated_record is None:
                return {"status": "ignored", "action": "request_removed_during_update"}
            if previous_milestone_id is not None and previous_milestone_id != ms_id:
                self._prune_milestone_if_unlinked(previous_milestone_id)
            return {
                "status": "ok",
                "action": "updated_request",
                "request_id": updated_record.request_id,
            }

        # Avoid racing portal create_request() by skipping brand-new portal-origin opened events
        if action == "opened" and is_portal_origin_issue(issue.get("body")):
            return {"status": "ignored", "action": "ignored_portal_opened_pending"}

        # Agency-created issue on GHEC explicitly tagged with customer-portal + category:*
        ms_id, ms_title, ms_due = self._extract_milestone_fields(issue.get("milestone"))
        raw_body = sanitize_agency_issue_body(issue.get("body"))
        rewritten_body, mirrored_atts = self._mirror_images_to_s3(raw_body)
        new_req_id = f"req_{issue_number}"
        created_at = str(issue.get("created_at") or now)
        new_record = CustomerRequestRecord(
            request_id=new_req_id,
            title=str(issue.get("title", "（無題の要望）")),
            category_id=category.id,
            status=resolved_status,
            github_issue_number=issue_number,
            github_state=gh_state,
            github_state_reason=gh_state_reason,
            form_answers={},
            customer_markdown=rewritten_body,
            created_by_email="",
            created_by_name=self.developer_display_name,
            source="github",
            merged_pr_number=pending_pr_number,
            is_visible=True,
            milestone_id=ms_id,
            milestone_title=ms_title,
            milestone_due_on=ms_due,
            attachments=mirrored_atts,
            comment_count=0,
            created_at=created_at,
            updated_at=now,
        )
        created = self.repo.create_request_if_absent(new_record)
        if created:
            self._upsert_milestone_from_payload(issue.get("milestone"))
            if pending_pr_number is not None:
                self.repo.delete_pending_merged_pr_number(issue_number, pending_pr_number)
            pending_after_create = self.repo.get_pending_merged_pr_number(issue_number)
            if pending_after_create is not None:
                created_record = self.repo.get_request(new_req_id)
                if created_record is not None:
                    updated_record = self._apply_merged_pr_number(
                        created_record,
                        pending_after_create,
                        now,
                    )
                    if updated_record is not None:
                        self.repo.delete_pending_merged_pr_number(
                            issue_number,
                            pending_after_create,
                        )
        return {
            "status": "ok",
            "action": "imported_agency_issue" if created else "duplicate_agency_issue_ignored",
            "request_id": new_req_id,
        }

    def _handle_pull_request_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        """マージされた PR が closing keyword で参照する Issue を「リリース済」にする。"""
        pr = payload.get("pull_request") or {}
        if str(payload.get("action", "")) != "closed" or not pr.get("merged"):
            return {"status": "ignored", "action": "ignored_pull_request_not_merged"}
        repository = payload.get("repository") or {}
        default_branch = str(repository.get("default_branch") or "")
        base = pr.get("base") or {}
        if not default_branch or str(base.get("ref") or "") != default_branch:
            return {"status": "ignored", "action": "ignored_pull_request_non_default_branch"}

        pr_number = int(pr.get("number") or payload.get("number") or 0)
        body = str(pr.get("body") or "")
        target_repo = (
            self.expected_repo_full_name
            or str(repository.get("full_name") or "").strip().lower()
        )
        issue_numbers = {
            int(match.group("issue_number"))
            for match in CLOSING_KEYWORD_RE.finditer(body)
            if not match.group("repository")
            or match.group("repository").lower() == target_repo
        }
        now = utc_now_iso()
        updated: list[str] = []
        for number in sorted(issue_numbers):
            self.repo.save_pending_merged_pr_number(number, pr_number)
            pending_pr_number = self.repo.get_pending_merged_pr_number(number)
            if pending_pr_number is None:
                continue
            rec = self._find_tracked_request(number, None)
            if rec is None:
                continue
            updated_record = self._apply_merged_pr_number(rec, pending_pr_number, now)
            if updated_record is not None:
                self.repo.delete_pending_merged_pr_number(number, pending_pr_number)
                updated.append(updated_record.request_id)
        return {"status": "ok", "action": "pull_request_merged", "updated": updated}

    def _handle_issue_comment_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action", ""))
        issue = payload.get("issue") or {}
        comment = payload.get("comment") or {}
        if issue.get("number") is None or comment.get("id") is None:
            return {"status": "ignored", "action": "missing_comment_or_issue"}

        issue_number = int(issue["number"])
        tracked_req = self._find_tracked_request(issue_number, issue.get("body"))
        if tracked_req is None:
            return {"status": "ignored", "action": "ignored_untracked_issue_comment"}

        gh_comment_id = int(comment["id"])
        existing_comment = self.repo.get_comment_by_github_id(gh_comment_id)
        now = utc_now_iso()

        # Process deletions BEFORE echo filtering and visibility checks so deleted customer
        # comments or comments deleted while a request is hidden are always purged.
        if action == "deleted":
            if existing_comment is not None:
                self.repo.delete_comment(tracked_req.request_id, existing_comment.sort_key)
                self._refresh_comment_count(tracked_req.request_id, now)
                return {"status": "ok", "action": "deleted_public_comment"}
            return {"status": "ignored", "action": "deleted_untracked_comment"}

        if action not in ("created", "edited"):
            return {"status": "ignored", "action": f"ignored_comment_action:{action}"}

        raw_body = str(comment.get("body") or "")
        # Loop prevention: ignore created/edited echoes of comments posted by the portal itself
        if is_portal_echo_comment(raw_body):
            return {"status": "ignored", "action": "ignored_portal_echo_comment"}

        # Opt-in visibility check: must start with /public or [ユーザー共有]
        public_body = extract_public_comment_body(raw_body, self.config.public_comment_prefixes)
        if public_body is None:
            if existing_comment is not None:
                # Developer removed /public prefix on edit -> retract even while request is hidden!
                self.repo.delete_comment(tracked_req.request_id, existing_comment.sort_key)
                self._refresh_comment_count(tracked_req.request_id, now)
                return {"status": "ok", "action": "retracted_public_comment"}
            return {"status": "ignored", "action": "ignored_internal_comment"}

        # Block new public comment creation/edits on currently hidden requests
        if not tracked_req.is_visible:
            return {"status": "ignored", "action": "ignored_hidden_request_comment"}

        rewritten_body, mirrored_atts = self._mirror_images_to_s3(public_body)
        if existing_comment is not None:
            existing_comment.body = rewritten_body
            # Replace attachment list so removed images are no longer exposed
            existing_comment.attachments = mirrored_atts
            existing_comment.updated_at = now
            self.repo.save_comment(existing_comment)
            self._refresh_comment_count(tracked_req.request_id, now)
            return {"status": "ok", "action": "updated_public_comment"}

        new_comment = CommentRecord(
            comment_id=f"gh_{gh_comment_id}",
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
        self._refresh_comment_count(tracked_req.request_id, now)
        return {
            "status": "ok",
            "action": "synced_public_comment",
            "comment_id": new_comment.comment_id,
        }

    def _refresh_comment_count(self, request_id: str, now: str) -> None:
        count = len(self.repo.list_comments(request_id))
        self.repo.update_request_comment_count(request_id, count, now)

    def _handle_milestone_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action", ""))
        ms = payload.get("milestone") or {}
        if ms.get("number") is None:
            return {"status": "ignored", "action": "missing_milestone"}

        ms_id = int(ms["number"])
        now = utc_now_iso()
        linked_requests = self.repo.list_visible_requests(
            milestone_id=ms_id, consistent_read=True
        )
        if action == "deleted":
            self.repo.delete_milestone(ms_id)
            for req in linked_requests:
                self.repo.update_request_milestone(
                    req.request_id, None, None, None, now
                )
            return {"status": "ok", "action": "deleted_milestone"}

        if not linked_requests:
            return {"status": "ignored", "action": "ignored_unlinked_milestone"}

        _, title, due_date = self._upsert_milestone_from_payload(ms)
        for req in linked_requests:
            self.repo.update_request_milestone(
                req.request_id, ms_id, title, due_date, now
            )
        return {"status": "ok", "action": f"synced_milestone:{action}"}
