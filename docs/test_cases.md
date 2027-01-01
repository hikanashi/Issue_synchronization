# 単体テストケース仕様書

本ドキュメントは、[backend/tests/test_synchronization.py](../backend/tests/test_synchronization.py) に実装されているバックエンド単体テスト（全12メソッド）について、**テスト対象（何を）・条件（どんな条件で）・期待値（期待結果は何か）**をまとめた仕様書です。

## 実行方法とテスト前提

### 実行コマンド

```bash
python3 -m unittest discover -s backend/tests -v
```

### テストダブル（依存差し替え）

各テストは外部 AWS / GHEC へ接続せず、以下のインメモリ実装と `config/` 配下の実設定ファイルを用いて実行されます。

- リポジトリ: `InMemoryRepository`（DynamoDB の代替）
- GitHub クライアント: `FakeGitHubClient`（Issue / Comment 作成・非公開画像取得の代替）
- 添付ストレージ: `InMemoryAttachmentService`（S3 署名付き URL 発行・バイト保存の代替）
- ポータル URL: `https://portal.example.com`

---

## テストケース一覧（サマリ）

| テストID | テストメソッド名 | テスト対象（何を） | 条件・入力（どんな条件で） | 期待値（期待結果は何か） |
| :--- | :--- | :--- | :--- | :--- |
| **UT-01** | `test_categories_yaml_loaded_with_dynamic_fields` | カテゴリ設定読み込みと動的フォーム項目一覧 API | `config/`（`portal.yaml` + `categories/*.yaml`）を読み込んだ状態で `portal.list_categories()` を呼び出す | `feature`, `bug`, `question` が順で返却され、`feature` の `background`（必須）・`priority`（`select`）・`target_users`（`checkboxes`）が定義どおり取得できること |
| **UT-02** | `test_create_request_converts_form_to_markdown_and_creates_ghe_issue` | 要望新規作成・添付ファイル紐づけ・Markdown 変換・GHEC Issue 起票 | 署名付きアップロード情報を発行した PNG 画像を添付し、`feature` カテゴリの全入力項目を指定して `portal.create_request()` を実行 | ポータル側で `status=open`（`受付済`）・署名付きダウンロード URL 付き添付1件が保存され、GHEC 側に `customer-portal` + `category:feature` ラベル・整形済み Markdown・リクエスト ID マーカー付き Issue が1件作成されること |
| **UT-03** | `test_form_validation_rejects_missing_required_or_invalid_option` | 動的フォーム入力バリデーション | ① `bug` カテゴリで必須項目不足のまま登録<br/>② `feature` カテゴリで `options` に存在しない `priority` 値を指定して登録 | いずれの条件でも `ValidationError` が送出されること |
| **UT-04** | `test_internal_non_portal_issues_are_never_exposed_to_customers` | 非公開・社内 Issue のユーザーポータル漏洩防止 | ① `customer-portal` ラベルなしの社内 Issue（`internal`, `security`）<br/>② `category:bug` のみ（`customer-portal` なし）の Issue の `issues.opened` Webhook を受信 | 双方とも `ignored_non_portal_issue` として破棄され、`portal.list_requests()` が空配列であること |
| **UT-05** | `test_agency_created_issue_and_unlabel_hiding` | GHEC 側での代理起票同期とラベル解除時の即時非表示化 | ① `customer-portal` + `category:question` + `status:in-review` 付き Issue を `issues.opened` で受信（本文に HTML コメントメモあり）<br/>② 同 Issue から `customer-portal` を外した `issues.unlabeled` を受信 | ① `imported_agency_issue` で取り込まれ、`status=in_review`（`検討中`）となり HTML コメントが除去されること<br/>② `hidden_request` となり一覧から消え、詳細取得で `NotFoundError` になること |
| **UT-06** | `test_bidirectional_comments_opt_in_and_private_image_mirroring` | 双方向コメント同期・エコー抑止・Opt-in 公開・非公開画像 S3 複製・取消 | ユーザーコメント投稿、その Webhook エコー、開発者の通常（社内）コメント、`/public` + 非公開 GHEC 画像付きコメント、および `/public` 削除の編集 Webhook を順に処理 | ユーザーコメントの二重登録防止、社内コメント破棄、`/public` 除去＆画像の S3 ミラーリング URL 置換、編集で `/public` 削除時の即時非公開化がすべて期待通りに動作すること |
| **UT-07** | `test_category_and_milestone_filtering` | マイルストーン同期とカテゴリ・マイルストーン別一覧フィルタ | `feature` 要望と `bug` 要望の2件を登録し、前者に Webhook（`issues.milestoned`）でマイルストーン #12・`status:planned` を付与したうえで各フィルタを実行 | マイルストーン一覧に #12（`due_on=2027-02-28`）が登録され、マイルストーン指定・未割当指定・カテゴリ指定で該当要望のみ正しく返却されること |
| **UT-08** | `test_webhook_hmac_verification_and_cognito_jwt_claim_extraction` | Webhook HMAC-SHA256 署名検証およびユーザー認証クレーム抽出 | 正当／不正な `X-Hub-Signature-256` 署名、API Gateway Cognito JWT クレームイベント、ローカル開発用 `Bearer dev:<email>` ヘッダを検証 | 正当署名のみ通過し不正署名で `SignatureVerificationError` を送出すること。Cognito クレームおよび開発用トークンから `email`・`name` が正しく抽出されること |
| **UT-09** | `test_directory_category_ordering_and_duplicate_id_validation` | 分割カテゴリディレクトリの読み込み順制御・重複 ID 検知 | 一時ディレクトリに `portal.yaml` と `a_second.yaml`（`order: 20`）・`z_first.yaml`（`order: 10`）を配置して読み込み後、さらに `id: "first"` が重複する `dup.yaml` を追加して再読み込み | ファイル名順ではなく `order` 昇順で `["first", "second"]` に並ぶこと。重複 `id` 追加時は `ValueError` が送出されること |
| **UT-10** | `test_origin_verify_header_and_webhook_repository_guard` | CloudFront オリジン検証ヘッダおよび Webhook リポジトリ一致検証（Fail-closed） | ① `X-Origin-Verify` の期待値が空・一致・未指定・不一致の各ケース<br/>② `expected_repo_full_name="org/target-repo"` 設定時に `repository` 欠落・他リポジトリ・対象リポジトリの `issues.opened` を受信 | ① 空設定は許可、一致のみ `True`、未指定・不一致は `False`<br/>② `repository` 欠落・他リポジトリは `ignored_mismatched_repository` で破棄され、対象リポジトリのみ処理されること |
| **UT-11** | `test_attachment_authorization_and_marker_spoofing_and_visibility_race` | 添付 ID 認可・偽装マーカー防止・非表示化競合保護・画像ダウンロードホスト制限・サイズ/形式上限 | ① 未発行／他ユーザー／消費済み `attachment_id`<br/>② 既存マーカーをコピーした別 Issue 番号<br/>③ ユーザーコメント投稿中に `unlabeled` 非表示化が発生<br/>④ 外部／HTTP 画像 URL<br/>⑤ 許可外 MIME／上限超過バイトの `store_bytes` | ① `ValidationError` 送出<br/>② 元要望は非表示化されない<br/>③ `is_visible=False` を維持しつつ `comment_count=1` に更新<br/>④ 外部・非 HTTPS は `False`<br/>⑤ `ValidationError` 送出 |
| **UT-12** | `test_milestones_only_exposed_when_linked_to_visible_requests` | 公開中のユーザー要望に紐づくマイルストーンのみの同期・表示・自動除外 | ① 未紐づけ `milestone.created` / `edited` Webhook<br/>② リポジトリ残存の未紐づけマイルストーン<br/>③ 2件の要望へ紐づけ・編集・片側解除・別マイルストーン付け替え<br/>④ 非表示化・再公開・削除<br/>⑤ ポータル起票 `opened` 無視・代理起票 `opened` | 公開中のユーザー要望に1件以上紐づくマイルストーンのみ保存・返却され、紐づきが0件になった時点でキャッシュおよび表示対象から除外されること |

---

## 詳細ケース（サブシナリオ別）

### UT-02: 要望新規作成・Markdown 変換・GHEC Issue 起票

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| 添付ファイル準備 | `filename="screen capture.png"`, `content_type="image/png"`, `size_bytes=204800` で `create_presigned_upload()` | 署名付きアップロード情報と `AttachmentMeta` が生成されること |
| 要望登録（ポータル側） | `category_id="feature"`, テキスト・選択・チェックボックス（2項目）・日付・添付1件を指定して `create_request()` | `category_id == "feature"`, `status == "open"`, `status_label == "受付済"`, 添付1件の `download_url` が `https://example-s3.local/get/` で始まること |
| GHEC Issue 生成 | 上記登録の副作用として `FakeGitHubClient.created_issues` を確認 | Issue 件数が1件、タイトルが `[機能追加・改善要望] CSV一括エクスポート機能の追加`、ラベルが `["customer-portal", "category:feature"]`、本文に `### 背景・現状の課題`・入力本文・`- [x] 一般利用者`・`### 添付ファイル`・`<!-- portal-request-id: <request_id> -->` が含まれること |

### 添付ファイル名の保持（#27）

要望に `画面キャプチャ.png`、コメントに `補足資料-01.pdf` を添付する。
アップロード直後、投稿後、詳細画面の再読み込み後に元の名前が表示され、GHEC 側のリンク名も一致することを確認する。
英数字の `screen-01_v2.png` でも同様に確認する。

### UT-03: 動的フォーム入力バリデーション

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| 必須項目不足 | `category_id="bug"`, `answers={"screen": "ログイン画面"}`（`steps`, `expected_and_actual`, `severity` 未入力） | `ValidationError` が送出されること |
| 不正な選択肢 | `category_id="feature"`, `priority="存在しない優先度"` | `ValidationError` が送出されること |

### UT-04: 非公開・社内 Issue の隔離

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| 社内ラベルのみ | `issues.opened`, labels=`["internal", "security"]` | 戻り値 `action == "ignored_non_portal_issue"`、ユーザー一覧は空 |
| カテゴリラベルのみ | `issues.opened`, labels=`["category:bug"]`（`customer-portal` なし） | 戻り値 `action == "ignored_non_portal_issue"`、ユーザー一覧は空 |

### UT-05: 代理起票同期とラベル解除による非表示化

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| 代理起票取り込み | `issues.opened`, Issue #205, labels=`["customer-portal", "category:question", "status:in-review"]`, 本文に `<!-- internal memo -->` を含む | `action == "imported_agency_issue"`、詳細取得で `status == "in_review"`, `status_label == "検討中"`, `customer_markdown` に `internal memo` が含まれないこと |
| 公開ラベル解除 | `issues.unlabeled`, Issue #205, labels=`["category:question"]`（`customer-portal` を除去） | `action == "hidden_request"`、一覧が空になり詳細取得で `NotFoundError` が送出されること |

### UT-06: 双方向コメント同期・Opt-in 公開・画像 S3 複製・取消

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| ユーザーコメント投稿 | `portal.add_customer_comment()` で本文投稿 | `FakeGitHubClient.created_comments` が1件増えること |
| エコー抑止 | 上記で GHEC へ投稿された本文（マーカー付き）を `issue_comment.created` Webhook として再送 | `action == "ignored_portal_echo_comment"`（二重登録されないこと） |
| 社内コメント非同期 | 先頭プレフィックスなしのコメントを `issue_comment.created` で受信 | `action == "ignored_internal_comment"` |
| `/public` コメント + 非公開画像 | `/public` プレフィックスおよび `FakeGitHubClient.assets` に登録した非公開 GHEC 画像 URL を含むコメントを受信 | `action == "synced_public_comment"`、コメント総数2件、2件目が `author_type == "developer"`、本文から `/public` と元 GHEC URL が消え `https://example-s3.local/get/github-mirror/` に置換され、添付1件が付与されること |
| 編集で `/public` 削除 | 同一 `comment.id` (6002) を `issue_comment.edited` でプレフィックスなし本文に編集 | `action == "retracted_public_comment"`、ユーザー画面のコメント件数が1件へ戻ること |

### UT-07: カテゴリ・マイルストーン別フィルタリング

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| マイルストーン付与 | `r1`（#101）に対し `issues.milestoned`（Milestone #12, `due_on="2027-02-28T00:00:00Z"`, `status:planned`）を受信 | `list_milestones()` が1件（`milestone_id == 12`, `due_on == "2027-02-28"`） |
| マイルストーン絞込 | `list_requests(milestone_id=12)` | `[r1]` のみ返却され、`status == "planned"`, `status_label == "対応予定"` |
| 未割当絞込 | `list_requests(unassigned_milestone=True)` | `[r2]` のみ返却 |
| カテゴリ絞込 | `list_requests(category_id="bug")` | `[r2]` のみ返却 |

### UT-08: Webhook 署名検証・認証ユーザー抽出

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| 正当署名 | Secret `"top-secret-webhook-key"` と本文から算出した HMAC-SHA256 署名 | 例外なく検証通過 |
| 不正署名 | `"sha256=deadbeef"` を渡す | `SignatureVerificationError` 送出 |
| Cognito JWT クレーム | `requestContext.authorizer.jwt.claims` に `sub`, `email`, `name` を持つ API Gateway イベント | `email == "yamada@customer.co.jp"`, `name == "山田 次郎"` |
| 開発用トークン | `allow_local_dev_fallback=True`, `Authorization: Bearer dev:suzuki@customer.co.jp` | `email == "suzuki@customer.co.jp"`, `name == "suzuki"` |

### UT-09: 分割カテゴリディレクトリのソート・重複検知

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| 独自 `portal.yaml` + `order` ソート | `portal_label="custom-portal"`, `public_comment_prefixes=["/pub"]`、`a_second.yaml`（`order: 20`）と `z_first.yaml`（`order: 10`） | 共通設定が反映され、ファイル名順ではなく `["first", "second"]` の順で読み込まれること |
| カテゴリ ID 重複 | 既存と同一の `id: "first"` を持つ `dup.yaml` を追加して `load_portal_config()` | `ValueError` が送出されること |

### UT-10: CloudFront オリジン検証ヘッダ・Webhook リポジトリ一致検証

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| オリジン検証無効（ローカル等） | `verify_origin_header(None, "")` | `True`（スキップして通過） |
| オリジン検証一致 | `verify_origin_header("cf-secret-123", "cf-secret-123")` | `True` |
| オリジン検証未指定／不一致 | `verify_origin_header(None, "cf-secret-123")` および `verify_origin_header("wrong-secret", "cf-secret-123")` | いずれも `False`（API 層で `403` 拒否） |
| 別リポジトリの Webhook | `expected_repo_full_name="org/target-repo"`、`repository.full_name="other-org/other-repo"` | `action == "ignored_mismatched_repository"` |
| 正規リポジトリの Webhook（大文字小文字吸収） | `expected_repo_full_name="org/target-repo"`、`repository.full_name="ORG/TARGET-REPO"` | `action == "imported_agency_issue"` |

### UT-12: 公開中のユーザー要望に紐づくマイルストーンのみの同期・表示・自動除外

| サブケース | 条件・入力 | 期待値 |
| :--- | :--- | :--- |
| 未紐づけマイルストーン受信 | ユーザー要望に未紐づけの #99 に対し `milestone.created` / `milestone.edited` を受信 | いずれも `action == "ignored_unlinked_milestone"`、リポジトリ・API ともに空 |
| 残存キャッシュの除外 | リポジトリへ直接 #98（未紐づけ）を保存して `list_milestones()` を呼び出す | API 層でも除外され空配列が返却されること |
| 2件紐づけと編集同期 | `r1`・`r2` に #12 を紐づけ後、#12 の `milestone.edited` を受信 | `synced_milestone:edited` となり、`list_milestones()` と `r1`・`r2` のタイトル・予定日が更新されること |
| 片側解除 | `r1` を `issues.demilestoned` で解除（`r2` は #12 のまま） | `r2` が残っているため #12 が引き続き表示されること |
| 別マイルストーンへ付け替え | `r2` を #12 から #13 へ変更 | #12 がキャッシュから削除されて非表示となり、#13 のみが表示されること |
| 非表示化・再公開・削除 | `r2` を `unlabeled` → `labeled`（#13 付き）→ `deleted` | 非表示化・削除で #13 がキャッシュから削除され非表示となり、再公開で再び表示されること |
| 新規 `opened` 時の制御 | ポータル起票直後 `opened`（#15 付き）と代理起票 `opened`（#14 付き） | 前者は `ignored_portal_opened_pending` で #15 未保存、後者は `imported_agency_issue` で #14 が表示されること |
