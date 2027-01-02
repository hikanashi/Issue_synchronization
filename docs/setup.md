# セットアップ・デプロイ・運用手順書

本プロジェクトは、ツール導入・AWS SSO ログイン・GitHub App の初回作成/Install・事前チェック・State 用 S3 の初期設定を終えれば、**`terraform apply` 1コマンド**で以下を一括自動実行できるように構成されています。

- **Terraform (`terraform apply`) が一括実行する範囲**:
  1. 事前設定の整合性チェック（Cognito Hosted UI ドメイン有無、既存 App Client の PKCE 適合性、GitHub App 入力漏れ・秘密鍵パス存在確認）
  2. Lambda デプロイパッケージ（ARM64 / Python 3.12）の自動ビルド（[build_lambda_package.sh](../scripts/build_lambda_package.sh)）
  3. AWS サーバーレス基盤構築（CloudFront / S3 / API Gateway HTTP API / Lambda / DynamoDB / Cognito Hosted UI ドメイン自動解決・必要時作成・専用 SPA App Client 追加）
  4. SSM Parameter Store（`SecureString`）への GitHub App 認証情報・Webhook Secret（未指定時は 64 文字ランダム自動生成）の登録・更新
  5. GHEC リポジトリへの必須ラベル同期（[config/](../config/) 定義から自動反映）＆ GitHub App Webhook URL / Secret の自動更新（[configure_github.py](../scripts/configure_github.py)）
  6. Next.js フロントエンドの静的ビルド・S3 同期・CloudFront キャッシュ無効化（[deploy_frontend.sh](../scripts/deploy_frontend.sh)）

- **事前に 1 回だけ必要な外部作業（Terraform だけでは完結しないもの）**:
  1. AWS CLI の SSO ログイン（`aws configure sso` / `aws sso login`）
  2. GitHub App 本体の新規作成と対象リポジトリへの Install（GitHub の仕様上、初回 1 回のみブラウザでの承認クリックが必要）

> **💡 対話型セットアップ（GitHub Copilot / Antigravity Agent Skill）**: チャットで `/setup-environment`（または「開発環境をセットアップして」）と依頼すると、[setup-environment スキル](../.github/skills/setup-environment/SKILL.md) が現在の環境・GitHub App・`terraform.tfvars`・AWS SSO・Cognito の状態を順番に確認しながら、ローカル検証環境（Docker Compose）と AWS/GHEC 環境（Terraform）を対話形式でセットアップします。

---

## 0. 前提コマンドと作業環境の構築

デプロイおよび GHEC 側の初期設定はツールコンテナで実行します。

### 0.1 必要なコマンド・推奨バージョン一覧

ホストには Docker Engine、Docker Compose v2、ブラウザが必要です。Docker デーモンを起動し、現在のユーザーが接続できるようにしてください。

| ツールコンテナ内のコマンド | バージョン | 主な用途 |
| :--- | :--- | :--- |
| `aws` | AWS CLI 2.27.49 | AWS SSO 認証、S3 同期、CloudFront キャッシュ無効化 |
| `terraform` | 1.10.5 | AWS 基盤構築とデプロイの一括自動化（S3 ネイティブロックには 1.10 以上が必要） |
| `python3` / `pip` | Python 3.12.12 | Lambda パッケージ作成、テスト、GitHub App 設定 |
| `node` / `npm` | Node.js 22.24.0 | Next.js の静的ビルドと lint |
| `curl`, `jq`, `openssl`, `gh` | [Dockerfile.tools](../backend/Dockerfile.tools) を参照 | GitHub API 操作など |

> Next.js の lint 設定が使用する3つのプラグインは、ESLint 10 への対応をまだ宣言していません。`frontend/package.json` の `overrides` で ESLint 10 を指定しているため、`npm ci` と `npm ci --strict-peer-deps` は警告なしで成功します。理由と撤去条件は [ADR-0007](./adr/0007-nextjs-16-eslint-10.md) を参照してください。

### 0.2 ツールコンテナの起動

> 既存のローカル State を移行する場合は、構成更新・再ビルド前に旧環境で 2.3 のバックアップを取得してください。

リポジトリのルートで、ホスト側から次を実行します。

```bash
./scripts/install_tools.sh
mkdir -p "$HOME/.aws" "$HOME/.issue-sync-tools"
docker compose -f compose/tools.yaml -f compose/tools-deploy.yaml run --rm \
  --user "$(id -u):$(id -g)" -p 127.0.0.1:8787:8787 tools bash
```

以降のコマンドは、特に断りがなければこのコンテナ内で実行します。`exit` で終了します。ポート指定は 1.2 の GitHub App 作成に必要です。作成しない場合は `-p 127.0.0.1:8787:8787` を省略できます。

AWS CLI のページャーは既定で無効です。使用する場合は、コンテナ内で利用できるコマンドを `AWS_PAGER` に指定してください。

ホストの `~/.aws` はコンテナ内の `/home/issue-sync/.aws` にマウントされます。SSO キャッシュはコンテナ終了後も保持されます。`~/.issue-sync-tools` は `gh` の設定などに使います。いずれにも認証情報が含まれるため、アクセス権を制限してください。

リポジトリは `/workspace` にマウントされます。Terraform state とビルド成果物はホストのリポジトリに残ります。既存の `github_private_key_path` がホストのリポジトリ外を指す場合は、そのファイルを `docker compose run --volume` で読み取り専用マウントし、コンテナ内のパスを指定してください。ホストの絶対パスはコンテナ内ではそのまま使えません。

外部の秘密鍵を使用する場合は、起動コマンドに `-v "$HOME/keys/private.pem:/run/secrets/github-app.pem:ro"` のように追加します。マウント元が存在することを先に確認し、`github_private_key_path` に `/run/secrets/github-app.pem` を設定します。

フロントエンドのデプロイでは、ワークスペース内の `frontend/node_modules` を `npm ci` が再作成します。静的出力は `frontend/out` に生成されます。

### 0.3 AWS CLI の認証設定（`aws configure sso`）

デプロイ先 AWS アカウントへの認証は、AWS IAM Identity Center（SSO）を用いて `aws configure sso` で設定します（長期の静的 IAM アクセスキーは使用しません）。

```bash
# 1. 初回のみ SSO プロファイルを作成
aws configure sso --use-device-code --no-browser
```

対話プロンプトでは以下を入力・選択します。

| 入力項目 | 入力・選択内容の例 |
| :--- | :--- |
| `SSO session name` | 任意の名前（例: `my-org-sso`） |
| `SSO start URL` | 組織の IAM Identity Center ポータル URL（例: `https://<org>.awsapps.com/start`） |
| `SSO region` | IAM Identity Center を有効化しているリージョン（例: `ap-northeast-1`） |
| `SSO registration scopes` | デフォルトのまま Enter（`sso:account:access`） |
| アカウント / ロール | デプロイ対象の AWS アカウントと権限ロールを選択 |
| `CLI default client Region` | `ap-northeast-1`（東京リージョン） |
| `CLI default output format` | `json` |
| `CLI profile name` | 任意のプロファイル名（例: `issue-sync-prod`） |

```bash
# 2. 使用するプロファイルを環境変数に設定（以降の aws CLI / terraform で共通利用）
export AWS_PROFILE="<PROFILE_NAME>"

# 3. 2回目以降・SSO セッション期限切れ時の再ログイン
aws sso login --use-device-code --no-browser --profile "$AWS_PROFILE"

# 4. 認証状態と対象アカウントの確認
aws sts get-caller-identity
```

> 出力された `Account`（AWS アカウント ID）と `Arn` がデプロイ対象環境のものであることを必ず確認してください。本スタックのデプロイには、主に CloudFront / S3 / API Gateway (HTTP API) / Lambda / DynamoDB / SSM Parameter Store / IAM / CloudWatch Logs / Cognito User Pool（参照・App Client 作成、必要時のみ Hosted UI ドメイン作成）の権限が必要です。

### 0.4 導入・バージョンの一括確認（[check_tools.sh](../scripts/check_tools.sh)）

ツールコンテナ内で、コマンドの導入とバージョンを確認できます。

```bash
./scripts/check_tools.sh
./scripts/check_tools.sh --require-gh
```

ホストで同じスクリプトを実行した場合は Docker とデーモン接続を確認します。`./scripts/install_tools.sh --check` でも確認できます。`--with-docker` は従来の呼び出しとの互換用です。Docker は常に必要です。

---

## 1. GitHub App の初回作成・インストール（初回 1 回のみ）

> 必須ラベルと Webhook URL / Secret は後の **`terraform apply` が設定**します。作成時は Webhook を無効にし、初回 apply 後に GitHub App の設定画面で有効化してください。

### 1.1 CLI 環境変数の設定

```bash
ORG="<YOUR_ORG>"
REPO_NAME="<YOUR_REPO>"
REPO="${ORG}/${REPO_NAME}"

# 通常の GHEC (github.com) の場合
GH_WEB_HOST="github.com"
GH_API_BASE="https://api.github.com"

# GHEC Data Residency (<subdomain>.ghe.com) 利用時の場合
# GH_WEB_HOST="<subdomain>.ghe.com"
# GH_API_BASE="https://api.${GH_WEB_HOST}"
```

### 1.2 方法 A（推奨・設定ミス防止）: GitHub App Manifest フローで作成

権限（`Issues: Read and write`、`Pull requests: Read-only`、`Metadata: Read-only`）と Webhook イベント（`issues`, `issue_comment`, `milestone`, `pull_request`）を設定して App を作成します。Webhook は初期状態で無効にし、秘密鍵は `0600` で保存します。

```bash
export PRIVATE_KEY_PATH="$PWD/private-key.pem"
python3 .github/skills/setup-environment/scripts/create_github_app_manifest.py \
  --org "$ORG" \
  --web-host "$GH_WEB_HOST" \
  --api-base "$GH_API_BASE" \
  --bind 0.0.0.0 \
  --output-key "$PRIVATE_KEY_PATH"
```

コンテナ内での待ち受けには `--bind 0.0.0.0` が必要です。同じ Docker ネットワーク上の他のコンテナからも接続できるため、信頼できないコンテナとネットワークを共有しないでください。ホストへの公開は 0.2 のとおり `127.0.0.1` に限定します。

出力された **Install URL** を開き、**対象リポジトリ 1 つのみ**に限定して **Install App** を実行します（`github_installation_id` は次の `preflight_check.sh` が自動検出して表示するため、控え忘れても構いません）。

### 1.3 方法 B: Web UI から手動で作成する場合

Organization Settings > Developer settings > **GitHub Apps** > **New GitHub App** から専用の GitHub App を作成します。

- **Repository permissions**:
  - **Issues**: `Read and write`
  - **Pull requests**: `Read-only`（既存 App は権限を追加後、対象リポジトリへの Installation を更新）
  - **Metadata**: `Read-only`（必須デフォルト）
- **Subscribe to events (Webhook)**:
  - `Issues` / `Issue comment` / `Milestone` / `Pull request`
- **Webhook URL**: 作成時は仮URL（`https://example.com/webhooks/github`）を指定し、Webhook を無効にします。`terraform apply` が実際の API Gateway URL を設定します。
- **Webhook Secret**: 初回 `terraform apply` がランダムな 64 文字のシークレットを SSM と GitHub App に設定します。
- 作成後、**Private Key (`.pem`)** をダウンロードし、対象リポジトリ 1 つのみに限定して **Install App** を実行します。
- `terraform apply` 後に GitHub App の設定画面を開き、実 URL が設定されたことを確認して Webhook を有効にします。

---

## 2. 事前設定チェック → Terraform 一括デプロイ（推奨フロー）

### 2.1 `infrastructure/terraform.tfvars` の作成・編集

[terraform.tfvars.example](../infrastructure/terraform.tfvars.example) をコピーして編集します（全項目に日本語のコメント・確認方法が付いています）。

```bash
python3 .github/skills/setup-environment/scripts/manage_tfvars.py --init
```

`manage_tfvars.py --init` はファイルを `0600` で作成します。秘密値を記入した後も、この権限を維持してください。

主に設定する項目は以下の通りです（`project_name`・`aws_region` はデフォルトのままで問題ありません）。

| 変数名 | 設定内容 |
| :--- | :--- |
| `project_name` | **【原則変更不要】** 新規作成する AWS リソース名の先頭に付ける識別用プレフィックス（デフォルト `"issue-sync-portal"`）。GitHub Projects や既存システムの案件名ではありません。 |
| `aws_region` | **【変更不要】** 東京リージョン `"ap-northeast-1"`。 |
| `existing_cognito_user_pool_id` | 既存の Amazon Cognito User Pool ID（例: `"ap-northeast-1_AbCdEf123"`）。**空文字 `""` にすると、本システム専用の Cognito User Pool と Hosted UI ドメインを Terraform が新規作成します。** |
| `existing_cognito_domain` | **【空欄推奨】** 空文字 `""` にすると、既存 User Pool に設定済みの Cognito Hosted UI ドメインを自動検出（新規作成時は自動生成）します。 |
| `create_cognito_domain_prefix` | 既存 User Pool に Hosted UI ドメインが**未設定**と `preflight_check.sh` で判定された場合、または新規 User Pool のドメイン名を指定したい場合のみ記入します（予約語 `aws`/`amazon`/`cognito` 不可）。 |
| `cognito_allow_self_signup` | 新規 Cognito User Pool 作成時に自己サインアップを許可するか（デフォルト `false` = 管理者作成ユーザーのみログイン可能）。 |
| `allowed_cidrs` | ポータルへアクセスを許可する送信元 IP / CIDR リスト（Terraform の既定値は `[]` で IP 制限は無効です）。 |
| `github_repo_owner` / `github_repo_name` | **【必須】** 連携先 GHEC リポジトリの Organization 名とリポジトリ名。 |
| `github_app_id` / `github_installation_id` / `github_private_key_path` | 指定すると SSM 登録・Webhook URL/Secret 更新・必須ラベル同期まで `terraform apply` が一括自動実行します。 |
| `github_webhook_secret` | **【空欄推奨】** 空文字 `""` にすると 64 文字のランダムシークレットを自動生成します。 |
| `allow_unconfigured_github_parameters` | App 情報を未設定で初回 apply する場合だけ、コマンドラインで明示的に `true` を指定します。 |

#### 既存 Cognito User Pool ID と Hosted UI ドメイン URL の取得方法

1. **AWS CLI + `jq` で取得する（東京リージョン `ap-northeast-1`）**

   ```bash
   AWS_REGION="ap-northeast-1"

   # 1. 既存 Cognito User Pool 一覧から User Pool ID (existing_cognito_user_pool_id) を確認
   aws cognito-idp list-user-pools --region "$AWS_REGION" --max-results 20 \
     --query 'UserPools[].{Name:Name,Id:Id}' --output table

   # 2. 対象 User Pool の Hosted UI ドメイン URL を確認（カスタムドメイン / 標準ドメイン / 未設定を自動判別）
   COGNITO_POOL_ID="<ap-northeast-1_XXXXXXXXX>"
   aws cognito-idp describe-user-pool --region "$AWS_REGION" \
     --user-pool-id "$COGNITO_POOL_ID" --output json \
     | jq -r --arg region "$AWS_REGION" '
       .UserPool
       | if (.CustomDomain // "") != "" then
           if (.CustomDomain | startswith("https://")) then .CustomDomain else "https://" + .CustomDomain end
         elif (.Domain // "") != "" then
           "https://" + .Domain + ".auth." + $region + ".amazoncognito.com"
         else
           "（未設定）"
         end'
   ```

2. **`jq` を使わず AWS CLI 単体で確認する**

   ```bash
   AWS_REGION="ap-northeast-1"
   COGNITO_POOL_ID="<ap-northeast-1_XXXXXXXXX>"
   aws cognito-idp describe-user-pool --region "$AWS_REGION" \
     --user-pool-id "$COGNITO_POOL_ID" \
     --query 'UserPool.{DomainPrefix:Domain,CustomDomain:CustomDomain}' --output table
   ```

   - `DomainPrefix` に値 `<prefix>` が表示された場合: `https://<prefix>.auth.ap-northeast-1.amazoncognito.com`
   - `CustomDomain` に値 `<custom>` が表示された場合: `https://<custom>`
   - 両方 `None` の場合: Hosted UI ドメインは**未設定**です。

3. **AWS マネジメントコンソール（ブラウザ）で確認する**

   - リージョンを **アジアパシフィック（東京 / `ap-northeast-1`）** に切り替えます。
   - **Amazon Cognito > ユーザープール > 対象のユーザープール** を開きます。
   - **「アプリケーションの統合」タブ > 「ドメイン」**（新コンソール UI では左メニュー **「ブランディング」 > 「ドメイン」**）に表示されている `https://...` から始まる URL が Hosted UI ドメイン URL です。

4. **取得結果に応じた `terraform.tfvars` への記入方法**

   - **URL が取得できた場合**: `existing_cognito_domain = "https://..."` にその URL を記入します（空文字 `""` のままでも Terraform が `existing_cognito_user_pool_id` から同じ値を自動取得します）。
   - **未設定（両方 `None`）だった場合**: `existing_cognito_domain = ""` のままにし、`create_cognito_domain_prefix = "<任意の英小文字・数字・ハイフン>"`（例: `"issue-sync-portal-auth-2026"`）を指定すると、`terraform apply` 時に新規追加されます。

### 2.2 事前設定の一括確認（[preflight_check.sh](../scripts/preflight_check.sh)）

`terraform apply` を実行する前に、読み取り専用の事前チェックを実行します。CLI ツール・AWS SSO セッション・`terraform.tfvars` の記入漏れ・既存 Cognito User Pool と Hosted UI ドメインの有無・GitHub App 権限と `github_installation_id` をまとめて確認できます。

```bash
./scripts/preflight_check.sh
```

- 既存 Cognito User Pool に Hosted UI ドメインが未設定の場合は、`create_cognito_domain_prefix` の設定案内が表示されます。
- `github_app_id` と `github_private_key_path` を入力済みで `github_installation_id` が空欄の場合は、**検出された Installation ID が画面に表示されます**ので、そのまま `infrastructure/terraform.tfvars` に転記してください。
- App 情報を設定せず AWS 基盤だけ初回作成する場合は、`./scripts/preflight_check.sh --allow-unconfigured-github-parameters` を使い、`terraform plan` と `terraform apply` の両方に `-var='allow_unconfigured_github_parameters=true'` を同じ初回だけ指定します。旧環境の SSM 値が存在しないことを確認してください。

### 2.3 Terraform State の S3 保存と一括デプロイ

> **ローカル State から移行する場合は、構成の更新・ツールイメージの再ビルドより先に**、下記「既存のローカル State を移行する場合」のバックアップを旧構成で取得してください。

#### 保存先の準備

DynamoDB の GSI には `key_schema` を使用します。GSI 削除処理の修正を含む AWS Provider 6.37.0 以上が必要です。古いバージョンがロックされている場合は、State の移行とは別に、バックエンドの初期化済み環境でリポジトリ直下から次のコマンドを実行し、既存テーブルと GSI に変更がないことを確認してください。

```bash
terraform -chdir=infrastructure init -upgrade
terraform -chdir=infrastructure plan
```

古いツールイメージは再ビルドしてください。State 用バケットは `terraform init` より先に AWS CLI で用意します。Terraform 管理外のため、作成に State は不要で、`terraform destroy` でも削除されません。AWS SSO ログイン後、対象の `AWS_PROFILE` を指定したシェルでリポジトリ直下から実行します。

```bash
BUCKET='実際のバケット名に置き換える'
./scripts/setup_state_bucket.sh "$BUCKET"
```

[スクリプト](../scripts/setup_state_bucket.sh) は現在のアカウントが所有する東京リージョンのバケットについて、公開ブロック・バージョニング・暗号化を読み取り専用で確認します。アカウント・バケット名・環境を確認し、以下のうち該当するコマンドだけを実行します。

```bash
# [未作成]（終了コード 2）でバケットと backend.hcl を両方作成する場合
./scripts/setup_state_bucket.sh "$BUCKET" --key "issue-synchronization/prod/terraform.tfstate" --create

# [OK] で既存バケットを使い、backend.hcl だけ作成する場合
./scripts/setup_state_bucket.sh "$BUCKET" --key "issue-synchronization/prod/terraform.tfstate"
```

`--key` には環境に合わせたキーを指定します。バケットの検証に成功すると [設定例](../infrastructure/backend.hcl.example) と同じ形式で `infrastructure/backend.hcl` を生成します。既存ファイルは上書きしません。ファイルがある場合は `--key` を省略し、バケットも既存なら最初の確認だけで完了です。既存環境でバケットが見つからない場合は、新規作成せず指定先を再確認してください。

新規作成時はパブリックアクセスブロック全項目、SSE-S3、バージョニングを有効化し、再確認します。[バージョニングの反映](https://docs.aws.amazon.com/AmazonS3/latest/userguide/manage-versioning-examples.html) のため、初回の `init`・移行前に 15 分待ちます。既存バケットは `--create` でも変更しません。エラー時は作業を止め、権限や設定を管理者と確認してください。部分的に作成された場合も削除せず、不足設定を修正して再確認します。

確認には `s3:ListBucket`、`s3:GetBucketLocation`、`s3:GetBucketPublicAccessBlock`、`s3:GetBucketVersioning`、`s3:GetEncryptionConfiguration` が必要です。新規作成時のみ `s3:CreateBucket`、`s3:PutBucketPublicAccessBlock`、`s3:PutEncryptionConfiguration`、`s3:PutBucketVersioning` も必要です。通信は TLS に限定してください。過去のバージョンにも機密情報が含まれ、保存・リクエスト料金がかかるため、復元に必要な保持期間を決めてください。

実行ロールにはバケットの `s3:ListBucket`、対象の State とその末尾に `.tflock` を付けたキーの `s3:GetObject` / `s3:PutObject`、ロックのみ `s3:DeleteObject` を許可します。SSE-KMS を使う場合は下記の設定ファイルに `kms_key_id`（キー ARN）も明示し、実行ロールに `kms:Encrypt`、`kms:Decrypt`、`kms:GenerateDataKey` を許可します。

`backend.hcl` の `bucket`、`key`、`region` を確認します。バックエンドでは Terraform 変数を参照できません。`terraform.tfvars` の環境と照合し、既存システム・他環境とは必ず別キー、同じ環境の担当者間では同じキーを指定します。認証には AWS SSO を使い、認証情報は記入しません。

#### 新規環境、または移行済み環境を別の端末から利用する場合

```bash
terraform -chdir=infrastructure init -backend-config=backend.hcl
```

既存環境では `terraform -chdir=infrastructure state list` が失敗、空または想定外なら、保存先を確認するまで `plan`・`apply` を実行しないでください。

#### 既存のローカル State を移行する場合（環境ごとに一度だけ）

全員の更新と CI を停止し、最新の State を持つ端末で実施します。移行先に既存 State がある場合は上書きせず、どちらが正本か確認してください。旧構成のまま、更新前に以下を実行します。

```bash
umask 077
backup_dir=$(mktemp -d "$HOME/state-backup.XXXXXXXX")
printf 'バックアップ先: %s\n' "$backup_dir"
cp infrastructure/terraform.tfstate "$backup_dir/before.tfstate"
terraform -chdir=infrastructure state list > "$backup_dir/before.list"
```

両ファイルの作成に成功したことを確認し、表示されたパスを記録します。0.2 のデプロイ用コンテナでは `$HOME` がホストの `~/.issue-sync-tools` に永続化されます。構成更新・再ビルド後、同じマウントで起動し、「保存先の準備」を実施します。次の例のパスを記録した値に置き換えて変数を再設定し、両ファイルが空でないことを確認します。失敗した場合は中断します。

```bash
backup_dir="$HOME/state-backup.XXXXXXXX"
test -s "$backup_dir/before.tfstate" && test -s "$backup_dir/before.list"
```

新規用の `init` の代わりに次を実行し、コピー先を確認して移行を承認します。

```bash
terraform -chdir=infrastructure init -backend-config=backend.hcl -migrate-state
terraform -chdir=infrastructure state list > "$backup_dir/after.list"
diff -u "$backup_dir/before.list" "$backup_dir/after.list"
```

差分があれば適用せず調査します。移行後は S3 が正本です。ローカルの `terraform.tfstate` とバックアップは Git 管理外のままにし、他の端末から再移行しないでください。

#### ロック競合と復元

[S3 バックエンド](../infrastructure/versions.tf) は `use_lockfile = true` で同時更新を防ぎます。競合時は `.tflock` を削除したりロックを無効化したりせず、先行処理の終了後に再実行してください。

破損・誤削除時は全員の更新と CI を停止し、実行中の処理やロックがないことを確認します。復元担当者は S3 コンソールの「バージョンの表示」で対象キーの現行バージョン ID を記録し、正常な旧版の ID を特定します。`backend.hcl` と照合して以下の値を置き換え、[AWS の復元手順](https://docs.aws.amazon.com/AmazonS3/latest/userguide/RestoringPreviousVersions.html) に従い旧版を同じキーにコピーします。

```bash
BUCKET='対象バケット名'
KEY='issue-synchronization/prod/terraform.tfstate'
VERSION_ID='復元する旧版のバージョン ID'
aws s3api copy-object --region ap-northeast-1 --bucket "$BUCKET" --key "$KEY" \
  --copy-source "$BUCKET/$KEY?versionId=$VERSION_ID" --query VersionId --output text
```

新しい現行版の ID を確認します。過去の版やロックファイルは削除しません。`state list` が想定どおりであることを確認し、`plan` で実環境との整合性を確認してから更新を再開します。

#### デプロイ

自動ビルド・配信が有効な場合、`backend/Dockerfile.tools` の更新によるハッシュ変更で `terraform_data.lambda_build`・`terraform_data.frontend_deploy` の置き換えと Lambda コード更新が計画されることがあります。これは State 移行による AWS 実リソースの再作成とは異なります。`plan` で実リソースの削除・再作成や説明できない差分があれば、`apply` せず原因を確認してください。

```bash
terraform -chdir=infrastructure plan
terraform -chdir=infrastructure apply
```

> **注意**:
> - `api_base_url` は CloudFront の同一オリジン URL を返すため、API 直叩きは `X-Origin-Verify` ヘッダ検証で遮断されます。GHEC Webhook 用の `github_webhook_url` のみ API Gateway を直接指し、HMAC-SHA256 署名＋リポジトリ名一致検証で保護されます。
> - `existing_cognito_client_id = ""` の場合、既存 User Pool には触れず、OAuth2 Authorization Code + PKCE 用の専用 SPA App Client（Secret なし）を 1 つ追加してコールバックURL（`https://<cloudfront-domain>/auth/callback/`）とログアウトURL（`https://<cloudfront-domain>/`）を自動登録します。
> - 後から `backend/app/`, `config/`, `frontend/src/` を変更した場合も、`terraform -chdir=infrastructure apply` を再実行するだけで変更を自動検知して Lambda 再ビルド・ラベル同期・フロントエンド再配信が行われます。
> - GitHub App を作成する前に AWS 基盤だけ先に立ち上げる場合は、事前チェックと初回 apply の両方で `allow_unconfigured_github_parameters` を明示的に許可します。既存の SSM 認証情報を `CHANGE_ME` で上書きしないための確認です。

---

## 3. 個別ステップを手動実行する場合（CI 分割・トラブルシュート用）

通常はセクション 2 の `terraform apply` だけで完結します。CI パイプラインでジョブを分割したい場合（`auto_build_lambda = false` / `auto_configure_github = false` / `auto_deploy_frontend = false`）や、個別調査・再実行を行う場合のみ以下を使用してください。

### 3.1 Lambda パッケージの手動ビルド

```bash
./scripts/build_lambda_package.sh
# infrastructure/build/lambda.zip が生成されます
```

### 3.2 GHEC ラベル同期 & Webhook 更新の手動実行

- **同梱スクリプト（`gh` 不要・追加パッケージ不要）**:
  ```bash
  export GITHUB_API_BASE_URL="$GH_API_BASE"
  export GITHUB_REPO_OWNER="$ORG"
  export GITHUB_REPO_NAME="$REPO_NAME"
  export GITHUB_APP_ID="<GITHUB_APP_ID>"
  export GITHUB_INSTALLATION_ID="<INSTALLATION_ID>"
  export GITHUB_PRIVATE_KEY_PATH="path/to/private-key.pem"
  export WEBHOOK_URL="$(terraform -chdir=infrastructure output -raw github_webhook_url)"
  export WEBHOOK_SECRET="$(aws ssm get-parameter --with-decryption --name "$(terraform -chdir=infrastructure output -json ssm_parameter_names | jq -r '.webhook_secret')" --query 'Parameter.Value' --output text)"

  python3 scripts/configure_github.py
  ```
- **ラベルのみ `gh` CLI で一括作成する場合**:
  ```bash
  gh label create "customer-portal" --repo "$REPO" --color 0969DA --description "【必須】ユーザー公開ホワイトリスト" --force
  gh label create "category:feature" --repo "$REPO" --color 1F883D --description "カテゴリ：機能追加・改善要望" --force
  gh label create "category:bug" --repo "$REPO" --color CF222E --description "カテゴリ：不具合・動作報告" --force
  gh label create "category:question" --repo "$REPO" --color 8250DF --description "カテゴリ：質問・運用相談" --force
  gh label create "status:in-review" --repo "$REPO" --color BF8700 --description "進行ステータス：検討中" --force
  gh label create "status:planned" --repo "$REPO" --color 0550AE --description "進行ステータス：対応予定" --force
  gh label create "status:in-progress" --repo "$REPO" --color BC4C00 --description "進行ステータス：開発中" --force
  gh label create "status:released" --repo "$REPO" --color 116329 --description "進行ステータス：リリース済" --force
  gh label list --repo "$REPO"
  ```
- **直近の Webhook 配信ログ確認（`python3` + `openssl` + `curl`）**:
  ```bash
  APP_JWT="$(python3 - <<'PY'
  import base64, json, os, subprocess, time
  b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")
  now = int(time.time())
  header = b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
  payload = b64(json.dumps({"iat": now - 60, "exp": now + 300, "iss": os.environ["GITHUB_APP_ID"]}, separators=(",", ":")).encode())
  sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", os.environ["GITHUB_PRIVATE_KEY_PATH"]], input=f"{header}.{payload}".encode(), capture_output=True, check=True).stdout
  print(f"{header}.{payload}.{b64(sig)}")
  PY
  )"

  curl -fsSL \
    -H "Authorization: Bearer ${APP_JWT}" \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    "${GH_API_BASE}/app/hook/deliveries?per_page=5" \
    | jq '.[] | {id, event, action, status_code, delivered_at}'
  ```

### 3.3 既存 Cognito App Client を流用する場合のコールバック URL 追記

`existing_cognito_client_id` を指定して既存クライアントを流用する場合のみ、既存設定を消さないようコールバック URL / ログアウト URL を追記します。

```bash
AWS_REGION="ap-northeast-1"
COGNITO_POOL_ID="<ap-northeast-1_XXXXXXXXX>"
CLIENT_ID="<EXISTING_CLIENT_ID>"
PORTAL_URL="$(terraform -chdir=infrastructure output -raw portal_url)"
CALLBACK_URL="$(terraform -chdir=infrastructure output -raw cognito_callback_url)"

aws cognito-idp describe-user-pool-client --region "$AWS_REGION" \
  --user-pool-id "$COGNITO_POOL_ID" --client-id "$CLIENT_ID" \
  --query 'UserPoolClient' \
  | jq --arg cb "$CALLBACK_URL" --arg lo "${PORTAL_URL}/" \
    'del(.ClientSecret, .LastModifiedDate, .CreationDate)
     | .CallbackURLs = ((.CallbackURLs // []) + [$cb] | unique)
     | .LogoutURLs = ((.LogoutURLs // []) + [$lo] | unique)' \
  > /tmp/cognito_client_update.json

aws cognito-idp update-user-pool-client --region "$AWS_REGION" \
  --cli-input-json file:///tmp/cognito_client_update.json
rm -f /tmp/cognito_client_update.json
```

### 3.4 SSM Parameter Store の認証情報

GitHub App の値は `terraform.tfvars` で管理し、Terraform が SSM Parameter Store へ登録します。`aws ssm put-parameter` で手動更新すると Terraform state と値がずれるため、この手順では登録しないでください。

旧手順で SSM に値を登録した環境は、次の apply 前に App ID、Installation ID、秘密鍵、Webhook Secret を `terraform.tfvars` に設定してください。値を移行できない場合は apply を止め、既存値を確認してから明示的に移行してください。

### 3.5 フロントエンドの手動ビルド・S3 配信・キャッシュ無効化

```bash
NEXT_PUBLIC_API_BASE_URL="$(terraform -chdir=infrastructure output -raw api_base_url)" \
NEXT_PUBLIC_COGNITO_DOMAIN="$(terraform -chdir=infrastructure output -raw cognito_hosted_ui_domain)" \
NEXT_PUBLIC_COGNITO_CLIENT_ID="$(terraform -chdir=infrastructure output -raw cognito_client_id)" \
FRONTEND_S3_BUCKET="$(terraform -chdir=infrastructure output -raw frontend_s3_bucket)" \
CLOUDFRONT_DISTRIBUTION_ID="$(terraform -chdir=infrastructure output -raw cloudfront_distribution_id)" \
AWS_REGION="ap-northeast-1" \
./scripts/deploy_frontend.sh
```

このスクリプトは新しい `_next/static` アセットを先に配信し、古いハッシュ付きアセットを 30 日間保持してから削除します。古い HTML を開いたままの利用者も、保持期間中は必要なチャンクを取得できます。

---

## 4. 日常の開発チーム運用ガイド

各操作は Web UI のほか、`gh` CLI または `curl`（GHEC REST API）から実行できます。

1. **社内議論とユーザー返信の使い分け（誤公開防止）**
   - 要望Issue上で通常通りコメントした場合は**社内専用メモ**となり、ユーザーポータルには一切表示されません。
   - ユーザーへ返信したい場合のみ、コメント先頭に `/public` または `[ユーザー共有]` を付けて投稿してください。
     ```markdown
     /public ご要望ありがとうございます。次期リリース（v1.5.0）での対応を予定しております。
     ```
   - GHEC上で `/public` コメントに画像をドラッグ＆ドロップで貼り付けると、自動的にS3へ複製されユーザー画面に表示されます。
   - 万一誤って公開した場合も、GHEC上でコメントを編集して先頭の `/public` を削除（またはコメント自体を削除）すれば、ユーザー画面から即座に取り消されます。
   - **`gh` CLI 例**:
     ```bash
     # 社内専用メモ（ユーザーには非公開）
     gh issue comment <ISSUE_NUMBER> --repo "$REPO" --body "社内確認メモです。"

     # ユーザー公開コメント（/public プレフィックス付き）
     gh issue comment <ISSUE_NUMBER> --repo "$REPO" \
       --body "/public ご要望ありがとうございます。次期リリース（v1.5.0）での対応を予定しております。"

     # 誤公開コメントの編集取消（先頭の /public を外す）
     gh api -X PATCH "repos/${REPO}/issues/comments/<COMMENT_ID>" \
       -f body="社内確認中のため公開を取り下げました。"

     # コメント自体を削除して取り消す場合
     gh api -X DELETE "repos/${REPO}/issues/comments/<COMMENT_ID>"
     ```
   - **`curl`（`gh` 不要）例**:
     ```bash
     # ユーザー公開コメント投稿
     curl -fsSL -X POST \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues/<ISSUE_NUMBER>/comments" \
       -d '{"body": "/public ご要望ありがとうございます。次期リリース（v1.5.0）での対応を予定しております。"}'

     # 誤公開コメントの編集取消
     curl -fsSL -X PATCH \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues/comments/<COMMENT_ID>" \
       -d '{"body": "社内確認中のため公開を取り下げました。"}'
     ```

2. **マイルストーン・進行状況の共有**
   - Issueに **Milestone** を設定すると、ユーザーポータルのマイルストーン一覧・要望一覧にリリース予定日付きで反映されます（公開中のユーザー要望に1件以上紐づいているマイルストーンのみ表示されます）。
   - Issueに `status:in-review`（検討中）、`status:planned`（対応予定）、`status:in-progress`（開発中）、`status:released`（完了（リリース済））、`status:not-planned`（完了（リリースなし））ラベルを付与すると、ユーザー側のステータスバッジが更新されます。
   - **Issue をクローズすると進行中ラベルが付いたままでもポータル上は「完了」として表示されます**：
     - **既定は `完了（リリースなし）`**（PR なしのクローズ、Close as not planned も同様）。
     - **`完了（リリース済）` になるのは、Issue に紐づく PR（本文に `Closes #<番号>` / `Fixes #<番号>` / `Resolves #<番号>`）がマージされた時、または `status:released` ラベルが付与された時のみ**です（`pull_request` Webhook を利用）。
     - 複数の `status:*` ラベルが付いている場合は `config/portal.yaml` の後方に定義したものが優先されます。
   - **`gh` CLI 例**:
     ```bash
     # リリースマイルストーン作成
     gh api -X POST "repos/${REPO}/milestones" \
       -f title="v1.5.0（2027年4月リリース）" \
       -f due_on="2027-04-30T00:00:00Z" \
       -f description="春季定期機能アップデート"

     # マイルストーン割当とステータスラベル付与
     gh issue edit <ISSUE_NUMBER> --repo "$REPO" \
       --milestone "v1.5.0（2027年4月リリース）" \
       --add-label "status:planned"
     ```
     > **注意**: 古い `gh` CLI（v2.55 未満）で `gh issue edit` 実行時に Classic Projects 廃止に伴う GraphQL エラー（`repository.pullRequest.projectCards` / `projectCards`）が出る場合は、REST API を直接利用してください。
   - **`curl`（`gh` 不要）例**:
     ```bash
     # リリースマイルストーン作成
     curl -fsSL -X POST \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/milestones" \
       -d '{"title": "v1.5.0（2027年4月リリース）", "due_on": "2027-04-30T00:00:00Z", "description": "春季定期機能アップデート"}'

     # マイルストーン割当とステータスラベル付与（解除時は milestone: null）
     curl -fsSL -X PATCH \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues/<ISSUE_NUMBER>" \
       -d '{"milestone": <MILESTONE_NUMBER>}'

     curl -fsSL -X POST \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues/<ISSUE_NUMBER>/labels" \
       -d '{"labels": ["status:planned"]}'
     ```

3. **定例会等で受けた要望の代理起票**
   - GHEC上で直接Issueを作成し、`customer-portal` ラベルと該当する `category:*` ラベルの**両方**を付与すると、ユーザーポータルの一覧へ自動同期されます。
   - ユーザーポータルから隠したい場合は `customer-portal` ラベルを外すだけで即座に非表示化されます。
   - **`gh` CLI 例**:
     ```bash
     # ユーザーポータルへ代理起票
     gh issue create --repo "$REPO" \
       --title "月次帳票の出力項目追加" \
       --label "customer-portal,category:feature" \
       --body "定例会で受領したご要望です。"

     # ユーザーポータルから非表示化
     gh api -X DELETE "repos/${REPO}/issues/<ISSUE_NUMBER>/labels/customer-portal"
     ```
   - **`curl`（`gh` 不要）例**:
     ```bash
     # ユーザーポータルへ代理起票
     curl -fsSL -X POST \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues" \
       -d '{"title": "月次帳票の出力項目追加", "body": "定例会で受領したご要望です。", "labels": ["customer-portal", "category:feature"]}'

     # ユーザーポータルから非表示化
     curl -fsSL -X DELETE \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues/<ISSUE_NUMBER>/labels/customer-portal"
     ```
