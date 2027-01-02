# Issue_synchronization — ユーザー要望管理・GitHub Enterprise Issue同期システム

GitHub Enterprise Cloud（非公開リポジトリ）を外部へ公開することなく、ユーザーからの要望登録・リリースマイルストーン共有・開発チームとの双方向コメントを実現するサーバーレスWebポータル＆同期基盤です。

## 主な特徴

- **カテゴリ別・非Markdownユーザー向け動的フォーム**: `config/categories/*.yaml`（1カテゴリ1ファイル）と [config/portal.yaml](./config/portal.yaml) でカテゴリ・入力項目（テキスト・複数行・選択肢・チェックボックス・日付）を自由に定義し、GHEC Issueの整形済みMarkdownへ自動変換します。
- **双方向コメント＆誤公開防止（Opt-in方式）**: ユーザーはWebポータルから、開発者はGHEC Issue上で先頭に `/public` または `[ユーザー共有]` を付けたコメントのみユーザーへ同期します。通常のIssueコメントは社内議論用として安全に隔離されます。
- **添付ファイル・画像の双方向プロキシ**: ユーザーからの添付はS3署名付きURLで安全に保管し、開発者がGHEC Issueコメントに貼り付けた非公開画像もS3へ自動ミラーリングしてユーザー画面に表示します。
- **非公開Issueの完全遮断（多層防御）**: ユーザーAPIはDynamoDBのみを参照し、`customer-portal` ＋ `category:*` ラベルを持つ対象Issue以外の社内タスク・障害チケットは一切取り込みません。
- **既存AWS環境への非干渉＆極小コスト**: 既存のAmazon Cognito User Pool（Hosted UI / OAuth2 Authorization Code + PKCE 自動リダイレクト）とJWT認証で連携し、既存のALB / ECS Fargate / RDS / VPCには一切触れずフルサーバーレス（CloudFront + S3 + API Gateway HTTP API + Lambda + DynamoDB + SSM Parameter Store、想定月額 約\$0.2〜\$2.0）で動作します。

---

## Docker Compose によるローカル動作確認（AWS/GHECアカウント不要）

実環境のAWSやGHECに接続せず、ローカルPC上の `docker compose` だけで **ユーザーポータル ⇔ FastAPI ⇔ DynamoDB Local / RustFS(S3) ⇔ GHEC開発者シミュレーター（署名付きWebhook連携）** の全機能を一気通貫でテストできます。

ホストには Docker Engine と Docker Compose v2 が必要です。Node.js、Python、AWS CLI、Terraform はコンテナで実行します。

### 1. 起動コマンド

```bash
docker compose up --build
```

起動すると以下のエンドポイントが利用可能になります（DynamoDBの3テーブルとRustFSのS3バケットは起動時に自動作成されます）。

| サービス | URL | 用途 |
| :--- | :--- | :--- |
| **ユーザー向けWebポータル (Next.js)** | http://localhost:3000 | ユーザー視点でのログイン・要望起票・添付・一覧・コメント確認 |
| **GHEC 開発者側シミュレーター** | http://localhost:8002 | 開発チーム視点でのIssue Markdown確認・マイルストーン設定・`/public` 返信・Webhook送信 |
| **バックエンド API (FastAPI Docs)** | http://localhost:8000/docs | OpenAPI / Swagger UI |
| **RustFS コンソール (ローカルS3)** | http://localhost:9001 | 添付ファイル・GHEC複製画像のS3保存確認（ID: `rustfsadmin` / PW: `rustfsadminpassword`） |

### 2. ローカル一気通貫テスト手順（ウォークスルー）

1. **社内Issueが非公開であることの確認**
   - http://localhost:8002 （GHECシミュレーター）を開くと、初期データとして `#1 [社内極秘] RDS PostgreSQL バージョンアップ...`（`customer-portal` ラベルなし）が存在します。
   - http://localhost:3000 （ユーザーポータル）を開き、任意のメールアドレス（例: `tanaka@customer.co.jp`）と任意のパスワードでログインすると、社内Issue `#1` が**一切表示されない**ことを確認できます。
2. **ユーザーからの要望（Issue）新規作成と画像添付**
   - ユーザーポータルの「**＋ 新規要望を登録**」からカテゴリを選び、フォーム入力と画像添付を行って登録します。
   - GHECシミュレーター（http://localhost:8002 ）を更新すると、整形済みMarkdownに変換されたIssue `#2` が `customer-portal` + `category:*` ラベル付きで自動起票されています。
3. **開発チームからのマイルストーン割当・ステータス更新**
   - GHECシミュレーター（GitHub Light 風 UI）の Issues 一覧から Issue `#2` を開き、右サイドバーの **Labels** で `status:planned` にチェック、**Milestone** で `v1.4.0（2027年2月リリース）` を選択して「**Labels / Milestone を適用**」を押します。
   - ユーザーポータルを更新すると、マイルストーン・リリース予定日・ステータスバッジが即座に反映されます。
4. **社内コメントの隔離と `/public` 返信（非公開画像のS3ミラーリング）・編集取消**
   - Issue `#2` のタイムライン下部にあるコメント欄で、プレフィックスなしのコメント（例: `社内確認メモです`）を投稿しても、ユーザーポータルには表示されません。
   - 次に「**/public を先頭に挿入**」ボタンを使って `/public ご要望ありがとうございます。以下の構成で対応予定です。` を入力し、「**サンプル非公開画像を添付**」にチェックを入れて **Comment** を押します。
   - ユーザーポータルの要望詳細画面を開くと、`/public` が除去された開発チームの返信と、RustFS（S3）へ自動複製された添付画像が表示されます。また、GHEC シミュレーター上でコメントの **Edit** から `/public` を外して更新すると、ユーザーポータルから即座に取り消されます。
   - マイルストーンの作成・編集・クローズ・削除は **Milestones** タブから、Webhook 送信履歴の確認は **Webhooks** タブから行えます。

停止する場合は `docker compose down` を実行してください。DynamoDB Local（`dynamodb-data`）・RustFS（`rustfs-data`）・Mock GHEC（`mock-ghe-data`）のデータは Docker 名前付きボリュームに永続化されるため、再度 `docker compose up` してもデータは保持されます。全データを完全に初期化してやり直したい場合は `docker compose down -v` を実行してください。

---

## ディレクトリ構成

```text
.
├── .github/
│   └── skills/                # GitHub Copilot / Antigravity 共通 Agent Skills
│       ├── apple-hig/              # Apple HIG に沿った画面の設計基準と検査スクリプト（.claude/skills からもリンク）
│       ├── dynamodb-and-ghe-sync/  # Backend（DynamoDB / FastAPI / GHEC 同期）ガードレール
│       └── setup-environment/      # 対話型・環境セットアップスキル
├── compose.yaml               # ルート Compose 定義（include で各サービスを統合）
├── compose/                   # サービス別 Docker Compose 定義
│   ├── backend.yaml           # FastAPI バックエンド
│   ├── dynamodb-local.yaml    # DynamoDB Local
│   ├── frontend.yaml          # Next.js ユーザー向けポータル
│   ├── tools.yaml             # 開発・テスト・デプロイ用ツール
│   ├── tools-deploy.yaml      # デプロイ時の認証情報のマウント
│   ├── rustfs.yaml            # RustFS (ローカルS3互換ストレージ)
│   └── mock-ghe.yaml          # GHEC 開発者側シミュレーター
├── config/
│   ├── portal.yaml            # 共通設定（公開ラベル・コメントプレフィックス・ステータス）
│   └── categories/            # カテゴリ別動的フォーム定義（1カテゴリ1ファイル）
│       ├── feature.yaml       # 機能追加・改善要望
│       ├── bug.yaml           # 不具合・動作報告
│       └── question.yaml      # 質問・運用相談
├── backend/                   # FastAPI + Mangum (Python / AWS Lambda & Docker対応)
├── frontend/                  # Next.js (TypeScript / Tailwind CSS / Static Export)
├── mock_ghe/                  # ローカル検証用 GHEC 開発者側シミュレーター & Webhook送信UI
├── infrastructure/            # Terraform（既存環境と分離したAWSサーバーレススタック）
├── scripts/
│   ├── build_lambda_package.sh  # Lambda (ARM64/Python 3.12) ZIP ビルド
│   ├── check_tools.sh           # 前提 CLI ツールの導入有無・バージョン一括確認スクリプト
│   ├── configure_github.py      # GHEC 必須ラベル同期・GitHub App Webhook 自動設定・事前検証
│   ├── deploy_frontend.sh       # Next.js ビルド・S3 同期・CloudFront キャッシュ無効化
│   ├── install_tools.sh         # Docker の確認とツールイメージのビルド
│   └── preflight_check.sh       # terraform apply 前の事前設定（AWS/Cognito/GitHub App）一括確認
└── docs/
    ├── architecture.md        # 要件定義・詳細アーキテクチャ設計書
    ├── setup.md               # GitHub App設定・AWSデプロイ・日常運用ガイド
    ├── test_cases.md          # 単体テストケース仕様書
    └── adr/                   # Architecture Decision Records（意思決定記録）
```

## 単体テストの実行

```bash
docker compose -f compose/tools.yaml build tools
docker compose -f compose/tools.yaml run --rm --user "$(id -u):$(id -g)" tools \
  python3 -m unittest discover -s backend/tests -v
```

各テストケースの対象・条件・期待値の一覧は [単体テストケース仕様書](./docs/test_cases.md) を参照してください。

## ドキュメント

- [要件定義・詳細アーキテクチャ設計書](./docs/architecture.md)
- [ADR 一覧（Architecture Decision Records）](./docs/adr/README.md)
- [単体テストケース仕様書](./docs/test_cases.md)
- [セットアップ・デプロイ・運用手順書](./docs/setup.md)
