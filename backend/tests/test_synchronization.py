"""Comprehensive test suite for Customer Request Portal & GitHub Issue Synchronization."""

from __future__ import annotations

import hashlib
import hmac
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth import extract_user_from_apigw_event, verify_origin_header
from app.config import load_portal_config
from app.domain import NotFoundError, SignatureVerificationError, ValidationError
from app.repositories.store import InMemoryRepository
from app.services.github_client import DownloadedAsset, FakeGitHubClient
from app.services.portal_service import PortalService
from app.services.s3_attachments import InMemoryAttachmentService
from app.services.webhook_sync import WebhookSyncService, verify_github_signature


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
        期待値: feature, bug, question の3カテゴリが順序通り取得でき、必須属性・型定義が一致する
        """
        cats = self.portal.list_categories()
        self.assertEqual([c["id"] for c in cats], ["feature", "bug", "question"])
        feature_fields = {f["id"]: f for f in cats[0]["fields"]}
        self.assertIn("background", feature_fields)
        self.assertTrue(feature_fields["background"]["required"])
        self.assertEqual(feature_fields["priority"]["type"], "select")
        self.assertEqual(feature_fields["target_users"]["type"], "checkboxes")

    def test_create_request_converts_form_to_markdown_and_creates_ghe_issue(self) -> None:
        """[UT-02] 要望登録時の添付紐づけ・Markdown変換・GHEC Issue自動起票.

        対象: PortalService.create_presigned_upload() / create_request() / markdown_converter
        条件: PNG画像の署名付きアップロード情報を添付し、featureカテゴリの全項目を入力して登録
        期待値: status=open(受付済)・署名付きGET URL付きで保存され、GHECにラベル・整形済みMarkdown・IDマーカー付きIssueが1件作成される
        """
        upload = self.portal.create_presigned_upload(
            filename="screen capture.png",
            content_type="image/png",
            size_bytes=204800,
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
            attachments=[upload.attachment],
            user_email="tanaka@customer.co.jp",
            user_name="田中 太郎",
        )

        self.assertEqual(created["category_id"], "feature")
        self.assertEqual(created["status"], "open")
        self.assertEqual(created["status_label"], "受付済")
        self.assertEqual(len(created["attachments"]), 1)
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
        self.assertIn(f"<!-- portal-request-id: {created['request_id']} -->", gh_issue["body"])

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
                answers={"screen": "ログイン画面"},  # missing steps, expected_and_actual, severity
                attachments=[],
                user_email="tanaka@customer.co.jp",
                user_name="田中",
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
                attachments=[],
                user_email="tanaka@customer.co.jp",
                user_name="田中",
            )

    def test_internal_non_portal_issues_are_never_exposed_to_customers(self) -> None:
        """[UT-04] 非公開・社内Issueのホワイトリスト遮断（漏洩防止）.

        対象: WebhookSyncService.handle_event("issues", ...)
        条件: (1) customer-portalなしの社内Issue (2) category:bugのみでcustomer-portalなしのIssueを受信
        期待値: どちらも ignored_non_portal_issue として破棄され、顧客要望一覧が空のままとなる
        """
        # 1. Internal dev task without customer-portal label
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

        # 2. Issue with category:bug label ONLY (missing customer-portal opt-in label)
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
        self.assertEqual(self.portal.list_requests(), [])

    def test_agency_created_issue_and_unlabel_hiding(self) -> None:
        """[UT-05] GHEC代理起票Issueの取り込みとラベル解除時の即時非表示化.

        対象: WebhookSyncService.handle_event("issues", ...) / PortalService.get_request_detail()
        条件: (1) customer-portal + category:question + status:in-review付きIssueをopenedで受信 (2) customer-portal解除をunlabeledで受信
        期待値: (1) imported_agency_issueで取り込まれHTMLコメントが除去される (2) hidden_requestとなり一覧から消え詳細取得でNotFoundError
        """
        # Developer creates an issue on GHEC with both customer-portal + category:question
        res = self.webhook.handle_event(
            "issues",
            {
                "action": "opened",
                "issue": {
                    "number": 205,
                    "title": "定例会で受領した権限設定のご質問",
                    "body": "<!-- internal memo -->\n管理画面でのロール付与手順について回答予定。",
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

        detail = self.portal.get_request_detail(req_id)
        self.assertEqual(detail["status"], "in_review")
        self.assertEqual(detail["status_label"], "検討中")
        self.assertNotIn("internal memo", detail["customer_markdown"])

        # If developer removes customer-portal label, request immediately disappears from portal
        hide_res = self.webhook.handle_event(
            "issues",
            {
                "action": "unlabeled",
                "issue": {
                    "number": 205,
                    "title": "定例会で受領した権限設定のご質問",
                    "state": "open",
                    "labels": [{"name": "category:question"}],
                },
            },
        )
        self.assertEqual(hide_res["action"], "hidden_request")
        self.assertEqual(self.portal.list_requests(), [])
        with self.assertRaises(NotFoundError):
            self.portal.get_request_detail(req_id)

    def test_bidirectional_comments_opt_in_and_private_image_mirroring(self) -> None:
        """[UT-06] 双方向コメント同期・エコー抑止・Opt-in公開・非公開画像S3複製・取消.

        対象: PortalService.add_customer_comment() / WebhookSyncService.handle_event("issue_comment", ...)
        条件: 顧客コメント投稿・そのWebhookエコー・社内コメント・/public+非公開GHEC画像コメント・編集で/public削除を順に処理
        期待値: エコー二重登録防止、社内コメント無視、/public除去とS3複製URL置換、編集削除時の即時非公開化が行われる
        """
        created = self.portal.create_request(
            title="月次帳票のレイアウト確認",
            category_id="question",
            answers={
                "target_feature": "月次レポート",
                "question_detail": "合計欄の計算式を教えてください",
            },
            attachments=[],
            user_email="user@customer.co.jp",
            user_name="佐藤 花子",
        )
        req_id = created["request_id"]
        issue_number = self.github.created_issues[0]["number"]

        # 1. Customer posts a comment from Web portal -> synced to GHEC
        self.portal.add_customer_comment(
            request_id=req_id,
            body="補足です。2026年12月分の帳票で確認しています。",
            attachments=[],
            user_email="user@customer.co.jp",
            user_name="佐藤 花子",
        )
        self.assertEqual(len(self.github.created_comments), 1)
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
                },
            },
        )
        self.assertEqual(pub_res["action"], "synced_public_comment")

        detail = self.portal.get_request_detail(req_id)
        self.assertEqual(len(detail["comments"]), 2)
        dev_comment = detail["comments"][1]
        self.assertEqual(dev_comment["author_type"], "developer")
        self.assertNotIn("/public", dev_comment["body"])
        self.assertNotIn(ghe_img_url, dev_comment["body"])
        self.assertIn("https://example-s3.local/get/github-mirror/", dev_comment["body"])
        self.assertEqual(len(dev_comment["attachments"]), 1)

        # 4. If developer edits comment and removes `/public`, comment is retracted immediately
        retract_res = self.webhook.handle_event(
            "issue_comment",
            {
                "action": "edited",
                "issue": {"number": issue_number},
                "comment": {
                    "id": 6002,
                    "body": "一旦社内確認に戻します",
                },
            },
        )
        self.assertEqual(retract_res["action"], "retracted_public_comment")
        detail_after = self.portal.get_request_detail(req_id)
        self.assertEqual(len(detail_after["comments"]), 1)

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
            attachments=[],
            user_email="a@customer.co.jp",
            user_name="担当者A",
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
            attachments=[],
            user_email="b@customer.co.jp",
            user_name="担当者B",
        )

        # Assign milestone v1.4.0 to issue #101 (r1) via webhook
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

        # Docker Compose local dev auth token extraction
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

        対象: load_portal_config()
        条件: 一時ディレクトリにportal.yamlとorder逆順のカテゴリYAMLを配置後、重複idのYAMLを追加して再読み込み
        期待値: order昇順(["first", "second"])で読み込まれ、重複id追加時はValueErrorが送出される
        """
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
            # Deliberately name file "a_second.yaml" with higher order than "z_first.yaml"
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

            # Duplicate id across files must raise ValueError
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
        """[UT-10] CloudFrontオリジン検証ヘッダおよびWebhookリポジトリ名一致検証.

        対象: verify_origin_header() / WebhookSyncService.handle_event()
        条件: (1) X-Origin-Verify期待値が空・一致・不一致・未指定 (2) expected_repo_full_name指定時に他リポジトリ/対象リポジトリのWebhookを受信
        期待値: (1) 空設定は許可、一致のみTrue、未指定・不一致はFalse (2) 他リポジトリはignored_mismatched_repositoryで無視、対象リポジトリは処理される
        """
        # 1. X-Origin-Verify header validation
        self.assertTrue(verify_origin_header(None, ""))
        self.assertTrue(verify_origin_header("cf-secret-123", "cf-secret-123"))
        self.assertFalse(verify_origin_header(None, "cf-secret-123"))
        self.assertFalse(verify_origin_header("wrong-secret", "cf-secret-123"))

        # 2. Webhook repository.full_name validation
        guarded_webhook = WebhookSyncService(
            portal_config=self.config,
            repository=self.repo,
            github_client=self.github,
            attachment_storage=self.attachments,
            expected_repo_full_name="org/target-repo",
        )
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


if __name__ == "__main__":
    unittest.main()
