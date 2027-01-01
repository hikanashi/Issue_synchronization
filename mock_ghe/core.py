from __future__ import annotations

import hashlib
import hmac
import json
import os
import struct
import zlib
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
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
    "status:not-planned",
)

LABELS_CATALOG: dict[str, dict[str, str]] = {
    "customer-portal": {
        "name": "customer-portal",
        "bg": "#ddf4ff",
        "fg": "#0969da",
        "border": "#54aeff66",
        "dot": "#0969da",
        "description": "【必須】ユーザーポータル公開ホワイトリスト",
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
        "description": "進行ステータス：完了（リリース済）",
    },
    "status:not-planned": {
        "name": "status:not-planned",
        "bg": "#eff1f3",
        "fg": "#57606a",
        "border": "#d0d7de",
        "dot": "#656d76",
        "description": "進行ステータス：完了（対応見送り）",
    },
    "internal": {
        "name": "internal",
        "bg": "#eff1f3",
        "fg": "#57606a",
        "border": "#d0d7de",
        "dot": "#656d76",
        "description": "社内タスク（ユーザー非公開）",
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
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()


def is_issue_portal_visible(labels: list[str]) -> bool:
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
    width, height = 160, 80
    raw_rows: list[bytes] = []
    for y in range(height):
        row = bytearray([0])  # filter type 0
        for x in range(width):
            border = x < 3 or x >= width - 3 or y < 3 or y >= height - 3
            grid = (x % 20 == 0) or (y % 20 == 0)
            if border:
                row.extend((9, 105, 218))
            elif 30 <= x <= 130 and 25 <= y <= 55:
                row.extend((31, 136, 61))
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
    def __init__(
        self,
        *,
        repo_owner: str = "local-enterprise-org",
        repo_name: str = "core-system-repo",
        webhook_dispatcher: WebhookDispatcher | None = None,
        state_file: str | Path | None = None,
    ) -> None:
        self.repo_owner = repo_owner
        self.repo_name = repo_name
        self.webhook_dispatcher = webhook_dispatcher
        self.state_file: Path | None = Path(state_file) if state_file else None
        self._state_lock = RLock()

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
                    "ユーザーポータルには一切公開されません。\n\n"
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

        if self.state_file is not None:
            if self.state_file.exists():
                self._load_state()
            else:
                self._persist()

    def _load_state(self) -> None:
        assert self.state_file is not None
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Invalid state format")

            milestones = dict(self.milestones)
            issues = dict(self.issues)
            webhook_logs = list(self.webhook_logs)
            next_ids = dict(self.next_ids)

            if "milestones" in raw:
                loaded_ms = raw["milestones"]
                if not isinstance(loaded_ms, dict) or any(
                    not isinstance(value, dict) for value in loaded_ms.values()
                ):
                    raise ValueError("Invalid milestones in state file")
                milestones = {int(key): value for key, value in loaded_ms.items()}

            if "issues" in raw:
                loaded_issues = raw["issues"]
                if not isinstance(loaded_issues, dict) or any(
                    not isinstance(value, dict) for value in loaded_issues.values()
                ):
                    raise ValueError("Invalid issues in state file")
                issues = {int(key): value for key, value in loaded_issues.items()}

            if "webhook_logs" in raw:
                loaded_logs = raw["webhook_logs"]
                if not isinstance(loaded_logs, list) or any(
                    not isinstance(value, dict) for value in loaded_logs
                ):
                    raise ValueError("Invalid webhook logs in state file")
                webhook_logs = loaded_logs[:30]

            if "next_ids" in raw:
                loaded_next = raw["next_ids"]
                if not isinstance(loaded_next, dict):
                    raise ValueError("Invalid ID counters in state file")
                for key in ("issue", "comment", "milestone"):
                    if key in loaded_next:
                        next_ids[key] = int(loaded_next[key])

            max_issue = max(issues.keys(), default=0)
            max_ms = max(milestones.keys(), default=0)
            for issue in issues.values():
                comments = issue.get("comments") or []
                if not isinstance(comments, list) or any(
                    not isinstance(comment, dict) for comment in comments
                ):
                    raise ValueError("Invalid comments in issue state")
            max_cmt = max(
                (
                    int(comment["id"])
                    for issue in issues.values()
                    for comment in (issue.get("comments") or [])
                    if "id" in comment
                ),
                default=1000,
            )
            next_ids["issue"] = max(next_ids["issue"], max_issue + 1)
            next_ids["milestone"] = max(next_ids["milestone"], max_ms + 1)
            next_ids["comment"] = max(next_ids["comment"], max_cmt + 1)
        except (OSError, TypeError, ValueError):
            self._persist()
            return

        self.milestones = milestones
        self.issues = issues
        self.webhook_logs = webhook_logs
        self.next_ids = next_ids

    def _persist(self) -> None:
        if self.state_file is None:
            return
        with self._state_lock:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "milestones": {str(k): v for k, v in self.milestones.items()},
                "issues": {str(k): v for k, v in self.issues.items()},
                "next_ids": dict(self.next_ids),
                "webhook_logs": self.webhook_logs[:30],
            }
            tmp_path = self.state_file.with_suffix(self.state_file.suffix + ".tmp")
            tmp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(tmp_path, self.state_file)

    def record_webhook_log(
        self,
        *,
        event_type: str,
        action: str,
        status: str,
        response: str,
        payload_summary: str = "",
    ) -> None:
        with self._state_lock:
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
            self._persist()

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
        with self._state_lock:
            return {
                "number": issue["number"],
                "title": issue["title"],
                "body": issue["body"],
                "state": issue["state"],
                "state_reason": issue.get("state_reason"),
                "labels": [{"name": name} for name in issue["labels"]],
                "milestone": dict(issue["milestone"]) if issue["milestone"] else None,
                "created_at": issue["created_at"],
                "html_url": f"{base_url.rstrip('/')}/issues/{issue['number']}",
            }

    def api_create_issue(
        self, title: str, body: str = "", labels: list[str] | None = None
    ) -> dict[str, Any]:
        with self._state_lock:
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
            self._persist()
        return issue

    def api_update_issue(
        self,
        issue_number: int,
        *,
        title: str | None = None,
        body: str | None = None,
    ) -> dict[str, Any]:
        with self._state_lock:
            issue = self.issues.get(issue_number)
            if issue is None:
                raise KeyError(f"Issue #{issue_number} not found")
            if title is not None:
                issue["title"] = title
            if body is not None:
                issue["body"] = body
            self._persist()
        return issue

    def api_create_comment(self, issue_number: int, body: str) -> dict[str, Any]:
        with self._state_lock:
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
            self._persist()
        return cmt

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
        with self._state_lock:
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
            self._persist()
            payload = self.format_issue_payload(issue)
        self._dispatch("issues", {"action": "opened", "issue": payload})
        return issue

    def sim_edit_issue(self, issue_number: int, title: str, body: str) -> dict[str, Any]:
        with self._state_lock:
            issue = self.issues.get(issue_number)
            if issue is None:
                raise KeyError(f"Issue #{issue_number} not found")
            clean_title = title.strip()
            if clean_title:
                issue["title"] = clean_title
            issue["body"] = body
            self._persist()
            payload = self.format_issue_payload(issue)
        self._dispatch("issues", {"action": "edited", "issue": payload})
        return issue

    def sim_set_issue_state(
        self,
        issue_number: int,
        state: str,
        state_reason: str | None = None,
    ) -> dict[str, Any]:
        with self._state_lock:
            issue = self.issues.get(issue_number)
            if issue is None:
                raise KeyError(f"Issue #{issue_number} not found")
            normalized = "closed" if state == "closed" else "open"
            issue["state"] = normalized
            if normalized == "closed":
                reason = (state_reason or "completed").strip().lower()
                issue["state_reason"] = (
                    "not_planned"
                    if reason in ("not_planned", "duplicate")
                    else "completed"
                )
                action = "closed"
            else:
                issue["state_reason"] = "reopened"
                action = "reopened"
            self._persist()
            payload = self.format_issue_payload(issue)
        self._dispatch("issues", {"action": action, "issue": payload})
        return issue

    def sim_delete_issue(self, issue_number: int) -> dict[str, Any]:
        with self._state_lock:
            issue = self.issues.pop(issue_number, None)
            if issue is None:
                raise KeyError(f"Issue #{issue_number} not found")
            self._persist()
            payload = self.format_issue_payload(issue)
        self._dispatch("issues", {"action": "deleted", "issue": payload})
        return issue

    def sim_update_sidebar(
        self,
        issue_number: int,
        labels: list[str],
        milestone_num: int | None,
    ) -> dict[str, Any]:
        with self._state_lock:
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

            self._persist()
            payload = self.format_issue_payload(issue)
        self._dispatch("issues", {"action": action, "issue": payload})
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
        with self._state_lock:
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

            self._persist()
            payload = self.format_issue_payload(issue)
        self._dispatch("issues", {"action": action, "issue": payload})
        return issue

    def sim_create_comment(
        self,
        issue_number: int,
        body: str,
        *,
        attach_sample_image: bool = False,
        self_base_url: str = "http://mock-ghe:8002",
    ) -> dict[str, Any]:
        with self._state_lock:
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
            self._persist()
            payload = {
                "action": "created",
                "issue": self.format_issue_payload(issue),
                "comment": {
                    "id": cid,
                    "body": full_body,
                    "created_at": cmt["created_at"],
                },
            }
        self._dispatch("issue_comment", payload)
        return cmt

    def sim_edit_comment(
        self, issue_number: int, comment_id: int, body: str
    ) -> dict[str, Any]:
        with self._state_lock:
            issue = self.issues.get(issue_number)
            if issue is None:
                raise KeyError(f"Issue #{issue_number} not found")
            target = next((c for c in issue["comments"] if c["id"] == comment_id), None)
            if target is None:
                raise KeyError(f"Comment #{comment_id} not found")
            target["body"] = body.strip()
            target["updated_at"] = now_iso()
            self._persist()
            payload = {
                "action": "edited",
                "issue": self.format_issue_payload(issue),
                "comment": {
                    "id": comment_id,
                    "body": target["body"],
                    "created_at": target["created_at"],
                    "updated_at": target["updated_at"],
                },
            }
        self._dispatch("issue_comment", payload)
        return target

    def sim_delete_comment(
        self, issue_number: int, comment_id: int
    ) -> dict[str, Any] | None:
        with self._state_lock:
            issue = self.issues.get(issue_number)
            if issue is None:
                raise KeyError(f"Issue #{issue_number} not found")
            target = next((c for c in issue["comments"] if c["id"] == comment_id), None)
            if target is None:
                return None
            issue["comments"] = [c for c in issue["comments"] if c["id"] != comment_id]
            self._persist()
            payload = {
                "action": "deleted",
                "issue": self.format_issue_payload(issue),
                "comment": {"id": comment_id, "body": target["body"]},
            }
        self._dispatch("issue_comment", payload)
        return target

    def sim_create_milestone(
        self, title: str, due_on: str = "", description: str = ""
    ) -> dict[str, Any]:
        with self._state_lock:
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
            self._persist()
            payload = dict(ms)
        self._dispatch("milestone", {"action": "created", "milestone": payload})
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
        with self._state_lock:
            ms = self.milestones.get(milestone_num)
            if ms is None:
                raise KeyError(f"Milestone #{milestone_num} not found")
            clean_title = title.strip()
            if clean_title:
                ms["title"] = clean_title
            ms["due_on"] = _normalize_due_on(due_on)
            ms["description"] = description.strip()
            self._sync_milestone_snapshot(ms)
            self._persist()
            payload = dict(ms)
        self._dispatch("milestone", {"action": "edited", "milestone": payload})
        return ms

    def sim_set_milestone_state(self, milestone_num: int, state: str) -> dict[str, Any]:
        with self._state_lock:
            ms = self.milestones.get(milestone_num)
            if ms is None:
                raise KeyError(f"Milestone #{milestone_num} not found")
            normalized = "closed" if state == "closed" else "open"
            ms["state"] = normalized
            action = "closed" if normalized == "closed" else "opened"
            self._sync_milestone_snapshot(ms)
            self._persist()
            payload = dict(ms)
        self._dispatch("milestone", {"action": action, "milestone": payload})
        return ms

    def sim_delete_milestone(self, milestone_num: int) -> dict[str, Any]:
        with self._state_lock:
            ms = self.milestones.pop(milestone_num, None)
            if ms is None:
                raise KeyError(f"Milestone #{milestone_num} not found")
            for iss in self.issues.values():
                if iss["milestone"] and iss["milestone"]["number"] == milestone_num:
                    iss["milestone"] = None
            self._persist()
            payload = dict(ms)
        self._dispatch("milestone", {"action": "deleted", "milestone": payload})
        return ms

    def filter_issues(
        self,
        *,
        state: str = "open",
        label: str = "",
        milestone: str = "",
        q: str = "",
    ) -> list[dict[str, Any]]:
        with self._state_lock:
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
        with self._state_lock:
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
