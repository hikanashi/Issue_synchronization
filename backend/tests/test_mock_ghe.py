"""Unit and integration tests for Mock GHEC core logic, Markdown renderer, and Light UI."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
for p in (str(REPO_ROOT), str(BACKEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.config import load_portal_config
from app.repositories.store import InMemoryRepository
from app.services.github_client import DownloadedAsset, FakeGitHubClient
from app.services.portal_service import PortalService
from app.services.s3_attachments import InMemoryAttachmentService
from app.services.webhook_sync import WebhookSyncService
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

    def test_store_operations_emit_expected_webhooks(self) -> None:
        events: list[tuple[str, dict[str, Any]]] = []

        def capture(event_type: str, payload: dict[str, Any]) -> None:
            events.append((event_type, payload))

        store = core.MockGheStore(webhook_dispatcher=capture)

        # Create issue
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

        # Edit issue
        store.sim_edit_issue(num, title="代理起票テスト更新", body="更新本文")
        self.assertEqual(events[-1][1]["action"], "edited")

        # Sidebar: add label -> labeled
        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature", "status:planned"], milestone_num=1
        )
        self.assertEqual(events[-1][1]["action"], "labeled")

        # Sidebar: change milestone -> milestoned
        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature", "status:planned"], milestone_num=2
        )
        self.assertEqual(events[-1][1]["action"], "milestoned")

        # Sidebar: clear milestone -> demilestoned
        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature", "status:planned"], milestone_num=None
        )
        self.assertEqual(events[-1][1]["action"], "demilestoned")

        # Sidebar: remove portal label -> unlabeled
        store.sim_update_sidebar(num, labels=["category:feature"], milestone_num=None)
        self.assertEqual(events[-1][1]["action"], "unlabeled")

        # Sidebar: restore portal label -> labeled
        store.sim_update_sidebar(
            num, labels=["customer-portal", "category:feature"], milestone_num=1
        )
        self.assertEqual(events[-1][1]["action"], "labeled")

        # Close / reopen issue
        store.sim_set_issue_state(num, "closed")
        self.assertEqual(events[-1][1]["action"], "closed")
        store.sim_set_issue_state(num, "open")
        self.assertEqual(events[-1][1]["action"], "reopened")

        # Comment create / edit / delete
        cmt = store.sim_create_comment(num, "/public 返信です", attach_sample_image=True)
        self.assertEqual(events[-1][0], "issue_comment")
        self.assertEqual(events[-1][1]["action"], "created")
        self.assertIn("/private-assets/dev-diagram.png", cmt["body"])

        store.sim_edit_comment(num, cmt["id"], "社内確認に戻しました")
        self.assertEqual(events[-1][1]["action"], "edited")

        store.sim_delete_comment(num, cmt["id"])
        self.assertEqual(events[-1][1]["action"], "deleted")

        # Milestone create / edit / close / delete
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

        # Delete issue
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

        # Agency-created portal issue appears in portal
        iss = store.sim_create_issue(
            title="CSV出力の項目追加",
            body="## 依頼内容\n\n出力列に更新日時を追加します。",
            labels=["customer-portal", "category:feature"],
            milestone_num=1,
        )
        req_id = f"req_{iss['number']}"
        self.assertEqual(len(portal.list_requests()), 1)

        # Public comment with private image syncs and mirrors
        cmt = store.sim_create_comment(
            iss["number"],
            "/public 対応内容を添付します。",
            attach_sample_image=True,
        )
        detail = portal.get_request_detail(req_id)
        self.assertEqual(len(detail["comments"]), 1)
        self.assertEqual(len(detail["comments"][0]["attachments"]), 1)

        # Editing comment to remove /public retracts it immediately
        store.sim_edit_comment(iss["number"], cmt["id"], "社内確認中のため取り下げ")
        self.assertEqual(portal.get_request_detail(req_id)["comments"], [])

        # Removing customer-portal label hides request from portal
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
        self.assertIn("顧客ポータル公開中", list_html)

        new_html = ui.render_new_issue_page(store)
        self.assertIn("Create new issue", new_html)
        self.assertIn('name="labels"', new_html)

        detail_html = ui.render_issue_detail_page(store, iss["number"])
        self.assertIn("two-col-layout", detail_html)
        self.assertIn("Labels / Milestone を適用", detail_html)
        self.assertIn("Update comment", detail_html)
        self.assertIn("顧客公開 (/public)", detail_html)
        self.assertIn("<h3>背景</h3>", detail_html)

        ms_html = ui.render_milestones_page(store, state="open")
        self.assertIn("progress-fill", ms_html)
        self.assertIn("公開要望との紐づき: <strong>1件</strong>", ms_html)

        wh_html = ui.render_webhooks_page(
            store, webhook_target_url="http://backend:8000/webhooks/github"
        )
        self.assertIn("Recent Deliveries", wh_html)
        self.assertIn("issues.opened", wh_html)


if __name__ == "__main__":
    unittest.main()
