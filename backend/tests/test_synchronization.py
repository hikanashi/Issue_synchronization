"""Comprehensive test suite for Customer Request Portal & GitHub Issue Synchronization."""

from __future__ import annotations

import hashlib
import hmac
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event, Lock
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth import extract_user_from_apigw_event, verify_origin_header
from app.config import _minimal_yaml_load, load_portal_config
from app.domain import (
    CustomerRequestRecord,
    MilestoneRecord,
    NotFoundError,
    SignatureVerificationError,
    ValidationError,
)
from app.repositories.store import DynamoDBRepository, InMemoryRepository
from app.services.github_client import (
    DownloadedAsset,
    FakeGitHubClient,
    GitHubAppClient,
    GitHubClientError,
)
from app.services.portal_service import PortalService
from app.services.s3_attachments import InMemoryAttachmentService
from app.services.webhook_sync import WebhookSyncService, verify_github_signature


class _InterleavingRepository(InMemoryRepository):
    def __init__(self) -> None:
        super().__init__()
        self._initial_reads = Barrier(2)
        self._read_lock = Lock()
        self._read_count = 0
        self._pr_saved = Event()

    def get_request(self, request_id: str) -> CustomerRequestRecord | None:
        record = super().get_request(request_id)
        with self._read_lock:
            wait_for_other_handler = self._read_count < 2
            self._read_count += 1
        if wait_for_other_handler:
            self._initial_reads.wait(timeout=5)
        return record

    def save_request(self, record: CustomerRequestRecord) -> None:
        if record.github_state == "closed" and record.merged_pr_number is None:
            if not self._pr_saved.wait(timeout=5):
                raise TimeoutError("PR webhook did not persist its update")
        super().save_request(record)
        if record.merged_pr_number is not None:
            self._pr_saved.set()


class IssueSynchronizationTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_portal_config(REPO_ROOT / "config")
        self.repo = InMemoryRepository()
        self.github = FakeGitHubClient()
        self.attachments = InMemoryAttachmentService()
        self.portal = PortalService(
            portal_config=self.config,
            repository=self.repo,
            github_client=self.github,
            attachment_storage=self.attachments,
            portal_base_url="https://portal.example.com",
        )
        self.webhook = WebhookSyncService(
            portal_config=self.config,
            repository=self.repo,
            github_client=self.github,
            attachment_storage=self.attachments,
        )

    def test_categories_yaml_loaded_with_dynamic_fields(self) -> None:
        """[UT-01] カテゴリ設定の読み込みと動的フォーム項目の取得.

        対象: load_portal_config() および PortalService.list_categories()
        条件: config/（portal.yaml + categories/*.yaml）を読み込んだ状態で呼び出す
        期待値: feature, bug, question の3カテゴリが順序通り取得でき、必須属性・型定義・ステータスマッピングが一致する
        """
        cats = self.portal.list_categories()
        self.assertEqual([c["id"] for c in cats], ["feature", "bug", "question"])
        feature_fields = {f["id"]: f for f in cats[0]["fields"]}
        self.assertIn("background", feature_fields)
        self.assertTrue(feature_fields["background"]["required"])
        self.assertEqual(feature_fields["priority"]["type"], "select")
        self.assertEqual(feature_fields["target_users"]["type"], "checkboxes")
        self.assertIn("status:in-review", self.config.status_label_mapping)

    def test_create_request_converts_form_to_markdown_and_creates_ghe_issue(self) -> None:
        """[UT-02] 要望登録時の添付紐づけ・Markdown変換・GHEC Issue自動起票.

        対象: PortalService.create_presigned_upload() / create_request() / markdown_converter
        条件: サーバー発行済みのPNG画像IDを添付し、featureカテゴリの全項目を入力して登録
        期待値: status=open(受付済)・署名付きGET URL付き(s3_key非公開)で保存され、GHECにラベル・整形済みMarkdown・originマーカー付きIssueが1件作成される
        """
        upload = self.portal.create_presigned_upload(
            filename="screen capture.png",
            content_type="image/png",
            size_bytes=204800,
            user_sub="sub-tanaka",
        )
        created = self.portal.create_request(
            title="CSV一括エクスポート機能の追加",
            category_id="feature",
            answers={
                "background": "毎月手作業でデータを集計しており時間がかかっている",
                "proposal": "一覧画面からワンクリックでCSV出力できるようにしたい",
                "priority": "中（業務効率化のため改善したい）",
                "target_users": ["一般利用者", "管理者・承認者"],
                "desired_date": "2027-03-31",
            },
            attachment_ids=[upload.attachment.attachment_id],
            user_email="tanaka@customer.co.jp",
            user_name="田中 太郎",
            user_sub="sub-tanaka",
        )

        self.assertEqual(created["request_id"], "req_101")
        self.assertEqual(created["category_id"], "feature")
        self.assertEqual(created["status"], "open")
        self.assertEqual(created["status_label"], "受付済")
        self.assertEqual(len(created["attachments"]), 1)
        self.assertNotIn("s3_key", created["attachments"][0])
        self.assertIn("https://example-s3.local/get/", created["attachments"][0]["download_url"])

        # Verify GHEC issue creation & Markdown conversion
        self.assertEqual(len(self.github.created_issues), 1)
        gh_issue = self.github.created_issues[0]
        self.assertEqual(gh_issue["title"], "[機能追加・改善要望] CSV一括エクスポート機能の追加")
        self.assertEqual(gh_issue["labels"], ["customer-portal", "category:feature"])
        self.assertIn("### 背景・現状の課題", gh_issue["body"])
        self.assertIn("毎月手作業でデータを集計しており時間がかかっている", gh_issue["body"])
        self.assertIn("- [x] 一般利用者", gh_issue["body"])
        self.assertIn("### 添付ファイル", gh_issue["body"])
        self.assertIn("<!-- portal-origin: portal -->", gh_issue["body"])

    def test_attachment_names_survive_request_and_comment_reload(self) -> None:
        user = dict(user_sub="owner", user_name="Owner", user_email="owner@example.com")

        def upload(filename: str, content_type: str) -> str:
            result = self.portal.create_presigned_upload(
                filename=filename, content_type=content_type, size_bytes=128, user_sub=user["user_sub"]
            )
            self.assertEqual(result.attachment.filename, filename)
            return result.attachment.attachment_id

        request_name = "画面キャプチャ.png"
        comment_name = "補足資料-01.pdf"
        request = self.portal.create_request(
            title="添付の確認",
            category_id="question",
            answers={"target_feature": "画面", "question_detail": "添付を確認"},
            attachment_ids=[upload(request_name, "image/png")],
            **user,
        )
        comment = self.portal.add_customer_comment(
            request_id=request["request_id"],
            body="補足",
            attachment_ids=[upload(comment_name, "application/pdf")],
            **user,
        )
        detail = self.portal.get_request_detail(request["request_id"])
        for item in (request, detail):
            self.assertEqual(item["attachments"][0]["filename"], request_name)
        for item in (comment, detail["comments"][0]):
            self.assertEqual(item["attachments"][0]["filename"], comment_name)
        self.assertIn(request_name, self.github.created_issues[0]["body"])
        self.assertIn(comment_name, self.github.created_comments[0]["body"])

    def test_request_body_patch_failure_is_retried_for_existing_issue(self) -> None:
        class IntermittentBodyUpdateClient(FakeGitHubClient):
            def __init__(self) -> None:
                super().__init__()
                self.fail_body_updates = 1
                self.body_update_attempts = 0

            def update_issue_body(self, *, issue_number: int, body: str) -> None:
                self.body_update_attempts += 1
                if self.fail_body_updates:
                    self.fail_body_updates -= 1
                    raise GitHubClientError("temporary GitHub failure")
                super().update_issue_body(issue_number=issue_number, body=body)

        github = IntermittentBodyUpdateClient()
        self.portal.github = github
        upload = self.portal.create_presigned_upload(
            filename="recovery.png",
            content_type="image/png",
            size_bytes=128,
            user_sub="sub-owner",
        )

        created = self.portal.create_request(
            title="再試行テスト",
            category_id="question",
            answers={"target_feature": "画面", "question_detail": "同期を再試行"},
            attachment_ids=[upload.attachment.attachment_id],
            user_email="owner@example.com",
            user_name="Owner",
            user_sub="sub-owner",
        )

        self.assertEqual(created["request_id"], "req_101")
        self.assertEqual(len(github.created_issues), 1)
        pending = self.repo.get_request("req_101")
        self.assertTrue(pending.github_body_sync_pending)

        detail = self.portal.get_request_detail("req_101")

        self.assertEqual(detail["request_id"], "req_101")
        self.assertEqual(len(github.created_issues), 1)
        self.assertEqual(github.body_update_attempts, 2)
        self.assertFalse(self.repo.get_request("req_101").github_body_sync_pending)
        self.assertIn("req_101", github.created_issues[0]["body"])
        self.assertIn(upload.attachment.attachment_id, github.created_issues[0]["body"])

    def test_form_validation_rejects_missing_required_or_invalid_option(self) -> None:
        """[UT-03] 必須項目不足・不正選択肢に対するフォームバリデーション.

        対象: PortalService.create_request() / validate_form_answers()
        条件: (1) bugカテゴリで必須項目が未入力 (2) featureカテゴリで未定義のpriority選択肢を指定
        期待値: いずれの場合も ValidationError が送出される
        """
        with self.assertRaises(ValidationError):
            self.portal.create_request(
                title="入力不足テスト",
                category_id="bug",
                answers={"screen": "ログイン画面"},
                attachment_ids=[],
                user_email="tanaka@customer.co.jp",
                user_name="田中",
                user_sub="sub-tanaka",
            )

        with self.assertRaises(ValidationError):
            self.portal.create_request(
                title="不正選択肢テスト",
                category_id="feature",
                answers={
                    "background": "課題",
                    "proposal": "提案",
                    "priority": "存在しない優先度",
                },
                attachment_ids=[],
                user_email="tanaka@customer.co.jp",
                user_name="田中",
                user_sub="sub-tanaka",
            )

    def test_internal_non_portal_issues_are_never_exposed_to_customers(self) -> None:
        """[UT-04] 非公開・社内Issueのホワイトリスト遮断（漏洩防止）.

        対象: WebhookSyncService.handle_event("issues", ...)
        条件: (1) customer-portalなしの社内Issue (2) category:bugのみでcustomer-portalなしのIssue (3) 未追跡Issueのdeletedイベントを受信
        期待値: いずれも破棄され、ユーザー要望一覧が空のままとなる
        """
        res1 = self.webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "issue": {
                    "number": 999,
                    "title": "[社内極秘] RDSマイグレーションと脆弱性対応",
                    "body": "内部インフラ構成メモ...",
                    "state": "open",
                    "labels": [{"name": "internal"}, {"name": "security"}],
                },
            },
        )
        self.assertEqual(res1["action"], "ignored_non_portal_issue")

        res2 = self.webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "issue": {
                    "number": 1000,
                    "title": "開発チーム内部で発見したバグ",
                    "body": "スタックトレース...",
                    "state": "open",
                    "labels": [{"name": "category:bug"}],
                },
            },
        )
        self.assertEqual(res2["action"], "ignored_non_portal_issue")

        res3 = self.webhook.handle_event(
            "issues",
            {
                "action": "deleted",
                "issue": {
                    "number": 1001,
                    "title": "削除済み代理Issue",
                    "state": "closed",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:bug"},
                    ],
                },
            },
        )
        self.assertEqual(res3["action"], "ignored_deleted_untracked_issue")
        self.assertEqual(self.portal.list_requests(), [])

    def test_agency_created_issue_edit_and_unlabel_hiding(self) -> None:
        """[UT-05] GHEC代理起票Issueの取り込み・本文編集同期・ラベル解除時の即時非表示化.

        対象: WebhookSyncService.handle_event("issues", ...) / PortalService.get_request_detail()
        条件: (1) 両ラベル付きIssueをopenedで受信 (2) editedで本文更新 (3) categoryラベル解除 (4) customer-portal解除
        期待値: 本文と添付が置換更新され、必須ラベルのどちらか一方が欠けた時点で即時非表示化される
        """
        ghe_img_1 = "https://github.enterprise.local/user-attachments/assets/old"
        self.github.assets[ghe_img_1] = DownloadedAsset(
            data=b"\x89PNG\r\n\x1a\nold",
            content_type="image/png",
            filename="old.png",
        )
        res = self.webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "issue": {
                    "number": 205,
                    "title": "定例会で受領した権限設定のご質問",
                    "body": f"<!-- internal memo -->\n管理画面でのロール付与手順について回答予定。\n![旧図]({ghe_img_1})",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:question"},
                        {"name": "status:in-review"},
                    ],
                },
            },
        )
        self.assertEqual(res["action"], "imported_agency_issue")
        req_id = res["request_id"]
        self.assertEqual(req_id, "req_205")

        detail = self.portal.get_request_detail(req_id)
        self.assertEqual(detail["status"], "in_review")
        self.assertEqual(detail["status_label"], "検討中")
        self.assertNotIn("internal memo", detail["customer_markdown"])
        self.assertEqual(len(detail["attachments"]), 1)

        # Editing agency issue body replaces markdown & clears removed image attachments
        edit_res = self.webhook.handle_event(
            "issues",
            {
                "action": "edited",
                "issue": {
                    "number": 205,
                    "title": "定例会で受領した権限設定のご質問（修正）",
                    "body": "修正後の説明本文（旧画像は削除済み）。",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:question"},
                    ],
                },
            },
        )
        self.assertEqual(edit_res["action"], "updated_request")
        detail_edited = self.portal.get_request_detail(req_id)
        self.assertIn("修正後の説明本文", detail_edited["customer_markdown"])
        self.assertEqual(detail_edited["attachments"], [])

        # Removing category label hides request immediately (two-label whitelist)
        hide_cat_res = self.webhook.handle_event(
            "issues",
            {
                "action": "unlabeled",
                "issue": {
                    "number": 205,
                    "title": "定例会で受領した権限設定のご質問（修正）",
                    "state": "open",
                    "labels": [{"name": "customer-portal"}],
                },
            },
        )
        self.assertEqual(hide_cat_res["action"], "hidden_request")
        self.assertEqual(self.portal.list_requests(), [])
        with self.assertRaises(NotFoundError):
            self.portal.get_request_detail(req_id)

    @mock.patch(
        "app.services.portal_service.utc_now_iso",
        return_value="2026-12-29T00:00:01Z",
    )
    def test_bidirectional_comments_opt_in_and_private_image_mirroring(self, _mock_now) -> None:
        """[UT-06] 双方向コメント同期・エコー抑止・Opt-in公開・画像置換・削除同期・非表示中取消.

        対象: PortalService.add_customer_comment() / WebhookSyncService.handle_event("issue_comment", ...)
        条件: ユーザーコメント投稿・エコー・社内コメント・/public+画像コメント・画像削除編集・非表示中/public削除・ユーザーコメント削除を順に処理
        期待値: エコー二重登録防止、社内コメント無視、画像置換、非表示中でも削除/取消が反映され再公開時に復活しない
        """
        created = self.portal.create_request(
            title="月次帳票のレイアウト確認",
            category_id="question",
            answers={
                "target_feature": "月次レポート",
                "question_detail": "合計欄の計算式を教えてください",
            },
            attachment_ids=[],
            user_email="user@customer.co.jp",
            user_name="佐藤 花子",
            user_sub="sub-sato",
        )
        req_id = created["request_id"]
        issue_number = self.github.created_issues[0]["number"]

        # 1. Customer posts a comment from Web portal -> synced to GHEC
        cust_cmt = self.portal.add_customer_comment(
            request_id=req_id,
            body="補足です。2026年12月分の帳票で確認しています。",
            attachment_ids=[],
            user_email="user@customer.co.jp",
            user_name="佐藤 花子",
            user_sub="sub-sato",
        )
        self.assertEqual(cust_cmt["comment_id"], "gh_5001")
        echo_body = self.github.created_comments[0]["body"]

        # Webhook echo of customer's own comment must be ignored (no duplicate!)
        echo_res = self.webhook.handle_event(
            "issue_comment",
            {
                "action": "created",
                "issue": {"number": issue_number},
                "comment": {"id": 5001, "body": echo_body},
            },
        )
        self.assertEqual(echo_res["action"], "ignored_portal_echo_comment")

        # 2. Developer posts an INTERNAL comment (without /public) -> strictly ignored!
        internal_res = self.webhook.handle_event(
            "issue_comment",
            {
                "action": "created",
                "issue": {"number": issue_number},
                "comment": {
                    "id": 6001,
                    "body": "@dev-lead `report_service.py` のL142を確認してください（社内メモ）",
                },
            },
        )
        self.assertEqual(internal_res["action"], "ignored_internal_comment")

        # 3. Developer posts a `/public` comment with a private GHEC screenshot URL!
        ghe_img_url = "https://github.enterprise.local/user-attachments/assets/99887766"
        self.github.assets[ghe_img_url] = DownloadedAsset(
            data=b"\x89PNG\r\n\x1a\nfakepngbytes",
            content_type="image/png",
            filename="explanation.png",
        )
        pub_res = self.webhook.handle_event(
            "issue_comment",
            {
                "action": "created",
                "issue": {"number": issue_number},
                "comment": {
                    "id": 6002,
                    "body": f"/public ご質問ありがとうございます。以下の図の通り集計しております。\n![集計図]({ghe_img_url})",
                    "created_at": "2026-12-29T00:00:02Z",
                },
            },
        )
        self.assertEqual(pub_res["action"], "synced_public_comment")
        self.assertEqual(pub_res["comment_id"], "gh_6002")

        detail = self.portal.get_request_detail(req_id)
        self.assertEqual(len(detail["comments"]), 2)
        dev_comment = detail["comments"][1]
        self.assertEqual(dev_comment["author_type"], "developer")
        self.assertNotIn("/public", dev_comment["body"])
        self.assertNotIn(ghe_img_url, dev_comment["body"])
        self.assertIn("https://example-s3.local/get/github-mirror/", dev_comment["body"])
        self.assertEqual(len(dev_comment["attachments"]), 1)

        # 4. Editing public comment to remove image replaces attachments list
        edit_img_res = self.webhook.handle_event(
            "issue_comment",
            {
                "action": "edited",
                "issue": {"number": issue_number},
                "comment": {
                    "id": 6002,
                    "body": "[ユーザー共有] 画像を削除した更新テキストです。",
                },
            },
        )
        self.assertEqual(edit_img_res["action"], "updated_public_comment")
        detail_no_img = self.portal.get_request_detail(req_id)
        self.assertEqual(detail_no_img["comments"][1]["body"], "画像を削除した更新テキストです。")
        self.assertEqual(detail_no_img["comments"][1]["attachments"], [])

        # 5. Hide request, then retract dev comment AND delete customer comment while hidden
        self.webhook.handle_event(
            "issues",
            {
                "action": "unlabeled",
                "issue": {
                    "number": issue_number,
                    "title": "月次帳票のレイアウト確認",
                    "state": "open",
                    "labels": [{"name": "category:question"}],
                },
            },
        )
        retract_res = self.webhook.handle_event(
            "issue_comment",
            {
                "action": "edited",
                "issue": {"number": issue_number},
                "comment": {"id": 6002, "body": "一旦社内確認に戻します"},
            },
        )
        self.assertEqual(retract_res["action"], "retracted_public_comment")

        del_cust_res = self.webhook.handle_event(
            "issue_comment",
            {
                "action": "deleted",
                "issue": {"number": issue_number},
                "comment": {"id": 5001, "body": echo_body},
            },
        )
        self.assertEqual(del_cust_res["action"], "deleted_public_comment")

        # Re-label request -> both deleted/retracted comments must stay gone
        self.webhook.handle_event(
            "issues",
            {
                "action": "labeled",
                "issue": {
                    "number": issue_number,
                    "title": "月次帳票のレイアウト確認",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:question"},
                    ],
                },
            },
        )
        detail_after = self.portal.get_request_detail(req_id)
        self.assertEqual(detail_after["comments"], [])

    def test_category_and_milestone_filtering(self) -> None:
        """[UT-07] マイルストーン同期とカテゴリ・マイルストーン別一覧フィルタ.

        対象: WebhookSyncService.handle_event("issues", ...) / PortalService.list_milestones() / list_requests()
        条件: feature・bugの2件を作成し、feature側へmilestoned Webhookでマイルストーン#12とstatus:plannedを付与
        期待値: マイルストーン一覧に#12が登録され、milestone_id・unassigned・category_idの各絞込で対象要望のみ返る
        """
        r1 = self.portal.create_request(
            title="検索高速化",
            category_id="feature",
            answers={
                "background": "検索に3秒かかる",
                "proposal": "1秒以内にしたい",
                "priority": "高（業務遂行に大きな支障あり）",
            },
            attachment_ids=[],
            user_email="a@customer.co.jp",
            user_name="担当者A",
            user_sub="sub-a",
        )
        r2 = self.portal.create_request(
            title="印刷時の文字切れ",
            category_id="bug",
            answers={
                "screen": "帳票画面",
                "steps": "印刷プレビューを開く",
                "expected_and_actual": "右端が切れる",
                "severity": "中・低（表示崩れや軽微な不具合）",
            },
            attachment_ids=[],
            user_email="b@customer.co.jp",
            user_name="担当者B",
            user_sub="sub-b",
        )

        self.webhook.handle_event(
            "issues",
            {
                "action": "milestoned",
                "issue": {
                    "number": 101,
                    "title": "[機能追加・改善要望] 検索高速化",
                    "body": f"<!-- portal-request-id: {r1['request_id']} -->",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                        {"name": "status:planned"},
                    ],
                    "milestone": {
                        "number": 12,
                        "title": "v1.4.0（2027年2月リリース）",
                        "description": "パフォーマンス改善リリース",
                        "state": "open",
                        "due_on": "2027-02-28T00:00:00Z",
                    },
                },
            },
        )

        milestones = self.portal.list_milestones()
        self.assertEqual(len(milestones), 1)
        self.assertEqual(milestones[0]["milestone_id"], 12)
        self.assertEqual(milestones[0]["due_on"], "2027-02-28")

        by_ms = self.portal.list_requests(milestone_id=12)
        self.assertEqual([x["request_id"] for x in by_ms], [r1["request_id"]])
        self.assertEqual(by_ms[0]["status"], "planned")
        self.assertEqual(by_ms[0]["status_label"], "対応予定")

        unassigned = self.portal.list_requests(unassigned_milestone=True)
        self.assertEqual([x["request_id"] for x in unassigned], [r2["request_id"]])

        by_cat = self.portal.list_requests(category_id="bug")
        self.assertEqual([x["request_id"] for x in by_cat], [r2["request_id"]])

    def test_webhook_hmac_verification_and_cognito_jwt_claim_extraction(self) -> None:
        """[UT-08] Webhook HMAC-SHA256署名検証と認証ユーザー情報抽出.

        対象: verify_github_signature() / extract_user_from_apigw_event()
        条件: 正当/不正なHMAC署名、API Gateway Cognito JWTクレーム、ローカル開発用Bearer dev:<email>ヘッダを検証
        期待値: 正当署名のみ通過・不正署名でSignatureVerificationError、Cognito/開発用ともにemailとnameが抽出される
        """
        secret = "top-secret-webhook-key"
        body = b'{"action":"ping"}'
        valid_sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

        verify_github_signature(body, valid_sig, secret)

        with self.assertRaises(SignatureVerificationError):
            verify_github_signature(body, "sha256=deadbeef", secret)

        user = extract_user_from_apigw_event(
            {
                "requestContext": {
                    "authorizer": {
                        "jwt": {
                            "claims": {
                                "sub": "cognito-uuid-1234",
                                "email": "yamada@customer.co.jp",
                                "name": "山田 次郎",
                            }
                        }
                    }
                }
            }
        )
        self.assertIsNotNone(user)
        assert user is not None
        self.assertEqual(user.email, "yamada@customer.co.jp")
        self.assertEqual(user.name, "山田 次郎")

        dev_user = extract_user_from_apigw_event(
            None,
            allow_local_dev_fallback=True,
            headers={"Authorization": "Bearer dev:suzuki@customer.co.jp"},
        )
        self.assertIsNotNone(dev_user)
        assert dev_user is not None
        self.assertEqual(dev_user.email, "suzuki@customer.co.jp")
        self.assertEqual(dev_user.name, "suzuki")

    def test_directory_category_ordering_and_duplicate_id_validation(self) -> None:
        """[UT-09] 分割カテゴリ設定ディレクトリのorder順ソートと重複ID検証.

        対象: load_portal_config() / _minimal_yaml_load()
        条件: 一時ディレクトリにportal.yaml（引用符内コロン付き）とorder逆順のカテゴリYAML（fields: []）を配置後、重複idのYAMLを追加
        期待値: order昇順(["first", "second"])・空リスト・引用符キーが正しく解釈され、重複id追加時はValueErrorが送出される
        """
        parsed = _minimal_yaml_load(
            'status_label_mapping:\n'
            '  "status:in-review":\n'
            '    id: "in_review"\n'
            '    label: "検討中"\n'
            'fields: []\n'
        )
        self.assertIn("status:in-review", parsed["status_label_mapping"])
        self.assertEqual(parsed["fields"], [])

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            cats_dir = root / "categories"
            cats_dir.mkdir()

            (root / "portal.yaml").write_text(
                'portal_label: "custom-portal"\n'
                "public_comment_prefixes:\n"
                '  - "/pub"\n',
                encoding="utf-8",
            )
            (cats_dir / "a_second.yaml").write_text(
                'id: "second"\n'
                "order: 20\n"
                'name: "Second"\n'
                'github_label: "category:second"\n'
                "fields: []\n",
                encoding="utf-8",
            )
            (cats_dir / "z_first.yaml").write_text(
                'id: "first"\n'
                "order: 10\n"
                'name: "First"\n'
                'github_label: "category:first"\n'
                "fields: []\n",
                encoding="utf-8",
            )

            cfg = load_portal_config(root)
            self.assertEqual(cfg.portal_label, "custom-portal")
            self.assertEqual(cfg.public_comment_prefixes, ["/pub"])
            self.assertEqual([c.id for c in cfg.categories], ["first", "second"])
            self.assertEqual(cfg.categories[0].fields, [])

            (cats_dir / "dup.yaml").write_text(
                'id: "first"\n'
                "order: 30\n"
                'name: "Duplicate"\n'
                'github_label: "category:dup"\n'
                "fields: []\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_portal_config(root)

    def test_origin_verify_header_and_webhook_repository_guard(self) -> None:
        """[UT-10] CloudFrontオリジン検証ヘッダおよびWebhookリポジトリ名一致検証（Fail-closed）.

        対象: verify_origin_header() / WebhookSyncService.handle_event()
        条件: (1) X-Origin-Verify期待値が空・一致・不一致・未指定 (2) repository欠落・他リポジトリ・正規リポジトリのWebhookを受信
        期待値: (1) 空設定は許可、一致のみTrue、未指定・不一致はFalse (2) repository欠落・不一致は無視され正規のみ処理される
        """
        self.assertTrue(verify_origin_header(None, ""))
        self.assertTrue(verify_origin_header("cf-secret-123", "cf-secret-123"))
        self.assertFalse(verify_origin_header(None, "cf-secret-123"))
        self.assertFalse(verify_origin_header("wrong-secret", "cf-secret-123"))

        guarded_webhook = WebhookSyncService(
            portal_config=self.config,
            repository=self.repo,
            github_client=self.github,
            attachment_storage=self.attachments,
            expected_repo_full_name="org/target-repo",
        )
        missing_repo_res = guarded_webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "issue": {
                    "number": 299,
                    "title": "repository欠落Webhook",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                    ],
                },
            },
        )
        self.assertEqual(missing_repo_res["action"], "ignored_mismatched_repository")

        mismatched_res = guarded_webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "repository": {"full_name": "other-org/other-repo"},
                "issue": {
                    "number": 300,
                    "title": "別リポジトリのIssue",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                    ],
                },
            },
        )
        self.assertEqual(mismatched_res["action"], "ignored_mismatched_repository")

        matched_res = guarded_webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "repository": {"full_name": "ORG/TARGET-REPO"},
                "issue": {
                    "number": 301,
                    "title": "正規リポジトリのIssue",
                    "body": "テスト本文",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                    ],
                },
            },
        )
        self.assertEqual(matched_res["action"], "imported_agency_issue")

    def test_attachment_authorization_and_marker_spoofing_and_visibility_race(self) -> None:
        """[UT-11] 添付ID認可・マーカー偽装防止・並行非表示化の保護・信頼ホスト検証.

        対象: PortalService._consume_attachments() / WebhookSyncService._find_tracked_request() / update_request_comment_count() / GitHubAppClient.is_trusted_asset_url()
        条件: (1) 未発行・別ユーザー・再利用attachment_id (2) 既存マーカーをコピーした別Issue番号 (3) コメント処理中の非表示化レース (4) 外部画像ホストURL
        期待値: 不正添付はValidationError、偽装マーカーで元要望は隠れない、非表示化が巻き戻されない、外部ホストはFalse
        """
        # 1. Server-issued attachment authorization (unissued / cross-user / replay)
        with self.assertRaises(ValidationError):
            self.portal.create_request(
                title="未発行添付テスト",
                category_id="question",
                answers={"target_feature": "画面", "question_detail": "詳細"},
                attachment_ids=["forged-id"],
                user_email="a@example.com",
                user_name="A",
                user_sub="sub-a",
            )

        issued = self.portal.create_presigned_upload(
            filename="secret.png",
            content_type="image/png",
            size_bytes=1234,
            user_sub="sub-owner",
        )
        with self.assertRaises(ValidationError):
            self.portal.create_request(
                title="他ユーザー添付流用",
                category_id="question",
                answers={"target_feature": "画面", "question_detail": "詳細"},
                attachment_ids=[issued.attachment.attachment_id],
                user_email="b@example.com",
                user_name="B",
                user_sub="sub-other",
            )

        created = self.portal.create_request(
            title="正規添付",
            category_id="question",
            answers={"target_feature": "画面", "question_detail": "詳細"},
            attachment_ids=[issued.attachment.attachment_id],
            user_email="owner@example.com",
            user_name="Owner",
            user_sub="sub-owner",
        )
        # Replaying consumed attachment_id must fail
        with self.assertRaises(ValidationError):
            self.portal.add_customer_comment(
                request_id=created["request_id"],
                body="再利用",
                attachment_ids=[issued.attachment.attachment_id],
                user_email="owner@example.com",
                user_name="Owner",
                user_sub="sub-owner",
            )

        # 2. Copied portal marker on a different Issue number must NOT hide original request
        spoof_res = self.webhook.handle_event(
            "issues",
            {
                "action": "unlabeled",
                "issue": {
                    "number": 9999,
                    "title": "コピーされた別Issue",
                    "body": f"<!-- portal-request-id: {created['request_id']} -->",
                    "state": "open",
                    "labels": [{"name": "category:question"}],
                },
            },
        )
        self.assertEqual(spoof_res["action"], "ignored_non_portal_issue")
        self.assertTrue(self.repo.get_request(created["request_id"]).is_visible)

        # 3. Field-specific comment_count update must NOT undo concurrent visibility revocation
        orig_create_comment = self.github.create_issue_comment

        def hide_during_comment(*, issue_number: int, body: str):
            res = orig_create_comment(issue_number=issue_number, body=body)
            self.repo.set_request_visibility(created["request_id"], False, "2026-12-29T01:00:00Z")
            return res

        self.github.create_issue_comment = hide_during_comment  # type: ignore[method-assign]
        self.portal.add_customer_comment(
            request_id=created["request_id"],
            body="レーステストコメント",
            attachment_ids=[],
            user_email="owner@example.com",
            user_name="Owner",
            user_sub="sub-owner",
        )
        after_race = self.repo.get_request(created["request_id"])
        self.assertIsNotNone(after_race)
        assert after_race is not None
        self.assertFalse(after_race.is_visible)
        self.assertEqual(after_race.comment_count, 1)

        # 4. GitHub asset download host allowlist
        gh_client = GitHubAppClient(
            api_base_url="https://api.github.com",
            repo_owner="org",
            repo_name="repo",
            static_token="dummy",
        )
        self.assertTrue(gh_client.is_trusted_asset_url("https://github.com/user-attachments/assets/123"))
        self.assertTrue(gh_client.is_trusted_asset_url("https://private-user-images.githubusercontent.com/abc.png"))
        self.assertFalse(gh_client.is_trusted_asset_url("https://evil.example.com/track.png"))
        self.assertFalse(gh_client.is_trusted_asset_url("http://github.com/user-attachments/assets/123"))

        # 5. store_bytes enforces MIME type and max_bytes limits
        with self.assertRaises(ValidationError):
            self.attachments.store_bytes(
                filename="bad.html", content_type="text/html", data=b"<script>alert(1)</script>"
            )
        tiny_storage = InMemoryAttachmentService(max_bytes=4)
        with self.assertRaises(ValidationError):
            tiny_storage.store_bytes(
                filename="big.png", content_type="image/png", data=b"12345"
            )

    def test_milestones_only_exposed_when_linked_to_visible_requests(self) -> None:
        ms_internal = {
            "number": 99,
            "title": "社内リファクタリング",
            "description": "社内専用",
            "state": "open",
            "due_on": "2027-01-31T00:00:00Z",
        }
        ms_12 = {
            "number": 12,
            "title": "v1.4.0",
            "description": "初期リリース",
            "state": "open",
            "due_on": "2027-02-28T00:00:00Z",
        }
        ms_12_edited = {
            "number": 12,
            "title": "v1.4.1（日程変更）",
            "description": "更新後リリース",
            "state": "open",
            "due_on": "2027-03-15T00:00:00Z",
        }
        ms_13 = {
            "number": 13,
            "title": "v1.5.0",
            "description": "次期リリース",
            "state": "open",
            "due_on": "2027-05-31T00:00:00Z",
        }
        ms_14 = {
            "number": 14,
            "title": "v1.6.0",
            "description": "代理起票リリース",
            "state": "open",
            "due_on": "2027-07-31T00:00:00Z",
        }
        ms_15 = {
            "number": 15,
            "title": "v1.7.0（ポータルopened無視）",
            "description": "未保存確認",
            "state": "open",
            "due_on": "2027-08-31T00:00:00Z",
        }

        res_created = self.webhook.handle_event(
            "milestone", {"action": "created", "milestone": ms_internal}
        )
        res_edited = self.webhook.handle_event(
            "milestone", {"action": "edited", "milestone": ms_internal}
        )
        self.assertEqual(res_created["action"], "ignored_unlinked_milestone")
        self.assertEqual(res_edited["action"], "ignored_unlinked_milestone")
        self.assertEqual(self.repo.list_milestones(), [])
        self.assertEqual(self.portal.list_milestones(), [])

        self.repo.save_milestone(
            MilestoneRecord(
                milestone_id=98,
                title="残存社内マイルストーン",
                state="open",
                due_on="2027-01-15",
            )
        )
        self.assertEqual(self.portal.list_milestones(), [])

        r1 = self.portal.create_request(
            title="要望1",
            category_id="feature",
            answers={
                "background": "背景1",
                "proposal": "提案1",
                "priority": "高（業務遂行に大きな支障あり）",
            },
            attachment_ids=[],
            user_email="a@customer.co.jp",
            user_name="担当者A",
            user_sub="sub-a",
        )
        r2 = self.portal.create_request(
            title="要望2",
            category_id="bug",
            answers={
                "screen": "画面2",
                "steps": "手順2",
                "expected_and_actual": "結果2",
                "severity": "中・低（表示崩れや軽微な不具合）",
            },
            attachment_ids=[],
            user_email="b@customer.co.jp",
            user_name="担当者B",
            user_sub="sub-b",
        )
        for issue_num, title in [(101, "要望1"), (102, "要望2")]:
            self.webhook.handle_event(
                "issues",
                {
                    "action": "milestoned",
                    "issue": {
                        "number": issue_num,
                        "title": title,
                        "state": "open",
                        "labels": [
                            {"name": "customer-portal"},
                            {"name": "category:feature" if issue_num == 101 else "category:bug"},
                        ],
                        "milestone": ms_12,
                    },
                },
            )
        self.assertEqual(
            [m["milestone_id"] for m in self.portal.list_milestones()], [12]
        )

        res_ms_edit = self.webhook.handle_event(
            "milestone", {"action": "edited", "milestone": ms_12_edited}
        )
        self.assertEqual(res_ms_edit["action"], "synced_milestone:edited")
        listed = self.portal.list_milestones()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["title"], "v1.4.1（日程変更）")
        self.assertEqual(listed[0]["due_on"], "2027-03-15")
        for rid in (r1["request_id"], r2["request_id"]):
            detail = self.portal.get_request_detail(rid)
            self.assertEqual(detail["milestone_title"], "v1.4.1（日程変更）")
            self.assertEqual(detail["milestone_due_on"], "2027-03-15")

        self.webhook.handle_event(
            "issues",
            {
                "action": "demilestoned",
                "issue": {
                    "number": 101,
                    "title": "要望1",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                    ],
                    "milestone": None,
                },
            },
        )
        self.assertEqual(
            [m["milestone_id"] for m in self.portal.list_milestones()], [12]
        )

        self.webhook.handle_event(
            "issues",
            {
                "action": "milestoned",
                "issue": {
                    "number": 102,
                    "title": "要望2",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:bug"},
                    ],
                    "milestone": ms_13,
                },
            },
        )
        self.assertEqual(
            [m["milestone_id"] for m in self.portal.list_milestones()], [13]
        )
        self.assertNotIn(12, [m.milestone_id for m in self.repo.list_milestones()])

        self.webhook.handle_event(
            "issues",
            {
                "action": "unlabeled",
                "issue": {
                    "number": 102,
                    "title": "要望2",
                    "state": "open",
                    "labels": [{"name": "category:bug"}],
                    "milestone": ms_13,
                },
            },
        )
        self.assertEqual(self.portal.list_milestones(), [])
        self.assertNotIn(13, [m.milestone_id for m in self.repo.list_milestones()])

        self.webhook.handle_event(
            "issues",
            {
                "action": "labeled",
                "issue": {
                    "number": 102,
                    "title": "要望2",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:bug"},
                    ],
                    "milestone": ms_13,
                },
            },
        )
        self.assertEqual(
            [m["milestone_id"] for m in self.portal.list_milestones()], [13]
        )

        self.webhook.handle_event(
            "issues",
            {
                "action": "deleted",
                "issue": {
                    "number": 102,
                    "title": "要望2",
                    "state": "closed",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:bug"},
                    ],
                    "milestone": ms_13,
                },
            },
        )
        self.assertEqual(self.portal.list_milestones(), [])
        self.assertNotIn(13, [m.milestone_id for m in self.repo.list_milestones()])

        res_portal_opened = self.webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "issue": {
                    "number": 199,
                    "title": "ポータル起票直後",
                    "body": "<!-- portal-origin: portal -->\n本文",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                    ],
                    "milestone": ms_15,
                },
            },
        )
        self.assertEqual(res_portal_opened["action"], "ignored_portal_opened_pending")
        self.assertNotIn(
            15, [m.milestone_id for m in self.repo.list_milestones()]
        )

        res_agency = self.webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "issue": {
                    "number": 200,
                    "title": "代理起票要望",
                    "body": "代理起票本文",
                    "state": "open",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:question"},
                    ],
                    "milestone": ms_14,
                },
            },
        )
        self.assertEqual(res_agency["action"], "imported_agency_issue")
        self.assertEqual(
            [m["milestone_id"] for m in self.portal.list_milestones()], [14]
        )

    def test_dynamodb_visible_request_scan_can_be_strongly_consistent(self) -> None:
        class FakeTable:
            scan_kwargs: dict[str, object] | None = None

            def scan(self, **kwargs: object) -> dict[str, object]:
                self.scan_kwargs = kwargs
                return {"Items": []}

        class FakeDdbResource:
            def __init__(self) -> None:
                self.table = FakeTable()

            def Table(self, _name: str) -> FakeTable:
                return self.table

        resource = FakeDdbResource()
        repository = DynamoDBRepository(
            requests_table_name="requests",
            comments_table_name="comments",
            milestones_table_name="milestones",
            dynamodb_resource=resource,
        )

        repository.list_visible_requests(consistent_read=True)

        self.assertEqual(resource.table.scan_kwargs, {"ConsistentRead": True})
    def test_issue_close_reasons_override_active_labels_and_filter(self) -> None:
        """[UT-13] Issueクローズ理由（対応完了/対応見送り）の反映とフィルタリング.

        対象: PortalConfig.resolve_status_from_labels() / WebhookSyncService._handle_issues_event() / PortalService.list_requests()
        条件: 進行中ラベル付きIssueを state_reason=completed / not_planned でクローズ、ラベルのみ status:not-planned でクローズ、再オープンを検証
        期待値: クローズ時は進行中ラベルより完了状態が優先され、active/released/not_planned/closed_all で絞り込める
        """
        r1 = self.portal.create_request(
            title="リリース完了予定の要望",
            category_id="feature",
            answers={
                "background": "背景",
                "proposal": "提案",
                "priority": "中（業務効率化のため改善したい）",
            },
            attachment_ids=[],
            user_email="a@customer.co.jp",
            user_name="A",
            user_sub="sub-a",
        )
        r2 = self.portal.create_request(
            title="見送り予定の要望",
            category_id="feature",
            answers={
                "background": "背景",
                "proposal": "提案",
                "priority": "低（将来的に検討してほしい）",
            },
            attachment_ids=[],
            user_email="b@customer.co.jp",
            user_name="B",
            user_sub="sub-b",
        )
        r3 = self.portal.create_request(
            title="対応中の要望",
            category_id="bug",
            answers={
                "screen": "画面",
                "steps": "手順",
                "expected_and_actual": "結果",
                "severity": "中・低（表示崩れや軽微な不具合）",
            },
            attachment_ids=[],
            user_email="c@customer.co.jp",
            user_name="C",
            user_sub="sub-c",
        )

        # Close r1 as completed while status:in-progress label is still attached
        self.webhook.handle_event(
            "issues",
            {
                "action": "closed",
                "issue": {
                    "number": 101,
                    "title": r1["title"],
                    "state": "closed",
                    "state_reason": "completed",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                        {"name": "status:in-progress"},
                    ],
                },
            },
        )
        # PR 未マージのクローズは「リリースなし」
        d1_nopr = self.portal.get_request_detail(r1["request_id"])
        self.assertEqual(d1_nopr["status"], "not_planned")
        # 紐づく PR がマージされると「リリース済」
        res_pr = self.webhook.handle_event(
            "pull_request",
            {
                "action": "closed",
                "repository": {"default_branch": "main"},
                "pull_request": {
                    "number": 7,
                    "merged": True,
                    "title": "feat",
                    "body": "Closes #101",
                    "base": {"ref": "main"},
                },
            },
        )
        self.assertEqual(res_pr["action"], "pull_request_merged")
        d1 = self.portal.get_request_detail(r1["request_id"])
        self.assertEqual(d1["status"], "released")
        self.assertEqual(d1["status_label"], "完了（リリース済）")
        self.assertTrue(d1["is_closed"])
        self.assertEqual(d1["close_reason"], "completed")

        # Close r2 as not_planned while status:in-review label is still attached
        self.webhook.handle_event(
            "issues",
            {
                "action": "closed",
                "issue": {
                    "number": 102,
                    "title": r2["title"],
                    "state": "closed",
                    "state_reason": "not_planned",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                        {"name": "status:in-review"},
                    ],
                },
            },
        )
        d2 = self.portal.get_request_detail(r2["request_id"])
        self.assertEqual(d2["status"], "not_planned")
        self.assertEqual(d2["status_label"], "完了（リリースなし）")
        self.assertTrue(d2["is_closed"])
        self.assertEqual(d2["close_reason"], "not_planned")

        # Verify filtering
        self.assertEqual(
            [x["request_id"] for x in self.portal.list_requests(status="active")],
            [r3["request_id"]],
        )
        self.assertEqual(
            [x["request_id"] for x in self.portal.list_requests(status="released")],
            [r1["request_id"]],
        )
        self.assertEqual(
            [x["request_id"] for x in self.portal.list_requests(status="not_planned")],
            [r2["request_id"]],
        )
        self.assertEqual(
            {x["request_id"] for x in self.portal.list_requests(status="closed_all")},
            {r1["request_id"], r2["request_id"]},
        )

        # Label-based not-planned when state_reason is omitted
        self.webhook.handle_event(
            "issues",
            {
                "action": "closed",
                "issue": {
                    "number": 103,
                    "title": r3["title"],
                    "state": "closed",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:bug"},
                        {"name": "status:not-planned"},
                    ],
                },
            },
        )
        self.assertEqual(self.portal.get_request_detail(r3["request_id"])["status"], "not_planned")

        # Reopening restores active status from remaining label
        self.webhook.handle_event(
            "issues",
            {
                "action": "reopened",
                "issue": {
                    "number": 101,
                    "title": r1["title"],
                    "state": "open",
                    "state_reason": "reopened",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                        {"name": "status:in-progress"},
                    ],
                },
            },
        )
        d1_reopen = self.portal.get_request_detail(r1["request_id"])
        self.assertEqual(d1_reopen["status"], "in_progress")
        self.assertFalse(d1_reopen["is_closed"])
        self.assertIsNone(d1_reopen["close_reason"])

    def test_explicit_released_status_overrides_not_planned_close_reason(self) -> None:
        request = self.portal.create_request(
            title="リリース状態の明示",
            category_id="feature",
            answers={
                "background": "背景",
                "proposal": "提案",
                "priority": "中（業務効率化のため改善したい）",
            },
            attachment_ids=[],
            user_email="d@customer.co.jp",
            user_name="D",
            user_sub="sub-d",
        )

        self.webhook.handle_event(
            "issues",
            {
                "action": "closed",
                "issue": {
                    "number": 101,
                    "title": request["title"],
                    "state": "closed",
                    "state_reason": "not_planned",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                        {"name": "status:released"},
                    ],
                },
            },
        )

        detail = self.portal.get_request_detail(request["request_id"])
        self.assertEqual(detail["status"], "released")
        self.assertEqual(
            [item["request_id"] for item in self.portal.list_requests(status="released")],
            [request["request_id"]],
        )

    def test_release_requires_merged_pr_and_later_status_wins(self) -> None:
        """[UT-14] リリース済は紐づく PR マージ時のみ・複数 status ラベルは後方定義を優先.

        対象: PortalConfig.resolve_status_from_labels() / WebhookSyncService._handle_pull_request_event()
        条件: PR マージが Issue クローズより先に到着、未マージ PR、ラベル累積
        期待値: マージ済 PR 参照時のみ released、それ以外のクローズは not_planned、ラベルは後方定義が優先
        """
        cfg = self.webhook.config
        base = ["customer-portal", "category:feature"]
        self.assertEqual(
            cfg.resolve_status_from_labels(["status:planned", "status:in-review"], "open"),
            "planned",
        )
        self.assertEqual(
            cfg.resolve_status_from_labels(
                ["status:in-review", "status:in-progress", "status:planned"], "open"
            ),
            "in_progress",
        )
        self.assertEqual(cfg.resolve_status_from_labels(base, "closed", "completed"), "not_planned")
        self.assertEqual(
            cfg.resolve_status_from_labels(base + ["status:released"], "closed", "completed"),
            "released",
        )
        self.assertEqual(
            cfg.resolve_status_from_labels(base + ["status:released"], "open"),
            "released",
        )
        self.assertEqual(
            cfg.resolve_status_from_labels(base, "closed", "completed", True), "released"
        )

        r = self.portal.create_request(
            title="PR先行マージ",
            category_id="feature",
            answers={
                "background": "背景",
                "proposal": "提案",
                "priority": "中（業務効率化のため改善したい）",
            },
            attachment_ids=[],
            user_email="a@customer.co.jp",
            user_name="A",
            user_sub="sub-a",
        )
        num = self.portal.repo.get_request(r["request_id"]).github_issue_number
        # 未マージ PR は無視
        res = self.webhook.handle_event(
            "pull_request",
            {
                "action": "closed",
                "repository": {"default_branch": "main"},
                "pull_request": {
                    "number": 9,
                    "merged": False,
                    "body": f"Fixes #{num}",
                    "base": {"ref": "main"},
                },
            },
        )
        self.assertEqual(res["action"], "ignored_pull_request_not_merged")
        # PR マージ（Issue はまだオープン）→ 後から Issue クローズ
        self.webhook.handle_event(
            "pull_request",
            {
                "action": "closed",
                "repository": {"default_branch": "main"},
                "pull_request": {
                    "number": 9,
                    "merged": True,
                    "body": f"Fixes #{num}",
                    "base": {"ref": "main"},
                },
            },
        )
        self.webhook.handle_event(
            "issues",
            {
                "action": "closed",
                "issue": {
                    "number": num,
                    "title": r["title"],
                    "state": "closed",
                    "state_reason": "completed",
                    "labels": [{"name": n} for n in base + ["status:in-review"]],
                },
            },
        )
        self.assertEqual(self.portal.get_request_detail(r["request_id"])["status"], "released")

        # ラベルのみ released（オープン中）は「クローズ済み」と表示しない
        r2 = self.portal.create_request(
            title="ラベルのみリリース済",
            category_id="feature",
            answers={
                "background": "背景",
                "proposal": "提案",
                "priority": "中（業務効率化のため改善したい）",
            },
            attachment_ids=[],
            user_email="a@customer.co.jp",
            user_name="A",
            user_sub="sub-a",
        )
        n2 = self.portal.repo.get_request(r2["request_id"]).github_issue_number
        self.webhook.handle_event(
            "issues",
            {
                "action": "labeled",
                "issue": {
                    "number": n2,
                    "title": r2["title"],
                    "state": "open",
                    "labels": [{"name": n} for n in base + ["status:released"]],
                },
            },
        )
        d2 = self.portal.get_request_detail(r2["request_id"])
        self.assertEqual(d2["status"], "released")
        self.assertFalse(d2["is_closed"])
        self.assertIsNone(d2["close_reason"])
        self.assertIn(
            r2["request_id"],
            [item["request_id"] for item in self.portal.list_requests(status="active")],
        )
        self.assertNotIn(
            r2["request_id"],
            [item["request_id"] for item in self.portal.list_requests(status="closed_all")],
        )
        self.assertIn(
            r2["request_id"],
            [item["request_id"] for item in self.portal.list_requests(status="released")],
        )

    def test_legacy_closed_requests_without_release_evidence_are_not_planned(self) -> None:
        for request_id, status in (
            ("req_201", "in_review"),
            ("req_202", "closed"),
        ):
            self.repo.save_request(
                CustomerRequestRecord(
                    request_id=request_id,
                    title="Legacy closed request",
                    category_id="feature",
                    status=status,
                    github_issue_number=int(request_id.removeprefix("req_")),
                    github_state="closed",
                    github_state_reason="completed",
                    form_answers={},
                    customer_markdown="",
                    created_by_email="",
                    created_by_name="",
                    source="github",
                )
            )

            detail = self.portal.get_request_detail(request_id)
            self.assertEqual(detail["status"], "not_planned")
            self.assertEqual(detail["status_label"], "完了（リリースなし）")
            self.assertTrue(detail["is_closed"])

        self.assertEqual(
            {item["request_id"] for item in self.portal.list_requests(status="not_planned")},
            {"req_201", "req_202"},
        )
        self.assertEqual(self.portal.list_requests(status="released"), [])

    def test_issue_and_pull_request_webhooks_do_not_overwrite_each_other(self) -> None:
        issue_number = 203
        request_id = f"req_{issue_number}"
        repository = _InterleavingRepository()
        repository.save_request(
            CustomerRequestRecord(
                request_id=request_id,
                title="Concurrent webhook request",
                category_id="feature",
                status="in_progress",
                github_issue_number=issue_number,
                github_state="open",
                form_answers={},
                customer_markdown="",
                created_by_email="",
                created_by_name="",
                source="github",
            )
        )
        webhook = WebhookSyncService(
            portal_config=self.config,
            repository=repository,
            github_client=self.github,
            attachment_storage=self.attachments,
        )

        issue_event = {
            "action": "closed",
            "issue": {
                "number": issue_number,
                "title": "Concurrent webhook request",
                "state": "closed",
                "state_reason": "completed",
                "labels": [
                    {"name": "customer-portal"},
                    {"name": "category:feature"},
                    {"name": "status:in-progress"},
                ],
            },
        }
        pull_request_event = {
            "action": "closed",
            "repository": {"default_branch": "main"},
            "pull_request": {
                "number": 17,
                "merged": True,
                "body": f"Fixes #{issue_number}",
                "base": {"ref": "main"},
            },
        }

        with ThreadPoolExecutor(max_workers=2) as pool:
            issue_result = pool.submit(webhook.handle_event, "issues", issue_event)
            pr_result = pool.submit(
                webhook.handle_event, "pull_request", pull_request_event
            )
            issue_result.result(timeout=10)
            pr_result.result(timeout=10)

        saved = repository.get_request(request_id)
        self.assertIsNotNone(saved)
        self.assertEqual(saved.merged_pr_number, 17)
        self.assertEqual(saved.github_state, "closed")
        self.assertEqual(saved.status, "released")

    def test_merge_webhook_before_agency_issue_import_preserves_release_status(self) -> None:
        issue_number = 206
        pr_result = self.webhook.handle_event(
            "pull_request",
            {
                "action": "closed",
                "repository": {"default_branch": "main"},
                "pull_request": {
                    "number": 21,
                    "merged": True,
                    "body": f"Fixes #{issue_number}",
                    "base": {"ref": "main"},
                },
            },
        )
        self.assertEqual(pr_result["updated"], [])
        self.assertEqual(
            self.repo.get_pending_merged_pr_number(issue_number),
            21,
        )

        issue_result = self.webhook.handle_event(
            "issues",
            {
                "action": "closed",
                "issue": {
                    "number": issue_number,
                    "title": "Merged before first issue webhook",
                    "body": "Agency-created request",
                    "state": "closed",
                    "state_reason": "completed",
                    "labels": [
                        {"name": "customer-portal"},
                        {"name": "category:feature"},
                        {"name": "status:in-progress"},
                    ],
                },
            },
        )

        imported = self.repo.get_request(f"req_{issue_number}")
        self.assertEqual(issue_result["action"], "imported_agency_issue")
        self.assertIsNotNone(imported)
        self.assertEqual(imported.merged_pr_number, 21)
        self.assertEqual(imported.status, "released")
        self.assertIsNone(self.repo.get_pending_merged_pr_number(issue_number))

    def test_in_memory_request_reads_copy_fields_and_revision_under_lock(self) -> None:
        for read_request in (
            lambda repository, issue_number: repository.get_request(
                f"req_{issue_number}"
            ),
            lambda repository, issue_number: repository.get_request_by_issue_number(
                issue_number
            ),
        ):
            issue_number = 207
            repository = InMemoryRepository()
            repository.save_request(
                CustomerRequestRecord(
                    request_id=f"req_{issue_number}",
                    title="Snapshot test",
                    category_id="feature",
                    status="open",
                    github_issue_number=issue_number,
                    github_state="open",
                    form_answers={},
                    customer_markdown="",
                    created_by_email="",
                    created_by_name="",
                    source="github",
                )
            )
            stored = repository._requests[f"req_{issue_number}"]
            original_to_dict = stored.to_dict
            snapshot_started = Event()
            allow_snapshot_to_finish = Event()
            writer_started = Event()
            writer_finished = Event()

            def interleaved_to_dict() -> dict[str, object]:
                original_comment_count = stored.comment_count
                snapshot_started.set()
                if not allow_snapshot_to_finish.wait(timeout=5):
                    raise TimeoutError("snapshot was not released")
                data = original_to_dict()
                data["comment_count"] = original_comment_count
                return data

            with mock.patch.object(stored, "to_dict", side_effect=interleaved_to_dict):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    reader = pool.submit(read_request, repository, issue_number)
                    self.assertTrue(snapshot_started.wait(timeout=5))

                    def update_comment_count() -> None:
                        writer_started.set()
                        repository.update_request_comment_count(
                            f"req_{issue_number}",
                            3,
                            "2026-01-01T00:00:00Z",
                        )
                        writer_finished.set()

                    writer = pool.submit(update_comment_count)
                    self.assertTrue(writer_started.wait(timeout=5))
                    completed_during_snapshot = writer_finished.wait(timeout=1)
                    allow_snapshot_to_finish.set()
                    snapshot = reader.result(timeout=5)
                    writer.result(timeout=5)

            self.assertFalse(completed_during_snapshot)
            self.assertIsNotNone(snapshot)
            self.assertEqual((snapshot.comment_count, snapshot.revision), (0, 0))
            final = repository.get_request(f"req_{issue_number}")
            self.assertEqual((final.comment_count, final.revision), (3, 1))

    def test_pull_request_closing_keywords_are_read_from_body_only(self) -> None:
        request_id = "req_204"
        issue_number = 204
        self.repo.save_request(
            CustomerRequestRecord(
                request_id=request_id,
                title="Title-only closing keyword",
                category_id="feature",
                status="in_progress",
                github_issue_number=issue_number,
                github_state="open",
                form_answers={},
                customer_markdown="",
                created_by_email="",
                created_by_name="",
                source="github",
            )
        )

        self.webhook.handle_event(
            "pull_request",
            {
                "action": "closed",
                "pull_request": {
                    "number": 18,
                    "merged": True,
                    "title": "Fixes #204",
                    "body": "",
                    "base": {"ref": "main"},
                },
                "repository": {"default_branch": "main"},
            },
        )

        saved = self.repo.get_request(request_id)
        self.assertIsNotNone(saved)
        self.assertIsNone(saved.merged_pr_number)
        self.assertEqual(saved.status, "in_progress")

    def test_pull_request_closing_references_require_same_repo_and_default_branch(self) -> None:
        for issue_number in (204, 205):
            self.repo.save_request(
                CustomerRequestRecord(
                    request_id=f"req_{issue_number}",
                    title=f"Request {issue_number}",
                    category_id="feature",
                    status="in_progress",
                    github_issue_number=issue_number,
                    github_state="open",
                    form_answers={},
                    customer_markdown="",
                    created_by_email="",
                    created_by_name="",
                    source="github",
                )
            )
        webhook = WebhookSyncService(
            portal_config=self.config,
            repository=self.repo,
            github_client=self.github,
            attachment_storage=self.attachments,
            expected_repo_full_name="acme/product",
        )

        webhook.handle_event(
            "pull_request",
            {
                "action": "closed",
                "repository": {
                    "full_name": "acme/product",
                    "default_branch": "main",
                },
                "pull_request": {
                    "number": 19,
                    "merged": True,
                    "body": "Fixes acme/product#204 and Fixes other/project#205",
                    "base": {"ref": "main"},
                },
            },
        )
        non_default_branch_result = webhook.handle_event(
            "pull_request",
            {
                "action": "closed",
                "repository": {
                    "full_name": "acme/product",
                    "default_branch": "main",
                },
                "pull_request": {
                    "number": 20,
                    "merged": True,
                    "body": "Fixes #205",
                    "base": {"ref": "feature"},
                },
            },
        )

        same_repo = self.repo.get_request("req_204")
        other_repo = self.repo.get_request("req_205")
        self.assertIsNotNone(same_repo)
        self.assertIsNotNone(other_repo)
        self.assertEqual(same_repo.merged_pr_number, 19)
        self.assertIsNone(other_repo.merged_pr_number)
        self.assertEqual(
            non_default_branch_result["action"],
            "ignored_pull_request_non_default_branch",
        )


if __name__ == "__main__":
    unittest.main()
