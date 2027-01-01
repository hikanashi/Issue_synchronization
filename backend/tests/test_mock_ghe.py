from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
for p in (str(REPO_ROOT), str(BACKEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)
sys.path.append(str(REPO_ROOT / "mock_ghe"))

from app.config import load_portal_config
from app.repositories.store import InMemoryRepository
from app.services.github_client import DownloadedAsset, FakeGitHubClient
from app.services.portal_service import PortalService
from app.services.s3_attachments import InMemoryAttachmentService
from app.services.webhook_sync import WebhookSyncService
from mock_ghe import app as mock_app
from mock_ghe import core, ui


class MockGheTestCase(unittest.TestCase):
    def test_markdown_renderer_features_and_xss_safety(self) -> None:
        md = (
            "<!-- internal-secret-comment -->\n"
            "# 見出し1\n\n"
            "本文に **太字** と *斜体* と `code` と <script>alert(1)</script>。\n\n"
            "| 項目 | 内容 |\n"
            "| :--- | :--- |\n"
            "| 要望ID | `req_2` |\n\n"
            "- [x] 完了タスク\n"
            "- [ ] 未完了タスク\n\n"
            "![図](http://mock-ghe:8002/private-assets/dev-diagram.png)\n"
            "[安全なリンク](https://example.com/docs) "
            "[危険なリンク](javascript:alert(1))\n\n"
            "```python\n"
            "print('<safe>')\n"
            "```\n"
        )
        rendered = ui.render_markdown(md)

        self.assertNotIn("internal-secret-comment", rendered)
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertNotIn("javascript:alert", rendered)
        self.assertIn("<h1>見出し1</h1>", rendered)
        self.assertIn("<strong>太字</strong>", rendered)
        self.assertIn("<em>斜体</em>", rendered)
        self.assertIn("<code>code</code>", rendered)
        self.assertIn('<table class="md-table">', rendered)
        self.assertIn("<th>項目</th>", rendered)
        self.assertIn("checked", rendered)
        self.assertIn('src="/sim/assets/dev-diagram.png"', rendered)
        self.assertIn('href="https://example.com/docs"', rendered)
        self.assertIn("&lt;safe&gt;", rendered)

    def test_markdown_renderer_does_not_expand_user_supplied_tokens(self) -> None:
        rendered = ui.render_markdown(
            "![\x00TOK1\x00](https://example.com/onerror=alert(1)//) "
            "![safe](https://example.com/safe.png)"
        )

        self.assertNotIn('alt="<img', rendered)
        self.assertEqual(rendered.count("<img"), 2)

    def test_custom_label_badge_encodes_query_value(self) -> None:
        store = core.MockGheStore()
        issue = store.sim_create_issue(
            "Custom label",
            labels=["C++&infra"],
        )

        rendered = ui.render_issue_detail_page(store, issue["number"])

        self.assertIn('href="/issues?label=C%2B%2B%26infra"', rendered)

    def test_store_operations_emit_expected_webhooks(self) -> None:
        events: list[tuple[str, dict[str, Any]]] = []

        def capture(event_type: str, payload: dict[str, Any]) -> None:
            events.append((event_type, payload))

        store = core.MockGheStore(webhook_dispatcher=capture)

        iss = store.sim_create_issue(
            title="代理起票テスト",
            body="本文",
            labels=["customer-portal", "category:feature"],
            milestone_num=1,
        )
        num = iss["number"]
        self.assertEqual(events[-1][0], "issues")
        self.assertEqual(events[-1][1]["action"], "opened")
        self.assertEqual(events[-1][1]["issue"]["milestone"]["number"], 1)
        self.assertEqual(
            events[-1][1]["issue"]["html_url"], f"http://localhost:8002/issues/{num}"
        )

        store.sim_edit_issue(num, title="代理起票テスト更新", body="更新本文")
        self.assertEqual(events[-1][1]["action"], "edited")

        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature", "status:planned"], milestone_num=1
        )
        self.assertEqual(events[-1][1]["action"], "labeled")

        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature", "status:planned"], milestone_num=2
        )
        self.assertEqual(events[-1][1]["action"], "milestoned")

        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature", "status:planned"], milestone_num=None
        )
        self.assertEqual(events[-1][1]["action"], "demilestoned")

        store.sim_update_sidebar(num, labels=["category:feature"], milestone_num=None)
        self.assertEqual(events[-1][1]["action"], "unlabeled")

        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature"], milestone_num=1
        )
        self.assertEqual(events[-1][1]["action"], "labeled")

        store.sim_set_issue_state(num, "closed")
        self.assertEqual(events[-1][1]["action"], "closed")
        store.sim_set_issue_state(num, "open")
        self.assertEqual(events[-1][1]["action"], "reopened")

        cmt = store.sim_create_comment(num, "/public 返信です", attach_sample_image=True)
        self.assertEqual(events[-1][0], "issue_comment")
        self.assertEqual(events[-1][1]["action"], "created")
        self.assertIn("/private-assets/dev-diagram.png", cmt["body"])

        store.sim_edit_comment(num, cmt["id"], "社内確認に戻しました")
        self.assertEqual(events[-1][1]["action"], "edited")

        store.sim_delete_comment(num, cmt["id"])
        self.assertEqual(events[-1][1]["action"], "deleted")

        ms = store.sim_create_milestone("v2.0.0", due_on="2027-06-30", description="メジャー")
        self.assertEqual((events[-1][0], events[-1][1]["action"]), ("milestone", "created"))
        ms_num = ms["number"]
        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature"], milestone_num=ms_num
        )
        store.sim_edit_milestone(ms_num, "v2.0.1", due_on="2027-07-15", description="修正")
        self.assertEqual((events[-1][0], events[-1][1]["action"]), ("milestone", "edited"))
        self.assertEqual(store.issues[num]["milestone"]["title"], "v2.0.1")

        store.sim_set_milestone_state(ms_num, "closed")
        self.assertEqual((events[-1][0], events[-1][1]["action"]), ("milestone", "closed"))

        store.sim_delete_milestone(ms_num)
        self.assertEqual((events[-1][0], events[-1][1]["action"]), ("milestone", "deleted"))
        self.assertIsNone(store.issues[num]["milestone"])

        store.sim_delete_issue(num)
        self.assertEqual((events[-1][0], events[-1][1]["action"]), ("issues", "deleted"))
        self.assertNotIn(num, store.issues)

    def test_end_to_end_sync_with_webhook_service_and_portal(self) -> None:
        config = load_portal_config(REPO_ROOT / "config")
        repo = InMemoryRepository()
        github = FakeGitHubClient()
        github.assets["http://mock-ghe:8002/private-assets/dev-diagram.png"] = DownloadedAsset(
            data=core.SAMPLE_PNG_BYTES,
            content_type="image/png",
            filename="dev-diagram.png",
        )
        attachments = InMemoryAttachmentService()
        portal = PortalService(
            portal_config=config,
            repository=repo,
            github_client=github,
            attachment_storage=attachments,
            portal_base_url="https://portal.example.com",
        )
        webhook = WebhookSyncService(
            portal_config=config,
            repository=repo,
            github_client=github,
            attachment_storage=attachments,
        )

        store = core.MockGheStore(
            webhook_dispatcher=lambda evt, payload: webhook.handle_event(evt, payload)
        )

        iss = store.sim_create_issue(
            title="CSV出力の項目追加",
            body="## 依頼内容\n\n出力列に更新日時を追加します。",
            labels=["customer-portal", "category:feature"],
            milestone_num=1,
        )
        req_id = f"req_{iss['number']}"
        self.assertEqual(len(portal.list_requests()), 1)

        cmt = store.sim_create_comment(
            iss["number"],
            "/public 対応内容を添付します。",
            attach_sample_image=True,
        )
        detail = portal.get_request_detail(req_id)
        self.assertEqual(len(detail["comments"]), 1)
        self.assertEqual(len(detail["comments"][0]["attachments"]), 1)

        store.sim_edit_comment(iss["number"], cmt["id"], "社内確認中のため取り下げ")
        self.assertEqual(portal.get_request_detail(req_id)["comments"], [])

        store.sim_update_sidebar(iss["number"], labels=["category:feature"], milestone_num=1)
        self.assertEqual(portal.list_requests(), [])

    def test_github_light_pages_render(self) -> None:
        store = core.MockGheStore()
        store.record_webhook_log(
            event_type="issues",
            action="opened",
            status="200",
            response='{"status":"ok"}',
            payload_summary='{"action":"opened"}',
        )
        iss = store.sim_create_issue(
            title="テスト要望",
            body="### 背景\n\nテスト本文",
            labels=["customer-portal", "category:feature"],
            milestone_num=1,
        )
        store.sim_create_comment(iss["number"], "/public 公開返信")

        list_html = ui.render_issues_list_page(store, state="open")
        self.assertIn("--bg-canvas: #ffffff", list_html)
        self.assertIn("New issue", list_html)
        self.assertIn("テスト要望", list_html)
        self.assertIn("ユーザーポータル公開中", list_html)

        new_html = ui.render_new_issue_page(store)
        self.assertIn("Create new issue", new_html)
        self.assertIn('name="labels"', new_html)

        detail_html = ui.render_issue_detail_page(store, iss["number"])
        self.assertIn("two-col-layout", detail_html)
        self.assertIn("Labels / Milestone を適用", detail_html)
        self.assertIn("Update comment", detail_html)
        self.assertIn("ユーザー公開 (/public)", detail_html)
        self.assertIn("<h3>背景</h3>", detail_html)

        ms_html = ui.render_milestones_page(store, state="open")
        self.assertIn("progress-fill", ms_html)
        self.assertIn("公開要望との紐づき: <strong>1件</strong>", ms_html)

        wh_html = ui.render_webhooks_page(
            store, webhook_target_url="http://backend:8000/webhooks/github"
        )
        self.assertIn("Recent Deliveries", wh_html)
        self.assertIn("issues.opened", wh_html)

    def test_portal_create_request_patches_real_request_id_into_ghe_issue_links(self) -> None:
        config = load_portal_config(REPO_ROOT / "config")
        repo = InMemoryRepository()
        github = FakeGitHubClient()
        attachments = InMemoryAttachmentService()
        portal = PortalService(
            portal_config=config,
            repository=repo,
            github_client=github,
            attachment_storage=attachments,
            portal_base_url="https://portal.example.com",
        )

        upload = portal.create_presigned_upload(
            filename="screen.png",
            content_type="image/png",
            size_bytes=1234,
            user_sub="sub-user",
        )
        att_id = upload.attachment.attachment_id
        created = portal.create_request(
            title="添付リンク修正テスト",
            category_id="feature",
            answers={
                "background": "背景",
                "proposal": "提案",
                "priority": "中（業務効率化のため改善したい）",
            },
            attachment_ids=[att_id],
            user_email="user@example.com",
            user_name="テストユーザー",
            user_sub="sub-user",
        )
        self.assertEqual(created["request_id"], "req_101")
        gh_body = github.created_issues[0]["body"]
        self.assertNotIn("id=pending", gh_body)
        self.assertNotIn("portal-request-id: pending", gh_body)
        self.assertIn("<!-- portal-request-id: req_101 -->", gh_body)
        self.assertIn(
            f"https://portal.example.com/requests?id=req_101#attachment-{att_id}",
            gh_body,
        )

        store = core.MockGheStore()
        api_iss = store.api_create_issue(title="初期", body="pending body", labels=["customer-portal"])
        updated = store.api_update_issue(api_iss["number"], body="updated body")
        self.assertEqual(updated["body"], "updated body")
        with self.assertRaises(KeyError):
            store.api_update_issue(99999, body="missing")

    def test_store_state_file_persists_across_restarts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "mock_ghe_state.json"
            s1 = core.MockGheStore(state_file=state_path)
            self.assertTrue(state_path.exists())

            ms = s1.sim_create_milestone(
                title="v2.1.0", due_on="2027-09-30", description="永続化テスト"
            )
            iss = s1.api_create_issue(
                title="永続化Issue",
                body="初期本文",
                labels=["customer-portal", "category:feature"],
            )
            s1.api_update_issue(iss["number"], body="更新後本文")
            cmt = s1.api_create_comment(iss["number"], "コメント本文")
            s1.record_webhook_log(
                event_type="issues",
                action="opened",
                status="200",
                response='{"status":"ok"}',
            )

            # Re-instantiate against same JSON state file (simulates container restart)
            s2 = core.MockGheStore(state_file=state_path)
            self.assertIn(ms["number"], s2.milestones)
            self.assertEqual(s2.milestones[ms["number"]]["title"], "v2.1.0")
            self.assertIn(iss["number"], s2.issues)
            self.assertEqual(s2.issues[iss["number"]]["body"], "更新後本文")
            self.assertEqual(len(s2.issues[iss["number"]]["comments"]), 1)
            self.assertEqual(s2.issues[iss["number"]]["comments"][0]["id"], cmt["id"])
            self.assertEqual(len(s2.webhook_logs), 1)
            self.assertEqual(s2.next_ids["issue"], iss["number"] + 1)
            self.assertEqual(s2.next_ids["comment"], cmt["id"] + 1)
            self.assertEqual(s2.next_ids["milestone"], ms["number"] + 1)

            # Next created issue continues numbering without colliding
            iss_next = s2.api_create_issue(title="次Issue", body="", labels=[])
            self.assertEqual(iss_next["number"], iss["number"] + 1)

    def test_corrupt_state_does_not_restore_partially_loaded_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "mock_ghe_state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "issues": {
                            "2": {
                                "number": 2,
                                "title": "Must not survive corrupt state",
                                "body": "",
                                "state": "open",
                                "labels": [],
                                "milestone": None,
                                "author": "dev-engineer",
                                "created_at": "2026-01-01T00:00:00+00:00",
                                "comments": [],
                            }
                        },
                        "next_ids": {"issue": "invalid"},
                    }
                ),
                encoding="utf-8",
            )

            store = core.MockGheStore(state_file=state_path)

            self.assertEqual(set(store.issues), {1})
            self.assertEqual(store.next_ids["issue"], 2)
            created = store.api_create_issue("New issue")
            self.assertEqual(created["number"], 2)
            self.assertNotEqual(
                store.issues[2]["title"], "Must not survive corrupt state"
            )

    def test_concurrent_simulator_writes_preserve_state_and_dispatch_webhooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "mock_ghe_state.json"
            events: list[tuple[str, dict[str, Any]]] = []

            def dispatch(event_type: str, payload: dict[str, Any]) -> None:
                events.append((event_type, payload))

            store = core.MockGheStore(
                state_file=state_path, webhook_dispatcher=dispatch
            )
            with ThreadPoolExecutor(max_workers=8) as pool:
                created = list(
                    pool.map(
                        lambda index: store.sim_create_issue(f"Concurrent {index}"),
                        range(32),
                    )
                )

            numbers = {issue["number"] for issue in created}
            self.assertEqual(len(numbers), 32)
            self.assertEqual(len(events), 32)
            self.assertTrue(all(event == "issues" for event, _ in events))

            restored = core.MockGheStore(state_file=state_path)
            self.assertEqual(len(restored.issues), 33)
            self.assertEqual(restored.next_ids["issue"], 34)


class MockGheAsyncRouteTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_simulator_webhook_operations_run_off_event_loop(self) -> None:
        class FakeForm:
            def get(self, _key: str, default: str = "") -> str:
                return default

            def getlist(self, _key: str) -> list[str]:
                return []

        class FakeRequest:
            async def form(self) -> FakeForm:
                return FakeForm()

        class FakeStore:
            def __init__(self) -> None:
                self.thread_ids: list[int] = []

            def sim_create_issue(
                self, _title: str, _body: str, _labels: list[str], _milestone_num: int | None
            ) -> dict[str, int]:
                self.thread_ids.append(threading.get_ident())
                return {"number": 42}

            def sim_update_sidebar(
                self, _issue_number: int, _labels: list[str], _milestone_num: int | None
            ) -> None:
                self.thread_ids.append(threading.get_ident())

        store = FakeStore()
        original_store = mock_app.STORE
        loop_thread = threading.get_ident()
        mock_app.STORE = store
        try:
            await mock_app.sim_create_issue(FakeRequest())
            await mock_app.sim_update_sidebar(42, FakeRequest())
        finally:
            mock_app.STORE = original_store

        self.assertEqual(len(store.thread_ids), 2)
        self.assertTrue(all(thread_id != loop_thread for thread_id in store.thread_ids))


if __name__ == "__main__":
    unittest.main()
