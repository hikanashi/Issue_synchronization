---
name: setup-environment
description: >-
  ユーザーに各ステップで現状と設定内容を確認しながら、ローカル開発・検証環境（Docker Compose）または
  AWS 東京リージョン（ap-northeast-1）+ GitHub Enterprise Cloud（GHEC）の Terraform デプロイ環境を
  対話形式でセットアップ・事前確認するためのスキル。infrastructure/terraform.tfvars の内容確認・診断・対話設定、
  terraform apply 前の GitHub App 作成・Install・検証・ラベル同期にも対応する。開発環境のセットアップ・
  環境構築・初期設定・事前チェック・デプロイ・tfvars 設定・GitHub App 設定を依頼された場合、
  または /setup-environment が指定された場合に使用する。
---

# 対話型・開発環境セットアップ手順 (`setup-environment`)

ユーザーと**各ステップで現状と設定内容を確認しながら**、ローカル開発環境（Docker Compose）または AWS（東京 `ap-northeast-1`）+ GHEC デプロイ環境（Terraform 一括構築）を安全にセットアップします。

## 対話・安全原則

1. **確認ファースト**: まず読み取り専用コマンドで現状を診断して簡潔に提示する。ツールイメージのビルド、コンテナ起動、`infrastructure/terraform.tfvars` の作成・更新、`terraform apply` の実行前には**必ずユーザーの承認を得る**。
2. **質問を小分けにする**: 分岐判断は `ask_question` ツールで提示し、自由入力値（Organization 名や許可 IP など）は現在のフェーズに必要な項目だけを簡潔に確認する。
3. **既存設定とシークレットの保護**:
   - 既存の `infrastructure/terraform.tfvars` を無断で上書き・削除しない。更新する場合は差分案を提示して承認を得てから編集する。
   - 秘密鍵（`.pem` 本文）、PAT、Webhook Secret の生値はチャットやログに出力しない。

### GitHub App の秘密鍵が未設定・見つからない場合（全トラック共通）

有効な代替設定がない場合は、パスを自由入力で尋ねる前に `ask_user` の単一選択で次の対応を確認する。秘密鍵の本文は求めない。

- **設定済みの場所に鍵を配置する**: 設定先を示し、ユーザーの配置完了後に再確認する。
- **別の場所にある既存の鍵を使う**: 選択後にパスだけを確認し、外部ファイルは B-1 の手順で読み取り専用マウントする。設定変更は T-3 に従う。
- **既存の GitHub App で新しい鍵を発行する**: ユーザーに App 設定での発行と安全な保存を案内し、保存先だけを確認する。
- **鍵の準備を後回しにする**: 鍵を必要としない確認だけを続け、GitHub 連携の検証と同期 E2E は保留する。

未回答の場合は鍵を探索せず、設定変更や未設定のままのデプロイに同意したとみなさない。

詳細ドキュメントは必要に応じて [docs/setup.md](../../../docs/setup.md) を参照する。

---

## Step 0: セットアップ対象の選択

ユーザーの目的が明示されていない場合、最初に `ask_question` で対象を確認する。

- `(Recommended) GitHub 関連設定 → AWS 関連設定 → デプロイまで一連で実施（フルセットアップ）`（トラック F）
- `ローカル開発・検証環境（Docker Compose / AWS・GHEC 不要）`（トラック A）
- `terraform.tfvars の内容確認・対話設定のみ`（トラック T）
- `GitHub App の作成・Install・検証のみ（terraform apply の前に実施）`（トラック G）
- `AWS（東京 ap-northeast-1）+ GHEC デプロイのみ（GitHub App・tfvars は設定済み）`（トラック B）
- `両方（ローカル検証環境の起動 ＋ フルセットアップ）`

ユーザーの依頼が特定トラックに明確な場合（例:「tfvars を確認して」）は Step 0 を省略する。「両方」はトラック A → F の順に進める。

---

## トラック A: ローカル開発・検証環境（Docker Compose）

### A-1. Docker / Compose v2 確認
1. 読み取り専用でチェックする:
   ```bash
   ./scripts/check_tools.sh --with-docker --without-gh
   ```
   （ツール本体は [check_tools.sh](../../../scripts/check_tools.sh)）
2. Docker または Compose が不足している場合は、ホストへの導入とデーモンの起動をユーザーに案内する。Python はホストに不要。

### A-2. コンテナ起動と疎通確認
1. ユーザーの承認を得てから起動する:
   ```bash
   docker compose up -d --build
   docker compose ps
   ```
2. 起動後に以下を案内する:
   - ユーザー向けポータル: `http://localhost:3000`
   - GHEC 開発者側シミュレーター: `http://localhost:8002`
   - バックエンド API Docs: `http://localhost:8000/docs`
   - RustFS コンソール (ローカル S3): `http://localhost:9001`（ID: `rustfsadmin` / PW: `rustfsadminpassword`）
   - 単体テスト: ツールイメージをビルド後、`docker compose -f compose/tools.yaml run --rm --user "$(id -u):$(id -g)" tools python3 -m unittest discover -s backend/tests -v`
   - 補足: データは名前付きボリューム（`dynamodb-data` / `rustfs-data` / `mock-ghe-data`）に永続化される。完全初期化したい場合のみ `docker compose down -v` を実行する。

---

## トラック B: AWS（東京 `ap-northeast-1`）+ GHEC 環境（Terraform 一括セットアップ）

### B-1. 前提 CLI ツールの診断と導入
ローカル State を移行する場合は、構成更新・ツール再ビルドの前に [セットアップ手順](../../../docs/setup.md) 2.3 の旧構成でのバックアップを完了する。未取得ならここで中断する。

1. ホストで [check_tools.sh](../../../scripts/check_tools.sh) を実行し、Docker の状態を確認する。
2. 承認後、ホストで `./scripts/install_tools.sh` を実行してツールイメージをビルドする。
3. [ツールコンテナの起動手順](../../../docs/setup.md#02-ツールコンテナの起動) に従い、必要なディレクトリを作成してコンテナを起動する。以降のトラック B、T、G、F のコマンドはコンテナ内で実行する。GitHub App の Manifest を使用する場合はポート `127.0.0.1:8787` の公開も指定する。
4. コンテナ内で `./scripts/check_tools.sh` を実行する。外部の秘密鍵は個別に読み取り専用でマウントし、コンテナ内のパスを `tfvars` に指定する。

### B-2. AWS CLI (SSO) 認証の確認・設定（`aws configure sso`）

#### B-2-1. 現状の診断（読み取り専用）
```bash
aws configure list-profiles
aws sts get-caller-identity --output json
```
- `get-caller-identity` が成功 → 3 へ（Account / Arn をユーザーに確認）。
- 失敗かつプロファイルあり → 2（再ログイン）へ。
- プロファイルが空 → B-2-2（`aws configure sso`）へ。
- 注意: サンドボックス内では `~/.aws` やネットワークに到達できないことがある。`NoCredentials` が出たら、同じコマンドを制限なし（`BypassSandbox`）で再実行して切り分ける。

#### B-2-2. `aws configure sso` の初回設定
`aws configure sso` は対話式（ブラウザ承認を含む）のため、**ユーザー自身のターミナルで実行してもらう**。事前に `ask_question` / 質問で次の値を確認し、入力例として一覧提示する（分からない項目は組織の AWS 管理者に確認するよう案内する）。

| プロンプト | 入力値 |
| :--- | :--- |
| SSO session name | 任意（例: `issue-sync-sso`） |
| SSO start URL | 組織の IAM Identity Center URL（例: `https://<org>.awsapps.com/start`） |
| SSO region | IAM Identity Center を有効化しているリージョン |
| SSO registration scopes | そのまま Enter（`sso:account:access`） |
| アカウント / ロール | ブラウザ承認後に一覧から、デプロイ対象のアカウントと権限ロールを選択 |
| CLI default client Region | `ap-northeast-1`（東京） |
| CLI default output format | `json` |
| CLI profile name | 任意（例: `issue-sync-prod`） |

```bash
aws configure sso --use-device-code --no-browser
```
完了後、`aws configure list-profiles` でプロファイルが作成されたことを確認し、**プロファイル名をユーザーから聞く**。

#### B-2-3. SSO ログインとアカウント確認
1. 以降の `aws` / `terraform` コマンドに使うプロファイルを環境変数で指定する（コマンドごとに `AWS_PROFILE=<PROFILE_NAME>` を付与する。`terraform` の `local-exec` へも引き継がれる）。
2. ログイン（未ログイン・期限切れ時）。ブラウザ承認が必要なため、出力された URL / コードをユーザーへ提示して承認してもらう:
   ```bash
   AWS_PROFILE=<PROFILE_NAME> aws sso login --use-device-code --no-browser
   AWS_PROFILE=<PROFILE_NAME> aws sts get-caller-identity --output json
   ```
3. 取得された `Account` / `Arn` を提示し、デプロイ対象 AWS アカウントで間違いがないか**ユーザーに確認**する。違う場合は B-2-2 でプロファイルを選び直す。
4. 以降の手順（B-3・`preflight_check.sh`・`terraform`）はすべて同じ `AWS_PROFILE` で実行する。

### B-3. 既存 Amazon Cognito User Pool・Hosted UI ドメインの確認
1. 東京リージョンの User Pool 一覧を取得してユーザーへ提示する:
   ```bash
   aws cognito-idp list-user-pools --region ap-northeast-1 --max-results 20 \
     --query 'UserPools[].{Name:Name,Id:Id}' --output table
   ```
2. 検索結果に応じて、必ず `ask_question` でユーザーに選択・確認してもらう（**勝手に新規作成へ進まない**）:
   - **既存 User Pool が 1 件以上見つかった場合**: 検出した各既存 User Pool（`<Name> (<Id>)`）を推奨選択肢として提示し、末尾に「既存プールは使わず、本システム専用の User Pool を新規作成する (`""`)」も選択肢に加える。
   - **既存 User Pool が 0 件だった場合**: 次の 3 択を提示して確認する:
     1. `このアカウントに専用の Cognito User Pool と Hosted UI ドメインを Terraform で新規作成する（existing_cognito_user_pool_id = ""）`
     2. `別の AWS プロファイル（別アカウント）または別リージョンに切り替えて既存 User Pool を探す`
     3. `手動で User Pool を作成してから再開する（中断）`
   - **新規作成が選ばれた場合のみ**: `existing_cognito_user_pool_id = ""` を設定し（Terraform が専用 Cognito User Pool・Hosted UI ドメイン〈予約語 `aws`/`amazon`/`cognito` 不可。`create_cognito_domain_prefix` が空なら自動生成〉・SPA App Client を一括作成）、自己サインアップ可否（`cognito_allow_self_signup`、推奨 `false`: 管理者作成ユーザーのみログイン可）もあわせて確認する。
3. 既存 User Pool を選択した場合、Hosted UI ドメイン設定を自動判定する:
   ```bash
   aws cognito-idp describe-user-pool --region ap-northeast-1 \
     --user-pool-id "<COGNITO_POOL_ID>" \
     --query 'UserPool.{Name:Name,DomainPrefix:Domain,CustomDomain:CustomDomain}' --output table
   ```
   - **設定済み**:
     - `CustomDomain` があれば `https://<CustomDomain>`、`DomainPrefix` があれば `https://<DomainPrefix>.auth.ap-northeast-1.amazoncognito.com` と表示して伝える。
     - `existing_cognito_domain = ""`（Terraform で自動検出）、`existing_cognito_client_id = ""`（既存 User Pool に影響を与えずに専用 SPA Client を1つ追加）で進めてよいか確認する。
   - **未設定（両方 `None`）**:
     - Hosted UI ドメインが未設定であることを説明し、追加する `create_cognito_domain_prefix`（AWS 全域で一意な半角英小文字・数字・ハイフン）をユーザーに決めてもらう。
     - 次で空き状況を確認する:
       ```bash
       aws cognito-idp describe-user-pool-domain --region ap-northeast-1 --domain "<PREFIX>" --output json
       ```

### B-4. GHEC リポジトリ・IP 制限・GitHub App の確認
1. ユーザーに以下を確認する:
   - GHEC 種別: 通常 `https://api.github.com` / Data Residency `https://api.<subdomain>.ghe.com`
   - 連携先 `github_repo_owner` / `github_repo_name`
   - CloudFront IP 制限 `allowed_cidrs`（許可 IP/CIDR リスト、または初期疎通確認用 `[]`）
2. GitHub App の作成・Install・検証は **terraform apply の前に**「トラック G」で実施する（下記）。ユーザーが後回しを希望する場合のみ、GitHub App 関連を `""` のまま進め、後日追記して再 `terraform apply` する方針を確認する。

### B-5. `infrastructure/terraform.tfvars` の作成・更新と事前チェック
1. `infrastructure/terraform.tfvars` の確認・作成・更新は「トラック T」の手順（`manage_tfvars.py`）で行う。
2. 設定値の一覧提示では以下を明示する:
   - `project_name = "issue-sync-portal"`（新規 AWS リソース名のプレフィックス。既存と衝突しなければ変更不要）
   - `aws_region = "ap-northeast-1"`（東京リージョン）
   - `github_webhook_secret = ""`（Terraform が 64 文字ランダム値を自動生成）
   - `auto_build_lambda` / `auto_configure_github` / `auto_deploy_frontend` はすべて `true`
3. [preflight_check.sh](../../../scripts/preflight_check.sh) を実行する:
   ```bash
   ./scripts/preflight_check.sh
   ```
   `[NG]` がある場合は原因と修正案をユーザーと確認し、すべてクリアになるまで解消する。

### B-6. State 用 S3 バケットと `backend.hcl` の準備（Terraform 管理外）
1. B-2 で確認した `AWS_PROFILE` を使用する。`infrastructure/backend.hcl` があれば `bucket`・`key`・`region` のみを提示し、上書きしない。なければバケット名と環境別の State キーをユーザーに確認する。東京リージョン以外の場合は中断する。
2. リポジトリ直下で `./scripts/setup_state_bucket.sh "<バケット名>"` を実行する。既存バケットは変更しない。権限不足、設定不備、通信障害などの場合は中断し、原因を報告する。
3. アカウント・バケット名・リージョン・キーと作成対象を提示し、**明示的な承認後にのみ**同じコマンドに以下の引数を順に追加して一度実行する。両方とも既存なら再実行不要。
   - `backend.hcl` がない場合のみ `--key "<State キー>"` を指定し、バケット検証後にファイルを生成する。
   - **`[未作成]`（終了コード 2）の場合のみ**、既存環境の指定ミスでないことを確認し、保護設定と保存・リクエスト料金を説明して `--create` を末尾に追加する。例: `./scripts/setup_state_bucket.sh "<バケット名>" --key "issue-synchronization/prod/terraform.tfstate" --create`。新規作成時はバージョニング有効化から 15 分待つ。
4. 失敗時は削除や再作成をせず中断する。`[OK]` かつ `backend.hcl` の保存先が対象環境と一致する場合のみ B-7 に進む。SSE-KMS の場合はキー ARN と権限も確認する。

### B-7. `terraform init` / `plan` 確認と承認後の `terraform apply`
1. `infrastructure/terraform.tfstate` が存在し、S3 への移行が未完了または不明な場合は、**`init` の前に処理を中断**し、[セットアップ手順](../../../docs/setup.md) 2.3 の「既存のローカル State を移行する場合」を案内する。自動で移行しない。
2. 新規構築か既存環境かをユーザーと確認し、初期化後に State を照合する:
   ```bash
   terraform -chdir=infrastructure init -backend-config=backend.hcl
   terraform -chdir=infrastructure state list
   ```
   既存環境で一覧の取得に失敗した場合や一覧が空・想定外の場合は **`plan`・`apply` を中断**し、アカウント・バケット・キーを再確認する。新規構築では State が未作成または空と確認できた場合のみ進む。権限・通信エラーは未作成とみなさない。
3. `terraform -chdir=infrastructure plan` の結果を提示する。`backend/Dockerfile.tools` 更新に伴う `terraform_data.lambda_build`・`terraform_data.frontend_deploy` の置き換えと Lambda コード更新は、自動ビルド・配信が有効なら想定される。これらと AWS 実リソースの削除・再作成を区別し、実リソースの削除・再作成や説明できない差分があれば中断する。
4. **ユーザーの明示的な承認を得てから**適用する:
   ```bash
   terraform -chdir=infrastructure apply
   ```
   （非対話実行する場合は承認後に `-auto-approve` を付与してよい。）
5. 適用後、`terraform -chdir=infrastructure output` から以下を提示し、ログイン・要望登録・GHEC 同期の疎通確認を案内する:
   - `portal_url`（ユーザーポータル URL）
   - `cognito_hosted_ui_domain`（自動解決された Hosted UI URL）
   - `github_webhook_url`（自動設定済みの Webhook URL）
   - `automation_enabled`（自動実行された処理の一覧）

---

## トラック T: `infrastructure/terraform.tfvars` の内容確認・対話設定

ヘルパー: [manage_tfvars.py](./scripts/manage_tfvars.py)（標準ライブラリのみ。機密値 `github_private_key` / `github_webhook_secret` / `github_token` は常にマスク表示）。

### T-1. 現状の診断
```bash
python3 .github/skills/setup-environment/scripts/manage_tfvars.py --inspect
```
- `[OK]` / `[要設定]` / `[注意]` / `[未記載]`（デフォルト適用）を表にしてユーザーへ提示する。ファイルが無い場合は `[未作成]` と表示される。
- 説明を求められた場合: `project_name` は新規 AWS リソース名のプレフィックス、`aws_region = "ap-northeast-1"` は東京、`existing_cognito_domain = ""` は User Pool からの自動検出、`github_webhook_secret = ""` は 64 文字ランダム自動生成。

### T-2. 不足・変更項目のヒアリング
- `[要設定]` と、ユーザーが変更したい項目のみを質問する。
- AWS SSO 有効なら B-3 の手順で `existing_cognito_user_pool_id` と Hosted UI ドメインの有無を調べて候補提示する。
- GitHub App 関連は「トラック G」を先に実施して値（`github_app_id` / `github_installation_id` / `github_private_key_path`）を確定する。
- 旧版の tfvars に新しい項目が無い場合は `--sync-missing-keys`（コメント付きで追記）を提案する。

### T-3. dry-run → 承認 → 書き込み
```bash
# 未作成なら（example をコピーして日本語コメントごと作成）
python3 .github/skills/setup-environment/scripts/manage_tfvars.py --init --dry-run

# 変更プレビュー（ファイルは変更されない）
python3 .github/skills/setup-environment/scripts/manage_tfvars.py --dry-run \
  --set existing_cognito_user_pool_id=ap-northeast-1_XXXXXXXXX \
  --set github_repo_owner=<ORG> --set github_repo_name=<REPO> \
  --set-json allowed_cidrs='["203.0.113.10/32"]'
```
- 「変更前 -> 変更後」をユーザーへ提示し、**明示的な承認を得てから** `--dry-run` を外して同じコマンドを実行する。既存コメント・他項目は保持される。
- 既存の `infrastructure/terraform.tfvars` を勝手に `--force-reset` しない。

### T-4. 事前チェック
[preflight_check.sh](../../../scripts/preflight_check.sh) を実行し、`[NG]` を解消する。

---

## トラック G: GitHub App の設定（terraform apply の前に実施）

Webhook URL と Secret は `terraform apply` が自動設定するため、apply 前は「App の作成・Install・Installation ID 取得・ラベル同期・tfvars 反映」までを行う。

### G-1. 状況確認 (`ask_question`)
`作成・Install 済み` / `これから新規作成` / `後で作成` から選択してもらう。「後で作成」ならトラック G を終了する。

### G-2. 新規作成（未作成の場合）
1. `github_repo_owner`、GHEC 種別（通常 `github.com` / Data Residency `<subdomain>.ghe.com`）を確認する。
2. ホストの `127.0.0.1:8787` に公開したツールコンテナ内で承認を得て起動し、ブラウザで作成ボタンを押してもらう。同じ Docker ネットワーク上の他のコンテナからも接続できるため、信頼できないコンテナとはネットワークを共有しない:
   ```bash
   python3 .github/skills/setup-environment/scripts/create_github_app_manifest.py \
     --org "<ORG>" --web-host "<GH_WEB_HOST>" --bind 0.0.0.0 --output-key "private-key.pem"
   ```
3. 出力された `github_app_id` / `github_private_key_path` と Install URL を共有し、**対象リポジトリ 1 つのみ**へ Install してもらう。`.pem` は `.gitignore` 対象で、本文はチャットに出さない。

### G-3. Installation ID の自動取得と検証
```bash
export GITHUB_API_BASE_URL="<https://api.github.com など>" GITHUB_REPO_OWNER="<ORG>" GITHUB_REPO_NAME="<REPO>" \
  GITHUB_APP_ID="<APP_ID>" GITHUB_PRIVATE_KEY_PATH="<path/to/private-key.pem>"
python3 scripts/configure_github.py --print-installation-id   # Installation ID のみ出力
GITHUB_INSTALLATION_ID="<上記の値>" python3 scripts/configure_github.py --verify-only   # 権限・イベント・リポジトリ疎通
```
[configure_github.py](../../../scripts/configure_github.py) が未 Install / 権限不足 / イベント未購読を日本語で報告する。問題があれば App 設定の修正を案内する。

### G-4. 必須ラベルの先行同期（任意・承認後）
`WEBHOOK_URL` を設定せずに実行すると、Webhook 更新をスキップしてラベル（`customer-portal` / `category:*` / `status:*`）のみ作成・更新する:
```bash
GITHUB_INSTALLATION_ID="<ID>" python3 scripts/configure_github.py
```

### G-5. tfvars へ反映
トラック T-3 の手順で dry-run → 承認 → 書き込みを行う:
```bash
python3 .github/skills/setup-environment/scripts/manage_tfvars.py --dry-run \
  --set github_app_id=<APP_ID> --set github_installation_id=<ID> \
  --set github_private_key_path=<path/to/private-key.pem>
```
その後 `./scripts/preflight_check.sh` で確認し、トラック B の `terraform apply` へ進む（Webhook URL/Secret は apply が自動設定）。

---

## トラック F: フルセットアップ（GitHub 関連設定 → AWS 関連設定 → デプロイ）

**GitHub 関係の設定をすべて終えてから、AWS 関係の設定に進む。** 各フェーズの終わりに結果を要約し、「次のフェーズへ進んでよいか」を確認する。中断・再開できるよう、完了済みフェーズは冒頭の診断で自動判定してスキップを提案する（例: App 設定済みなら F-2 を省略）。

| 区分 | フェーズ | 内容 | 参照 |
| :--- | :--- | :--- | :--- |
| 共通 | F-1 | 前提 CLI の診断・導入 | B-1 |
| **GitHub** | F-2 | GitHub App の作成 / Install / Installation ID 取得 / 検証 / ラベル先行同期 | トラック G（G-1〜G-4） |
| **GitHub** | F-3 | GitHub 関連の `tfvars` 設定（GHEC 種別・`github_repo_owner` / `github_repo_name`・App 3 項目） | トラック T（T-1〜T-3）、G-5 |
| **AWS** | F-4 | AWS SSO の設定（`aws configure sso`）・ログイン・アカウント確認 | B-2（B-2-1〜B-2-3） |
| **AWS** | F-5 | 既存 Cognito User Pool の選択と Hosted UI ドメイン確認 | B-3 |
| **AWS** | F-6 | AWS 関連の `tfvars` 設定（`existing_cognito_user_pool_id`・ドメイン関連・`allowed_cidrs` ほか） | トラック T（T-1〜T-3） |
| 検証 | F-7 | 事前チェック | `./scripts/preflight_check.sh`（`[NG]` を全解消） |
| デプロイ | F-8 | State 用 S3 の確認・準備 → `terraform init` / `plan` の確認 → 承認後 `apply` | B-6〜B-7 |
| 完了 | F-9 | 完了確認 | 下記 |

### 進め方の注意
- **順序の原則**: F-2・F-3（GitHub）がすべて完了（または「後で作成」で合意）するまで F-4 以降（AWS）へ進まない。AWS 認証の確認は GitHub 設定の後に行う。
- F-2 は AWS 認証なしで実行できる。GitHub 側の値（`github_app_id` / `github_installation_id` / `github_private_key_path`）は F-3 で `manage_tfvars.py` により `tfvars` へ反映してから AWS 関連へ進む。「後で作成する」場合は空のまま進め、F-9 で再 apply を案内する。
- F-3 / F-6 の前に `manage_tfvars.py --inspect` で構文エラー・サンプル値の残りがないか確認する。`tfvars` の更新は毎回 dry-run → 承認 → 書き込みで行う。
- B-7 の State 照合後、`plan` でビルド・配信用 `terraform_data` の置き換えと Lambda コード更新を AWS 実リソースの削除・再作成と区別する。後者や想定外の差分がないことを提示し、**明示的な承認後にのみ** `terraform apply` を実行する。失敗時は出力を要約し、原因と再実行方法をユーザーと確認する。

### F-9. 完了確認
1. `terraform -chdir=infrastructure output` から `portal_url` / `cognito_hosted_ui_domain` / `github_webhook_url` / `automation_enabled` を提示する。
2. GitHub App を先行設定済みの場合、App の Webhook 配信が成功しているか（GitHub の App 設定 > Advanced > Recent Deliveries、または [docs/setup.md](../../../docs/setup.md) 3.2 の `app/hook/deliveries` 確認）を案内する。
3. 動作確認: `portal_url` を開いてログインし、要望を 1 件登録 → GHEC に Issue（`customer-portal` + `category:*` ラベル付き）が作成されることを確認してもらう。
4. 「後で作成」を選んだ場合は、App 作成後にトラック G → T を実行して再度 `terraform apply` する手順を伝える。
