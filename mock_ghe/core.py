"""Core state, label metadata, HMAC signing, and Webhook event logic for Mock GHEC.

Uses only the Python standard library so it can be unit-tested without FastAPI/httpx.
"""

from __future__ import annotations

import hashlib
import hmac
import struct
import zlib
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

PORTAL_LABEL = "customer-portal"
CATEGORY_LABELS: tuple[str, ...] = (
    "category:feature",
    "category:bug",
    "category:question",
)
STATUS_LABELS: tuple[str, ...] = (
    "status:in-review",
    "status:planned",
    "status:in-progress",
    "status:released",
)

LABELS_CATALOG: dict[str, dict[str, str]] = {
    "customer-portal": {
        "name": "customer-portal",
        "bg": "#ddf4ff",
        "fg": "#0969da",
        "border": "#54aeff66",
        "dot": "#0969da",
        "description": "【必須】顧客ポータル公開ホワイトリスト",
    },
    "category:feature": {
        "name": "category:feature",
        "bg": "#dafbe1",
        "fg": "#1a7f37",
        "border": "#4ac26b66",
        "dot": "#1f883d",
        "description": "カテゴリ：機能追加・改善要望",
    },
    "category:bug": {
        "name": "category:bug",
        "bg": "#ffebe9",
        "fg": "#cf222e",
        "border": "#ff818266",
        "dot": "#cf222e",
        "description": "カテゴリ：不具合・動作報告",
    },
    "category:question": {
        "name": "category:question",
        "bg": "#fbefff",
        "fg": "#8250df",
        "border": "#c297ff66",
        "dot": "#8250df",
        "description": "カテゴリ：質問・運用相談",
    },
    "status:in-review": {
        "name": "status:in-review",
        "bg": "#fff8c5",
        "fg": "#9a6700",
        "border": "#d4a72c66",
        "dot": "#bf8700",
        "description": "進行ステータス：検討中",
    },
    "status:planned": {
        "name": "status:planned",
        "bg": "#ddf4ff",
        "fg": "#0550ae",
        "border": "#54aeff66",
        "dot": "#0969da",
        "description": "進行ステータス：対応予定",
    },
    "status:in-progress": {
        "name": "status:in-progress",
        "bg": "#fff1e5",
        "fg": "#bc4c00",
        "border": "#fb8f4466",
        "dot": "#e16f24",
        "description": "進行ステータス：開発中",
    },
    "status:released": {
        "name": "status:released",
        "bg": "#dafbe1",
        "fg": "#116329",
        "border": "#4ac26b66",
        "dot": "#1f883d",
        "description": "進行ステータス：リリース済",
    },
    "internal": {
        "name": "internal",
        "bg": "#eff1f3",
        "fg": "#57606a",
        "border": "#d0d7de",
        "dot": "#656d76",
        "description": "社内タスク（顧客非公開）",
    },
    "infra": {
        "name": "infra",
        "bg": "#eff1f3",
        "fg": "#57606a",
        "border": "#d0d7de",
        "dot": "#656d76",
        "description": "インフラ・運用作業",
    },
}


def get_label_style(name: str) -> dict[str, str]:
    """Return Primer Light badge styling for a label name."""
    if name in LABELS_CATALOG:
        return LABELS_CATALOG[name]
    return {
        "name": name,
        "bg": "#eff1f3",
        "fg": "#57606a",
        "border": "#d0d7de",
        "dot": "#656d76",
        "description": "",
    }


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compute_hmac_signature(raw_bytes: bytes, secret: str) -> str:
    """Return GitHub-compatible X-Hub-Signature-256 header value."""
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()


def is_issue_portal_visible(labels: list[str]) -> bool:
    """Return True when labels satisfy the portal two-label whitelist."""
    label_set = set(labels)
    return PORTAL_LABEL in label_set and any(c in label_set for c in CATEGORY_LABELS)


def _normalize_due_on(due_on: str | None) -> str | None:
    raw = (due_on or "").strip()
    if not raw:
        return None
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        return f"{raw}T00:00:00Z"
    return raw


def _make_sample_png() -> bytes:
    """Generate a valid 160x80 blue/emerald diagram PNG using pure stdlib."""
    width, height = 160, 80
    raw_rows: list[bytes] = []
    for y in range(height):
        row = bytearray([0])  # filter type 0
        for x in range(width):
            border = x < 3 or x >= width - 3 or y < 3 or y >= height - 3
            grid = (x % 20 == 0) or (y % 20 == 0)
            if border:
                row.extend((9, 105, 218))  # GitHub blue border
            elif 30 <= x <= 130 and 25 <= y <= 55:
                row.extend((31, 136, 61))  # GitHub open green box
            elif grid:
                row.extend((208, 215, 222))
            else:
                row.extend((246, 248, 250))
        raw_rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(raw_rows))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


SAMPLE_PNG_BYTES = _make_sample_png()

WebhookDispatcher = Callable[[str, dict[str, Any]], None]


class MockGheStore:
    """In-memory repository state and Webhook dispatcher for the Mock GHEC simulator."""

    def __init__(
        self,
        *,
        repo_owner: str = "local-enterprise-org",
        repo_name: str = "core-system-repo",
        webhook_dispatcher: WebhookDispatcher | None = None,
    ) -> None:
        self.repo_owner = repo_owner
        self.repo_name = repo_name
        self.webhook_dispatcher = webhook_dispatcher

        self.milestones: dict[int, dict[str, Any]] = {
            1: {
                "number": 1,
                "title": "v1.4.0（2027年2月リリース）",
                "description": "操作性向上・CSV機能強化リリース",
                "state": "open",
                "due_on": "2027-02-28T00:00:00Z",
            },
            2: {
                "number": 2,
                "title": "v1.5.0（2027年4月リリース）",
                "description": "春季定期機能アップデート",
                "state": "open",
                "due_on": "2027-04-30T00:00:00Z",
            },
        }
        self.issues: dict[int, dict[str, Any]] = {
            1: {
                "number": 1,
                "title": "[社内極秘] RDS PostgreSQL バージョンアップ・脆弱性パッチ計画",
                "body": (
                    "## 作業概要\n\n"
                    "社内開発タスクです。`customer-portal` ラベルが付いていないため、"
                    "顧客ポータルには一切公開されません。\n\n"
                    "- [x] 検証環境でのスナップショット取得\n"
                    "- [ ] メンテナンスウィンドウの社内調整\n"
                ),
                "state": "open",
                "labels": ["internal", "infra"],
                "milestone": None,
                "author": "dev-infra",
                "created_at": now_iso(),
                "comments": [],
            }
        }
        self.next_ids: dict[str, int] = {"issue": 2, "comment": 1001, "milestone": 3}
        self.webhook_logs: list[dict[str, Any]] = []

    def record_webhook_log(
        self,
        *,
        event_type: str,
        action: str,
        status: str,
        response: str,
        payload_summary: str = "",
    ) -> None:
        self.webhook_logs.insert(
            0,
            {
                "time": now_iso(),
                "event": event_type,
                "action": action,
                "status": status,
                "response": response[:400],
                "payload_summary": payload_summary[:600],
            },
        )
        del self.webhook_logs[30:]

    def _dispatch(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.webhook_dispatcher is None:
            return
        enriched = dict(payload)
        enriched.setdefault(
            "repository", {"full_name": f"{self.repo_owner}/{self.repo_name}"}
        )
        self.webhook_dispatcher(event_type, enriched)

    def format_issue_payload(
        self, issue: dict[str, Any], base_url: str = "http://localhost:8002"
    ) -> dict[str, Any]:
        return {
            "number": issue["number"],
            "title": issue["title"],
            "body": issue["body"],
            "state": issue["state"],
            "labels": [{"name": name} for name in issue["labels"]],
            "milestone": dict(issue["milestone"]) if issue["milestone"] else None,
            "created_at": issue["created_at"],
            "html_url": f"{base_url.rstrip('/')}/issues/{issue['number']}",
        }

    # --- GHEC-compatible REST API operations (called by backend, no Webhook echo) ---

    def api_create_issue(
        self, title: str, body: str = "", labels: list[str] | None = None
    ) -> dict[str, Any]:
        num = self.next_ids["issue"]
        self.next_ids["issue"] += 1
        issue = {
            "number": num,
            "title": title,
            "body": body,
            "state": "open",
            "labels": list(labels or []),
            "milestone": None,
            "author": "github-app[bot]",
            "created_at": now_iso(),
            "comments": [],
        }
        self.issues[num] = issue
        return issue

    def api_create_comment(self, issue_number: int, body: str) -> dict[str, Any]:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")
        cid = self.next_ids["comment"]
        self.next_ids["comment"] += 1
        cmt = {
            "id": cid,
            "body": body,
            "author": "github-app[bot] (Portal Sync)",
            "created_at": now_iso(),
        }
        issue["comments"].append(cmt)
        return cmt

    # --- Interactive simulator operations (emit signed Webhooks) ---

    @staticmethod
    def _dedupe_labels(labels: list[str] | None) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for raw in labels or []:
            name = raw.strip()
            if name and name not in seen:
                seen.add(name)
                result.append(name)
        return result

    def sim_create_issue(
        self,
        title: str,
        body: str = "",
        labels: list[str] | None = None,
        milestone_num: int | None = None,
    ) -> dict[str, Any]:
        num = self.next_ids["issue"]
        self.next_ids["issue"] += 1
        milestone = (
            dict(self.milestones[milestone_num])
            if milestone_num is not None and milestone_num in self.milestones
            else None
        )
        issue = {
            "number": num,
            "title": title.strip(),
            "body": body,
            "state": "open",
            "labels": self._dedupe_labels(labels),
            "milestone": milestone,
            "author": "dev-engineer",
            "created_at": now_iso(),
            "comments": [],
        }
        self.issues[num] = issue
        self._dispatch(
            "issues", {"action": "opened", "issue": self.format_issue_payload(issue)}
        )
        return issue

    def sim_edit_issue(self, issue_number: int, title: str, body: str) -> dict[str, Any]:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")
        clean_title = title.strip()
        if clean_title:
            issue["title"] = clean_title
        issue["body"] = body
        self._dispatch(
            "issues", {"action": "edited", "issue": self.format_issue_payload(issue)}
        )
        return issue

    def sim_set_issue_state(self, issue_number: int, state: str) -> dict[str, Any]:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")
        normalized = "closed" if state == "closed" else "open"
        issue["state"] = normalized
        action = "closed" if normalized == "closed" else "reopened"
        self._dispatch(
            "issues", {"action": action, "issue": self.format_issue_payload(issue)}
        )
        return issue

    def sim_delete_issue(self, issue_number: int) -> dict[str, Any]:
        issue = self.issues.pop(issue_number, None)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")
        self._dispatch(
            "issues", {"action": "deleted", "issue": self.format_issue_payload(issue)}
        )
        return issue

    def sim_update_sidebar(
        self,
        issue_number: int,
        labels: list[str],
        milestone_num: int | None,
    ) -> dict[str, Any]:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")

        old_labels = list(issue["labels"])
        new_labels = self._dedupe_labels(labels)
        was_visible = is_issue_portal_visible(old_labels)
        now_visible = is_issue_portal_visible(new_labels)
        removed_labels = set(old_labels) - set(new_labels)
        added_labels = set(new_labels) - set(old_labels)

        old_ms_num = issue["milestone"]["number"] if issue["milestone"] else None
        new_ms = (
            dict(self.milestones[milestone_num])
            if milestone_num is not None and milestone_num in self.milestones
            else None
        )
        new_ms_num = new_ms["number"] if new_ms else None

        issue["labels"] = new_labels
        issue["milestone"] = new_ms

        if was_visible and not now_visible:
            action = "unlabeled"
        elif not was_visible and now_visible:
            action = "labeled"
        elif removed_labels and not added_labels:
            action = "unlabeled"
        elif added_labels:
            action = "labeled"
        elif old_ms_num != new_ms_num:
            action = "milestoned" if new_ms_num is not None else "demilestoned"
        else:
            action = "edited"

        self._dispatch(
            "issues", {"action": action, "issue": self.format_issue_payload(issue)}
        )
        return issue

    def sim_legacy_update_issue(
        self,
        issue_number: int,
        *,
        state: str = "open",
        status_label: str = "",
        milestone_num: int | None = None,
        portal_visible: bool = False,
    ) -> dict[str, Any]:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")

        was_portal = PORTAL_LABEL in issue["labels"]
        kept_labels = [
            lbl
            for lbl in issue["labels"]
            if not lbl.startswith("status:") and lbl != PORTAL_LABEL
        ]
        if portal_visible:
            kept_labels.insert(0, PORTAL_LABEL)
        if status_label:
            kept_labels.append(status_label)

        issue["labels"] = self._dedupe_labels(kept_labels)
        issue["state"] = "closed" if state == "closed" else "open"

        old_ms_num = issue["milestone"]["number"] if issue["milestone"] else None
        if milestone_num is not None and milestone_num in self.milestones:
            issue["milestone"] = dict(self.milestones[milestone_num])
            action = "milestoned"
        else:
            issue["milestone"] = None
            action = "demilestoned" if old_ms_num is not None else "edited"

        if was_portal and not portal_visible:
            action = "unlabeled"
        elif not was_portal and portal_visible:
            action = "labeled"

        self._dispatch(
            "issues", {"action": action, "issue": self.format_issue_payload(issue)}
        )
        return issue

    def sim_create_comment(
        self,
        issue_number: int,
        body: str,
        *,
        attach_sample_image: bool = False,
        self_base_url: str = "http://mock-ghe:8002",
    ) -> dict[str, Any]:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")

        full_body = body.strip()
        if attach_sample_image:
            img_url = f"{self_base_url.rstrip('/')}/private-assets/dev-diagram.png"
            full_body = f"{full_body}\n\n![開発チーム添付図]({img_url})"

        cid = self.next_ids["comment"]
        self.next_ids["comment"] += 1
        cmt = {
            "id": cid,
            "body": full_body,
            "author": "dev-engineer (GHEC Developer)",
            "created_at": now_iso(),
        }
        issue["comments"].append(cmt)
        self._dispatch(
            "issue_comment",
            {
                "action": "created",
                "issue": self.format_issue_payload(issue),
                "comment": {
                    "id": cid,
                    "body": full_body,
                    "created_at": cmt["created_at"],
                },
            },
        )
        return cmt

    def sim_edit_comment(
        self, issue_number: int, comment_id: int, body: str
    ) -> dict[str, Any]:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")
        target = next((c for c in issue["comments"] if c["id"] == comment_id), None)
        if target is None:
            raise KeyError(f"Comment #{comment_id} not found")
        target["body"] = body.strip()
        target["updated_at"] = now_iso()
        self._dispatch(
            "issue_comment",
            {
                "action": "edited",
                "issue": self.format_issue_payload(issue),
                "comment": {
                    "id": comment_id,
                    "body": target["body"],
                    "created_at": target["created_at"],
                    "updated_at": target["updated_at"],
                },
            },
        )
        return target

    def sim_delete_comment(
        self, issue_number: int, comment_id: int
    ) -> dict[str, Any] | None:
        issue = self.issues.get(issue_number)
        if issue is None:
            raise KeyError(f"Issue #{issue_number} not found")
        target = next((c for c in issue["comments"] if c["id"] == comment_id), None)
        if target is None:
            return None
        issue["comments"] = [c for c in issue["comments"] if c["id"] != comment_id]
        self._dispatch(
            "issue_comment",
            {
                "action": "deleted",
                "issue": self.format_issue_payload(issue),
                "comment": {"id": comment_id, "body": target["body"]},
            },
        )
        return target

    def sim_create_milestone(
        self, title: str, due_on: str = "", description: str = ""
    ) -> dict[str, Any]:
        num = self.next_ids["milestone"]
        self.next_ids["milestone"] += 1
        ms = {
            "number": num,
            "title": title.strip(),
            "description": description.strip(),
            "state": "open",
            "due_on": _normalize_due_on(due_on),
        }
        self.milestones[num] = ms
        self._dispatch("milestone", {"action": "created", "milestone": dict(ms)})
        return ms

    def _sync_milestone_snapshot(self, ms: dict[str, Any]) -> None:
        num = ms["number"]
        for iss in self.issues.values():
            if iss["milestone"] and iss["milestone"]["number"] == num:
                iss["milestone"] = dict(ms)

    def sim_edit_milestone(
        self,
        milestone_num: int,
        title: str,
        due_on: str = "",
        description: str = "",
    ) -> dict[str, Any]:
        ms = self.milestones.get(milestone_num)
        if ms is None:
            raise KeyError(f"Milestone #{milestone_num} not found")
        clean_title = title.strip()
        if clean_title:
            ms["title"] = clean_title
        ms["due_on"] = _normalize_due_on(due_on)
        ms["description"] = description.strip()
        self._sync_milestone_snapshot(ms)
        self._dispatch("milestone", {"action": "edited", "milestone": dict(ms)})
        return ms

    def sim_set_milestone_state(self, milestone_num: int, state: str) -> dict[str, Any]:
        ms = self.milestones.get(milestone_num)
        if ms is None:
            raise KeyError(f"Milestone #{milestone_num} not found")
        normalized = "closed" if state == "closed" else "open"
        ms["state"] = normalized
        action = "closed" if normalized == "closed" else "opened"
        self._sync_milestone_snapshot(ms)
        self._dispatch("milestone", {"action": action, "milestone": dict(ms)})
        return ms

    def sim_delete_milestone(self, milestone_num: int) -> dict[str, Any]:
        ms = self.milestones.pop(milestone_num, None)
        if ms is None:
            raise KeyError(f"Milestone #{milestone_num} not found")
        for iss in self.issues.values():
            if iss["milestone"] and iss["milestone"]["number"] == milestone_num:
                iss["milestone"] = None
        self._dispatch("milestone", {"action": "deleted", "milestone": dict(ms)})
        return ms

    # --- Filtering & aggregation helpers ---

    def filter_issues(
        self,
        *,
        state: str = "open",
        label: str = "",
        milestone: str = "",
        q: str = "",
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        q_lower = q.strip().lower()
        ms_filter = milestone.strip()
        label_filter = label.strip()

        for num in sorted(self.issues.keys(), reverse=True):
            iss = self.issues[num]
            if state in ("open", "closed") and iss["state"] != state:
                continue
            if label_filter and label_filter not in iss["labels"]:
                continue
            if ms_filter in ("none", "unassigned"):
                if iss["milestone"] is not None:
                    continue
            elif ms_filter:
                try:
                    ms_num = int(ms_filter)
                except ValueError:
                    continue
                if not iss["milestone"] or iss["milestone"]["number"] != ms_num:
                    continue
            if q_lower:
                haystack = f"#{num} {iss['title']} {iss['body']}".lower()
                if q_lower not in haystack:
                    continue
            results.append(iss)
        return results

    def milestone_stats(self, milestone_num: int) -> dict[str, int]:
        open_count = 0
        closed_count = 0
        portal_visible = 0
        for iss in self.issues.values():
            if iss["milestone"] and iss["milestone"]["number"] == milestone_num:
                if iss["state"] == "closed":
                    closed_count += 1
                else:
                    open_count += 1
                if is_issue_portal_visible(iss["labels"]):
                    portal_visible += 1
        total = open_count + closed_count
        progress_pct = int(round((closed_count / total) * 100)) if total else 0
        return {
            "total": total,
            "open": open_count,
            "closed": closed_count,
            "progress_pct": progress_pct,
            "portal_visible": portal_visible,
        }
