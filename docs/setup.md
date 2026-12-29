# セットアップ・デプロイ・運用手順書

本プロジェクトは、事前準備（ツール導入・AWS SSO ログイン・GitHub App の初回作成/Install）を終えれば、**`./scripts/preflight_check.sh` での事前設定チェック → `terraform apply` 1コマンド**で以下を一括自動実行できるように構成されています。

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

デプロイおよび GHEC 側の初期設定をコマンドで実行するために必要なツールと環境構築手順です。

### 0.1 必要なコマンド・推奨バージョン一覧

| コマンド | 推奨バージョン | 必須/任意 | 主な用途 |
| :--- | :--- | :--- | :--- |
| `aws` | AWS CLI v2 | 必須 | AWS SSO 認証、事前確認、S3 同期、CloudFront キャッシュ無効化 |
| `terraform` | `>= 1.6.0` | 必須 | AWS 基盤構築＋ビルド・GHEC設定・フロントエンド配信の一括自動化（[versions.tf](../infrastructure/versions.tf) 準拠） |
| `python3` / `pip` | `>= 3.12`（`python3 -m pip`） | 必須 | Lambda パッケージ作成、事前チェック、GitHub App Manifest / JWT 生成、ラベル自動同期 |
| `node` / `npm` | `>= 20 LTS`（推奨 `22 LTS`） | 必須 | Next.js フロントエンドの静的ビルド（[frontend/Dockerfile](../frontend/Dockerfile) 準拠） |
| `curl`, `jq`, `openssl` | 最新安定版 | 必須 | GHEC REST API 呼び出し、JSON 加工・抽出、RS256 JWT 署名 |
| `gh` | `>= 2.55` | 任意 | GitHub CLI での日常運用（`curl` を使う場合は不要） |
| `docker` / `docker compose` | Compose v2 | 任意 | ローカル検証環境の起動（[README.md](../README.md) 参照） |

### 0.2 前提ツールのインストール（[install_tools.sh](../scripts/install_tools.sh)）

OS ごとのツール導入・バージョン確認は同梱のシェルスクリプト（Linux: Ubuntu / Debian / WSL2 / Amazon Linux 2023 / RHEL / Fedora、macOS: Homebrew 対応）で一括実行できます。実行開始時および各ツール単位で導入有無・推奨バージョンを自動チェックし、すべて揃っていれば `sudo` を呼ばずに即座にスキップします（未導入・旧版のみインストールされます）。

```bash
# 必須ツール一式＋ gh CLI を一括インストールし、最後にバージョン一覧を確認
./scripts/install_tools.sh

# gh CLI を入れずに curl 運用のみにする場合
./scripts/install_tools.sh --without-gh

# ローカル検証用の Docker / Docker Compose v2 も一緒に導入する場合
./scripts/install_tools.sh --with-docker

# インストールを行わず、現在の導入状況・バージョンのみチェックする場合（内部で check_tools.sh を実行）
./scripts/install_tools.sh --check
```

> 導入済みツールを強制的に再インストール・更新したい場合は `--force` オプションを付けて実行してください。macOS で `node@22` を導入した場合に表示される `PATH` 追加案内は `~/.zshrc` 等へ反映してください。

### 0.3 AWS CLI の認証設定（`aws configure sso`）

デプロイ先 AWS アカウントへの認証は、AWS IAM Identity Center（SSO）を用いて `aws configure sso` で設定します（長期の静的 IAM アクセスキーは使用しません）。

```bash
# 1. 初回のみ SSO プロファイルを作成
aws configure sso
# ※ ブラウザを自動で開けない SSH / ヘッドレス環境の場合は --no-browser を付与:
#    aws configure sso --no-browser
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
aws sso login --profile "$AWS_PROFILE"
# （ヘッドレス環境の場合: aws sso login --no-browser --profile "$AWS_PROFILE"）

# 4. 認証状態と対象アカウントの確認
aws sts get-caller-identity
```

> 出力された `Account`（AWS アカウント ID）と `Arn` がデプロイ対象環境のものであることを必ず確認してください。本スタックのデプロイには、主に CloudFront / S3 / API Gateway (HTTP API) / Lambda / DynamoDB / SSM Parameter Store / IAM / CloudWatch Logs / Cognito User Pool（参照・App Client 作成、必要時のみ Hosted UI ドメイン作成）の権限が必要です。

### 0.4 導入・バージョンの一括確認（[check_tools.sh](../scripts/check_tools.sh)）

必要なコマンドの導入有無と推奨バージョン充足状況だけを単独で確認する場合は、同梱のスクリプトを実行します（必須ツールが不足・旧版の場合は終了コード `1` を返します）。

```bash
./scripts/check_tools.sh                # 基本チェック（gh・docker compose は任意扱い）
./scripts/check_tools.sh --require-gh   # gh CLI も必須条件として確認する場合
./scripts/check_tools.sh --without-gh   # gh CLI のチェック表示を省略する場合
./scripts/check_tools.sh --with-docker  # Docker / Docker Compose v2 も必須条件として確認する場合
./scripts/check_tools.sh --quiet        # 出力を抑え、終了コードのみ判定する場合
```

---

## 1. GitHub App の初回作成・インストール（初回 1 回のみ）

> 必須ラベルの作成と Webhook URL / Secret の設定は後の **`terraform apply` が自動で実行**します。ここでは GitHub App の作成と対象リポジトリへの Install のみ行います（作成時の Webhook URL は仮 URL のままで問題ありません）。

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

権限（`Issues: Read and write`、`Metadata: Read-only`）と Webhook イベント（`issues`, `issue_comment`, `milestone`）を間違いなく設定した状態で App を作成し、秘密鍵 `private-key.pem` を自動保存します。

```bash
export APP_NAME="issue-sync-portal-app"
export PRIVATE_KEY_PATH="$PWD/private-key.pem"

python3 - <<'PY'
import html, json, os, secrets, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

org = os.environ["ORG"]
web_host = os.environ["GH_WEB_HOST"]
api_base = os.environ["GH_API_BASE"].rstrip("/")
app_name = os.environ["APP_NAME"]
key_path = Path(os.environ["PRIVATE_KEY_PATH"])

manifest = {
    "name": app_name,
    "url": "https://example.com",
    "hook_attributes": {"url": "https://example.com/webhooks/github", "active": True},
    "redirect_url": "http://127.0.0.1:8787/callback",
    "public": False,
    "default_permissions": {"issues": "write", "metadata": "read"},
    "default_events": ["issues", "issue_comment", "milestone"],
}
action_url = f"https://{web_host}/organizations/{org}/settings/apps/new"
state = secrets.token_hex(16)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            body = (
                f'<!doctype html><meta charset="utf-8"><form method="post" action="{html.escape(action_url, quote=True)}">'
                f'<input type="hidden" name="manifest" value="{html.escape(json.dumps(manifest), quote=True)}"/>'
                f'<input type="hidden" name="state" value="{state}"/>'
                f'<button type="submit">GitHub App「{html.escape(app_name)}」を自動作成する</button></form>'
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/callback":
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("state", [""])[0] != state:
                self.send_error(400, "Invalid state")
                return
            code = qs["code"][0]
            req = urllib.request.Request(
                f"{api_base}/app-manifests/{code}/conversions",
                method="POST",
                headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
            )
            with urllib.request.urlopen(req) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            key_path.write_text(data["pem"], encoding="utf-8")
            os.chmod(key_path, 0o600)
            print("=== GitHub App 作成完了 ===")
            print(f'github_app_id           = "{data["id"]}"')
            print(f'github_private_key_path = "{key_path}"')
            print(f"Install URL: {data['html_url']}/installations/new")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("作成完了しました。ターミナルに表示された Install URL を開き、対象リポジトリ1つへインストールしてください。".encode("utf-8"))
            raise SystemExit(0)

        self.send_error(404)

print("ブラウザで http://127.0.0.1:8787 を開き、ボタンを押してください...")
try:
    HTTPServer(("127.0.0.1", 8787), Handler).serve_forever()
except SystemExit:
    pass
PY
```

出力された **Install URL** を開き、**対象リポジトリ 1 つのみ**に限定して **Install App** を実行します（`github_installation_id` は次の `preflight_check.sh` が自動検出して表示するため、控え忘れても構いません）。

### 1.3 方法 B: Web UI から手動で作成する場合

Organization Settings > Developer settings > **GitHub Apps** > **New GitHub App** から専用の GitHub App を作成します。

- **Repository permissions**:
  - **Issues**: `Read and write`
  - **Metadata**: `Read-only`（必須デフォルト）
- **Subscribe to events (Webhook)**:
  - `Issues` / `Issue comment` / `Milestone`
- **Webhook URL**: 作成時は仮URL（`https://example.com/webhooks/github`）で構いません。`terraform apply` 時に実際の API Gateway Webhook URL へ自動更新されます。
- **Webhook Secret**: 作成時は仮値または空で構いません。`terraform apply` 時にランダムな 64 文字のシークレットが自動生成され、SSM と GitHub App の双方へ自動反映されます。
- 作成後、**Private Key (`.pem`)** をダウンロードし、対象リポジトリ 1 つのみに限定して **Install App** を実行します。

---

## 2. 事前設定チェック → Terraform 一括デプロイ（推奨フロー）

### 2.1 `infrastructure/terraform.tfvars` の作成・編集

[terraform.tfvars.example](../infrastructure/terraform.tfvars.example) をコピーして編集します（全項目に日本語のコメント・確認方法が付いています）。

```bash
cp infrastructure/terraform.tfvars.example infrastructure/terraform.tfvars
```

主に設定する項目は以下の通りです（`project_name`・`aws_region` はデフォルトのままで問題ありません）。

| 変数名 | 設定内容 |
| :--- | :--- |
| `project_name` | **【原則変更不要】** 新規作成する AWS リソース名の先頭に付ける識別用プレフィックス（デフォルト `"issue-sync-portal"`）。GitHub Projects や既存システムの案件名ではありません。 |
| `aws_region` | **【変更不要】** 東京リージョン `"ap-northeast-1"`。 |
| `existing_cognito_user_pool_id` | 既存の Amazon Cognito User Pool ID（例: `"ap-northeast-1_AbCdEf123"`）。**空文字 `""` にすると、本システム専用の Cognito User Pool と Hosted UI ドメインを Terraform が新規作成します。** |
| `existing_cognito_domain` | **【空欄推奨】** 空文字 `""` にすると、既存 User Pool に設定済みの Cognito Hosted UI ドメインを自動検出（新規作成時は自動生成）します。 |
| `create_cognito_domain_prefix` | 既存 User Pool に Hosted UI ドメインが**未設定**と `preflight_check.sh` で判定された場合、または新規 User Pool のドメイン名を指定したい場合のみ記入します（予約語 `aws`/`amazon`/`cognito` 不可）。 |
| `cognito_allow_self_signup` | 新規 Cognito User Pool 作成時に自己サインアップを許可するか（デフォルト `false` = 管理者作成ユーザーのみログイン可能）。 |
| `allowed_cidrs` | ポータルへアクセスを許可する送信元 IP / CIDR リスト（例: `["203.0.113.10/32"]`）。 |
| `github_repo_owner` / `github_repo_name` | **【必須】** 連携先 GHEC リポジトリの Organization 名とリポジトリ名。 |
| `github_app_id` / `github_installation_id` / `github_private_key_path` | 指定すると SSM 登録・Webhook URL/Secret 更新・必須ラベル同期まで `terraform apply` が一括自動実行します。 |
| `github_webhook_secret` | **【空欄推奨】** 空文字 `""` にすると 64 文字のランダムシークレットを自動生成します。 |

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

### 2.3 `terraform apply` で一括デプロイ

```bash
terraform -chdir=infrastructure init
terraform -chdir=infrastructure plan
terraform -chdir=infrastructure apply
```

> **注意**:
> - 本番運用では [versions.tf](../infrastructure/versions.tf) の `backend "s3"` を有効化し、既存システム（ECS/RDS側）の `.tfstate` とは必ず**別キー**で State を分離してください。
> - `api_base_url` は CloudFront の同一オリジン URL を返すため、API 直叩きは `X-Origin-Verify` ヘッダ検証で遮断されます。GHEC Webhook 用の `github_webhook_url` のみ API Gateway を直接指し、HMAC-SHA256 署名＋リポジトリ名一致検証で保護されます。
> - `existing_cognito_client_id = ""` の場合、既存 User Pool には触れず、OAuth2 Authorization Code + PKCE 用の専用 SPA App Client（Secret なし）を 1 つ追加してコールバックURL（`https://<cloudfront-domain>/auth/callback/`）とログアウトURL（`https://<cloudfront-domain>/`）を自動登録します。
> - 後から `backend/app/`, `config/`, `frontend/src/` を変更した場合も、`terraform -chdir=infrastructure apply` を再実行するだけで変更を自動検知して Lambda 再ビルド・ラベル同期・フロントエンド再配信が行われます。
> - GitHub App を作成する前に AWS 基盤だけ先に立ち上げたい場合は、`github_app_id` / `github_installation_id` / `github_private_key_path` を空欄のまま `terraform apply` できます（GHEC 設定は自動スキップされ、後から記入して再 `apply` すれば反映されます）。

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
  gh label create "customer-portal" --repo "$REPO" --color 0969DA --description "【必須】顧客公開ホワイトリスト" --force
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

### 3.4 SSM Parameter Store への手動登録

```bash
AWS_REGION="ap-northeast-1"
SSM_JSON="$(terraform -chdir=infrastructure output -json ssm_parameter_names)"

aws ssm put-parameter --region "$AWS_REGION" \
  --name "$(echo "$SSM_JSON" | jq -r '.github_app_id')" \
  --type SecureString --value "$GITHUB_APP_ID" --overwrite

aws ssm put-parameter --region "$AWS_REGION" \
  --name "$(echo "$SSM_JSON" | jq -r '.github_installation_id')" \
  --type SecureString --value "$INSTALLATION_ID" --overwrite

aws ssm put-parameter --region "$AWS_REGION" \
  --name "$(echo "$SSM_JSON" | jq -r '.github_private_key')" \
  --type SecureString --value "file://${PRIVATE_KEY_PATH}" --overwrite

aws ssm put-parameter --region "$AWS_REGION" \
  --name "$(echo "$SSM_JSON" | jq -r '.webhook_secret')" \
  --type SecureString --value "$WEBHOOK_SECRET" --overwrite
```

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

---

## 4. 日常の開発チーム運用ガイド

各操作は Web UI のほか、`gh` CLI または `curl`（GHEC REST API）から実行できます。

1. **社内議論と顧客返信の使い分け（誤公開防止）**
   - 要望Issue上で通常通りコメントした場合は**社内専用メモ**となり、顧客ポータルには一切表示されません。
   - 顧客へ返信したい場合のみ、コメント先頭に `/public` または `[顧客共有]` を付けて投稿してください。
     ```markdown
     /public ご要望ありがとうございます。次期リリース（v1.5.0）での対応を予定しております。
     ```
   - GHEC上で `/public` コメントに画像をドラッグ＆ドロップで貼り付けると、自動的にS3へ複製され顧客画面に表示されます。
   - 万一誤って公開した場合も、GHEC上でコメントを編集して先頭の `/public` を削除（またはコメント自体を削除）すれば、顧客画面から即座に取り消されます。
   - **`gh` CLI 例**:
     ```bash
     # 社内専用メモ（顧客には非公開）
     gh issue comment <ISSUE_NUMBER> --repo "$REPO" --body "社内確認メモです。"

     # 顧客公開コメント（/public プレフィックス付き）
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
     # 顧客公開コメント投稿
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
   - Issueに **Milestone** を設定すると、顧客ポータルのマイルストーン一覧・要望一覧にリリース予定日付きで反映されます（公開中の顧客要望に1件以上紐づいているマイルストーンのみ表示されます）。
   - Issueに `status:in-review`（検討中）、`status:planned`（対応予定）、`status:in-progress`（開発中）、`status:released`（リリース済）ラベルを付与すると、顧客側のステータスバッジが更新されます。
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
   - GHEC上で直接Issueを作成し、`customer-portal` ラベルと該当する `category:*` ラベルの**両方**を付与すると、顧客ポータルの一覧へ自動同期されます。
   - 顧客ポータルから隠したい場合は `customer-portal` ラベルを外すだけで即座に非表示化されます。
   - **`gh` CLI 例**:
     ```bash
     # 顧客ポータルへ代理起票
     gh issue create --repo "$REPO" \
       --title "月次帳票の出力項目追加" \
       --label "customer-portal,category:feature" \
       --body "定例会で受領したご要望です。"

     # 顧客ポータルから非表示化
     gh api -X DELETE "repos/${REPO}/issues/<ISSUE_NUMBER>/labels/customer-portal"
     ```
   - **`curl`（`gh` 不要）例**:
     ```bash
     # 顧客ポータルへ代理起票
     curl -fsSL -X POST \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues" \
       -d '{"title": "月次帳票の出力項目追加", "body": "定例会で受領したご要望です。", "labels": ["customer-portal", "category:feature"]}'

     # 顧客ポータルから非表示化
     curl -fsSL -X DELETE \
       -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" \
       -H "Content-Type: application/json" \
       "${GH_API_BASE}/repos/${REPO}/issues/<ISSUE_NUMBER>/labels/customer-portal"
     ```
