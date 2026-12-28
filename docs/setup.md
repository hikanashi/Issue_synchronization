# セットアップ・デプロイ・運用手順書

## 1. GitHub Enterprise Cloud (GHEC) 側の準備

### 1.1 リポジトリ用ラベルの作成
連携対象の開発リポジトリに以下のラベルを作成します（[config/portal.yaml](../config/portal.yaml) および `config/categories/*.yaml` と対応）。

| ラベル名 | 用途 |
| :--- | :--- |
| `customer-portal` | **【必須】顧客公開ホワイトリストラベル**（このラベルが無いIssueは一切顧客へ公開されません） |
| `category:feature` | カテゴリ：機能追加・改善要望 |
| `category:bug` | カテゴリ：不具合・動作報告 |
| `category:question` | カテゴリ：質問・運用相談 |
| `status:in-review` | 進行ステータス：検討中 |
| `status:planned` | 進行ステータス：対応予定 |
| `status:in-progress` | 進行ステータス：開発中 |
| `status:released` | 進行ステータス：リリース済 |

### 1.2 GitHub App の作成とインストール
Organization Settings > Developer settings > **GitHub Apps** > **New GitHub App** から専用のGitHub Appを作成します。

- **Repository permissions**:
  - **Issues**: `Read and write`（要望Issue起票・コメント同期・ラベル参照）
  - **Metadata**: `Read-only`（必須デフォルト）
- **Subscribe to events (Webhook)**:
  - `Issues`
  - `Issue comment`
  - `Milestone`
- **Webhook URL**: Terraformデプロイ後に出力される `github_webhook_url`（`https://<api-id>.execute-api.ap-northeast-1.amazonaws.com/webhooks/github`）を設定
- **Webhook Secret**: ランダムな32バイト以上の文字列を生成して設定（後述のSSM Parameter Storeにも同じ値を登録）
- 作成後、**Private Key (`.pem`)** を発行し、対象リポジトリ1つのみに限定して **Install App** を実行し、`App ID` と `Installation ID` を控えます。

---

## 2. AWSへのデプロイ手順（既存環境非干渉）

### 2.1 Lambdaパッケージのビルド

```bash
./scripts/build_lambda_package.sh
```

`infrastructure/build/lambda.zip` が生成されます。

### 2.2 Terraformの適用

```bash
cd infrastructure
cp terraform.tfvars.example terraform.tfvars
# terraform.tfvars に existing_cognito_user_pool_id, existing_cognito_domain, allowed_cidrs, github_repo_owner, github_repo_name を記入

terraform init
terraform plan
terraform apply
```

> **注意**:
> - 本番運用では `infrastructure/versions.tf` の `backend "s3"` を有効化し、既存システム（ECS/RDS側）の `.tfstate` とは必ず**別キー**でStateを分離してください。
> - `allowed_cidrs` に顧客拠点の許可 IP / CIDR（例: `["203.0.113.10/32"]`）を設定すると、CloudFront Functions が `/*` および `/api/*` に対する許可外 IP のアクセスを `403 Forbidden` でエッジ遮断します（空配列 `[]` の間は一時的に制限無効）。
> - `api_base_url` は CloudFront の同一オリジン URL を返すため、API 直叩きは `X-Origin-Verify` ヘッダ検証で遮断されます。GHEC Webhook 用の `github_webhook_url` のみ API Gateway を直接指し、HMAC-SHA256 署名＋リポジトリ名一致検証で保護されます。
> - ポータル専用 App Client を新規作成する場合、OAuth2 Authorization Code + PKCE 用のコールバックURL（`https://<cloudfront-domain>/auth/callback/`）とログアウトURL（`https://<cloudfront-domain>/`）が自動登録されます。既存 App Client ID を流用する場合（`existing_cognito_client_id` 指定時）は、既存クライアント側の許可コールバックURLへ手動で追加してください。

### 2.3 SSM Parameter Store への認証情報登録

Terraform完了後に出力される `ssm_parameter_names` に対し、実際のシークレット値を暗号化登録します。

```bash
aws ssm put-parameter --name "/issue-sync-portal/prod/github_app_id" \
  --type SecureString --value "<GITHUB_APP_ID>" --overwrite

aws ssm put-parameter --name "/issue-sync-portal/prod/github_installation_id" \
  --type SecureString --value "<INSTALLATION_ID>" --overwrite

aws ssm put-parameter --name "/issue-sync-portal/prod/github_private_key" \
  --type SecureString --value "file://path/to/private-key.pem" --overwrite

aws ssm put-parameter --name "/issue-sync-portal/prod/webhook_secret" \
  --type SecureString --value "<WEBHOOK_SECRET>" --overwrite
```

### 2.4 フロントエンド（Next.js SPA）のビルドとS3配信

Terraform出力の `api_base_url`, `cognito_hosted_ui_domain`, `cognito_client_id`, `frontend_s3_bucket`, `cloudfront_distribution_id` を使用して静的ビルド・配信します。

```bash
cd frontend
export NEXT_PUBLIC_API_BASE_URL="$(terraform -chdir=../infrastructure output -raw api_base_url)"
export NEXT_PUBLIC_COGNITO_DOMAIN="$(terraform -chdir=../infrastructure output -raw cognito_hosted_ui_domain)"
export NEXT_PUBLIC_COGNITO_CLIENT_ID="$(terraform -chdir=../infrastructure output -raw cognito_client_id)"

npm install
npm run build

aws s3 sync out/ "s3://$(terraform -chdir=../infrastructure output -raw frontend_s3_bucket)/" --delete
aws cloudfront create-invalidation \
  --distribution-id "$(terraform -chdir=../infrastructure output -raw cloudfront_distribution_id)" \
  --paths "/*"
```

---

## 3. 日常の開発チーム運用ガイド

1. **社内議論と顧客返信の使い分け（誤公開防止）**
   - 要望Issue上で通常通りコメントした場合は**社内専用メモ**となり、顧客ポータルには一切表示されません。
   - 顧客へ返信したい場合のみ、コメント先頭に `/public` または `[顧客共有]` を付けて投稿してください。
     ```markdown
     /public ご要望ありがとうございます。次期リリース（v1.5.0）での対応を予定しております。
     ```
   - GHEC上で `/public` コメントに画像をドラッグ＆ドロップで貼り付けると、自動的にS3へ複製され顧客画面に表示されます。
   - 万一誤って公開した場合も、GHEC上でコメントを編集して先頭の `/public` を削除（またはコメント自体を削除）すれば、顧客画面から即座に取り消されます。
2. **マイルストーン・進行状況の共有**
   - Issueに **Milestone** を設定すると、顧客ポータルのマイルストーン一覧・要望一覧にリリース予定日付きで反映されます。
   - Issueに `status:in-review`（検討中）、`status:planned`（対応予定）、`status:in-progress`（開発中）、`status:released`（リリース済）ラベルを付与すると、顧客側のステータスバッジが更新されます。
3. **定例会等で受けた要望の代理起票**
   - GHEC上で直接Issueを作成し、`customer-portal` ラベルと該当する `category:*` ラベルの**両方**を付与すると、顧客ポータルの一覧へ自動同期されます。
   - 顧客ポータルから隠したい場合は `customer-portal` ラベルを外すだけで即座に非表示化されます。
