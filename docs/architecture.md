# ユーザー要望管理・GitHub Issue同期システム 要件定義・詳細アーキテクチャ設計書

## 1. システム概要と確定方針

GitHub Enterprise Cloud（以下 GHEC）のプライベートリポジトリを外部公開することなく、ユーザーからの要望登録・リリースマイルストーン確認・開発チームとの双方向コメントを実現する**ユーザー向け要望ポータル＆Issue同期基盤**です。

### 1.1 確定した設計方針サマリ

| 項目 | 確定方針 | 関連ADR |
| :--- | :--- | :--- |
| **認証連携** | **既存の Amazon Cognito User Pool を利用**し、フロントエンドから **Cognito Hosted UI へ自動リダイレクト（OAuth2 Authorization Code + PKCE）**。専用App Clientの追加（または既存Client IDの許可）のみで連携し、既存ユーザー設定へ影響を与えない。 | [ADR-0002](./adr/0002-cognito-hosted-ui-oauth2-pkce.md) |
| **既存インフラとの分離** | **既存のALB・ECS Fargate・RDS・VPCには一切変更を加えない**。別Terraform State（`infrastructure/`）によるサーバーレス構成（CloudFront + S3 + API Gateway + Lambda + DynamoDB）で完全独立構築する。 | [ADR-0001](./adr/0001-serverless-isolated-aws-architecture.md) |
| **AWS追加コスト** | 常時稼働リソースゼロの従量課金構成により **月額 約\$0.2〜\$2.0** に抑制。SSM Parameter Store (`SecureString`) 利用でシークレット管理固定費もゼロ化。 | [ADR-0001](./adr/0001-serverless-isolated-aws-architecture.md) |
| **Issue同期対象** | ① ユーザーポータルから起票された要望<br/>② GHEC上で開発者が `customer-portal` ラベル＋ `category:*` ラベルを付与して代理起票したIssue<br/>※上記以外の社内IssueはDynamoDBへ一切取り込まず完全隔離。 | [ADR-0003](./adr/0003-ghe-sync-whitelist-and-opt-in-comments.md) |
| **開発者コメント公開** | **Opt-in方式**：GHEC Issue上で先頭に `/public` または `[ユーザー共有]` を付けたコメントのみユーザーへ同期（誤公開防止）。プレフィックスなしのコメントは社内議論用として非同期。 | [ADR-0003](./adr/0003-ghe-sync-whitelist-and-opt-in-comments.md) |
| **設定・ローカル検証** | カテゴリ定義は `config/portal.yaml` + `config/categories/*.yaml` の1カテゴリ1ファイル構成。ローカルはサービス分割 Docker Compose（`compose/*.yaml`）+ DynamoDB Local + RustFS + Mock GHEC で完結。 | [ADR-0004](./adr/0004-split-config-and-local-docker-stack.md) |
| **第三者アクセス制限** | **CloudFront Functions IP CIDR 制限（案1）**で `/*`・`/api/*` を許可 IP に限定し、`X-Origin-Verify` カスタムヘッダで API Gateway 直叩きを遮断。Webhook（`/webhooks/github`）は HMAC-SHA256＋リポジトリ名一致検証で分離。 | [ADR-0005](./adr/0005-third-party-access-restriction-options.md) |
| **テナント・MVP範囲** | 単一ユーザー向け（ログインユーザー間で要望・マイルストーン一覧を共有）。MVPはWebポータル＆GHEC双方向同期＋Terraform一式（メール/Teams通知は将来拡張）。 | — |

### 1.2 要求チェックリストとの対応表

| 要求 | 実現方式 |
| :--- | :--- |
| **複数カテゴリへの分類管理** | `config/categories/*.yaml` で1カテゴリ1ファイル定義し、GHECラベル（`customer-portal` + `category:<id>`）と1対1でマッピング |
| **カテゴリごとの入力項目定義** | カテゴリYAMLごとにテキスト・複数行・ドロップダウン・チェックボックス・日付フィールドをスキーマ定義可能 |
| **非Markdownユーザー向けフォーム** | Webフォームの入力欄・プルダウン・チェックボックス・ファイルドロップゾーンで直感的に入力可能 |
| **Issue（Markdown形式）への自動変換** | フォーム回答を起票者メタ情報テーブル・見出し（`### 項目名`）・チェックリスト・添付リンク付きの整形済みMarkdownへ自動変換してGHEC Issueを作成 |
| **ユーザー・開発者双方向コメント** | ユーザーはWeb詳細画面から、開発者はGHEC Issue上で `/public` または `[ユーザー共有]` を付けて双方向コメント可能 |
| **カテゴリ別・マイルストーン別一覧** | Webアプリ上でカテゴリ別タブ、マイルストーン別フィルタ/グルーピング（リリース予定日表示付き）、ステータス絞込・キーワード検索に対応 |
| **画像などの添付ファイル対応** | S3署名付きURLによるアップロード・プレビュー表示、およびGHEC側貼り付け画像のS3自動プロキシ複製に対応 |
| **対象カテゴリ以外のIssue非公開** | DynamoDB分離＋`customer-portal` ラベルホワイトリスト検証により社内Issueを完全遮断 |
| **既存AWS環境への非干渉** | 既存ALB/VPC/ECS/RDSに一切触れず、`infrastructure/` 配下の独立Terraformスタックで構築 |
| **AWSコスト極小化** | フルサーバーレス従量課金構成（想定月額 約\$0.2〜\$2.0） |

---

## 2. システムアーキテクチャ

### 2.1 全体構成図（既存環境との境界）

```mermaid
flowchart TB
    subgraph Existing["既存AWS環境（変更なし・非干渉）"]
        ExCognito["既存 Amazon Cognito / User Pool / Hosted UI"]
        ExALB["既存 ALB / ECS / RDS / VPC（一切触れない）"]
    end

    subgraph Customer["ユーザー環境"]
        Browser["Webブラウザ"]
    end

    subgraph NewStack["新規AWS環境（独立Terraform State: infrastructure/）"]
        CF["CloudFront + CF Functions (IP制限) / /* → S3・/api/* → API GW"]
        APIGW["API Gateway (HTTP API) + Cognito JWT Authorizer"]
        LambdaAPI["AWS Lambda (ARM64 / Python 3.12) / FastAPI + Mangum"]
        DDB[("Amazon DynamoDB (Requests / Comments / Milestones)")]
        S3Att["Amazon S3（添付ファイル保管・完全非公開）"]
        SSM["SSM Parameter Store（GitHub App秘密鍵・Webhook・Origin Secret）"]
    end

    subgraph GHEC["GitHub Enterprise Cloud（非公開リポジトリ）"]
        GHApp["GitHub App"]
        Repo["開発リポジトリ（Issues / Milestones / Labels）"]
    end

    Browser -->|"1. フロント配信 & /api/* (IP制限)"| CF
    Browser -->|"2. 未認証時に自動リダイレクト (OAuth2 Auth Code + PKCE)"| ExCognito
    ExCognito -.->|"3. /auth/callback/ へコード返却・トークン交換"| Browser
    CF -->|"4. /api/* 転送 (X-Origin-Verify + Bearer JWT)"| APIGW
    APIGW -.->|"公開鍵 JWKS でJWT検証"| ExCognito
    Browser -->|"5. 署名付きURLでファイル送受信"| S3Att

    APIGW -->|"/api/* (Origin検証 + JWT), /webhooks/github (HMAC + Repo検証)"| LambdaAPI

    LambdaAPI --> DDB
    LambdaAPI --> S3Att
    LambdaAPI --> SSM
    LambdaAPI -->|"Issue・コメント投稿 / 画像複製取得"| GHApp
    GHApp --> Repo
    Repo -->|"Webhook (HMAC-SHA256)"| APIGW
```

> **既存Cognitoへの影響最小化について**
> API GatewayのJWT Authorizerは既存Cognito User Poolの公開JWKSエンドポイント（読み取り専用）を参照してトークン検証を行います。既存User Poolに対しては、ポータル用の **App Client を1つ追加するだけ**（または既存Client IDを指定するだけ）で連携でき、既存のALBやECSアプリの設定変更・再起動は一切不要です。

### 2.2 AWSコスト試算（小〜中規模利用：月間数千アクセス・数百要望想定）

| サービス | 用途 | 課金体系・無料枠 | 想定月額コスト |
| :--- | :--- | :--- | :--- |
| **Amazon S3 + CloudFront + CF Functions** | Next.js静的配信・`/api/*`統合・IP CIDR制限・添付ファイル保存 | S3: 約\$0.025/GB、CF: 1TB/月まで無料枠あり、CF Functions: 100万回あたり\$0.10 | **\$0.1 〜 \$0.5** |
| **Amazon Cognito** | ユーザーログイン認証（既存User Pool利用） | 10,000 MAUまで無料（既存枠内） | **\$0.00** |
| **API Gateway (HTTP API) + Lambda** | FastAPI実行・Webhook処理（ARM64 Graviton2） | HTTP APIはREST API比で約70%安、Lambda 100万回/月無料枠内 | **\$0.00 〜 \$0.5** |
| **Amazon DynamoDB** | 要望・コメント・マイルストーン保存 | オンデマンド課金（`PAY_PER_REQUEST`、待機課金ゼロ） | **\$0.1 〜 \$1.0** |
| **SSM Parameter Store** | GitHub App秘密鍵・Webhook Secret保存 | Standardパラメータ（`SecureString`）無料 | **\$0.00** |
| **合計** | | | **約 \$0.2 〜 \$2.0 / 月** |

> [!TIP]
> Secrets Manager（1シークレットあたり \$0.40/月）の代わりに **SSM Parameter Store (`SecureString` / KMS標準キー)** を採用することで、認証情報の暗号化管理を維持しつつ固定費をゼロにしています。また Lambda は VPC 外で実行するため NAT Gateway 費用も発生しません。

---

## 3. データフロー（シーケンス）

```mermaid
sequenceDiagram
    actor Cust as ユーザー (Webブラウザ)
    participant Cog as 既存 Cognito Hosted UI
    participant API as API GW + Lambda (FastAPI)
    participant S3 as Amazon S3
    participant DDB as DynamoDB
    participant GHEC as GitHub Enterprise Cloud
    actor Dev as 開発チーム

    Note over Cust,Cog: 0. 認証 (OAuth2 Authorization Code + PKCE)
    Cust->>Cog: 未認証時 /oauth2/authorize へ自動リダイレクト
    Cog-->>Cust: /auth/callback/?code=...
    Cust->>Cog: POST /oauth2/token (code + code_verifier)
    Cog-->>Cust: ID Token / Access Token / Refresh Token

    Note over Cust,Dev: 1. 新規要望の登録
    Cust->>API: 添付用URL要求 (POST /api/attachments/presign)
    API-->>Cust: S3 Presigned PUT URL
    Cust->>S3: ファイル直接アップロード
    Cust->>API: フォーム送信 (POST /api/requests)
    API->>API: バリデーション＆JSON入力をMarkdownに変換
    API->>GHEC: Issue作成 (ラベル: customer-portal, category:*)
    GHEC-->>API: issue_number 返却
    API->>DDB: 要望データ・issue_numberマッピング保存
    API-->>Cust: 登録完了

    Note over Cust,Dev: 2. 開発者からのマイルストーン設定・返信
    Dev->>GHEC: Milestone設定 & "/public ご要望ありがとうございます..." コメント投稿
    GHEC->>API: Webhook (issues / issue_comment) + HMAC署名
    API->>API: HMAC検証 & DDB登録済みIssueか確認
    API->>GHEC: (コメント内に画像URLがあれば) 非公開画像取得
    API->>S3: 画像をS3へ複製保存
    API->>DDB: マイルストーン・公開コメントを更新
    Cust->>API: 要望詳細取得 (GET /api/requests/{id})
    API->>DDB: データ取得 (S3署名付きGET URL発行)
    API-->>Cust: 最新マイルストーン・開発者コメント・画像表示
```

---

## 4. 詳細仕様

### 4.1 共通設定・カテゴリ別動的フォームスキーマ

コード変更なしでカテゴリや入力項目を追加・変更できるよう、`config/portal.yaml`（共通設定）と `config/categories/*.yaml`（1カテゴリ1ファイル）へ分離しています。

- **`config/portal.yaml`**: `portal_label`（`customer-portal`）、`public_comment_prefixes`（`/public`, `[ユーザー共有]`）、`status_label_mapping`（`status:*` ラベルと表示名の対応）
- **`config/categories/*.yaml`**: 各カテゴリファイルに `id`, `order`, `name`, `description`, `github_label`, `fields` を記述
  - 対応フィールド型: `text`（単一行）、`textarea`（複数行）、`select`（ドロップダウン）、`checkboxes`（複数選択）、`date`（`YYYY-MM-DD`）
  - 初期カテゴリ: `feature.yaml`（機能追加・改善要望）、`bug.yaml`（不具合・動作報告）、`question.yaml`（質問・運用相談）
  - 起動時（読み込み時）に `id` と `github_label` の重複チェックおよび `order` 順ソートを実施

### 4.2 データモデル設計（Amazon DynamoDB）

オンデマンド課金（`PAY_PER_REQUEST`）の3テーブル構成で待機コストゼロ・高速逆引きを実現します。

1. **`<prefix>-requests` テーブル**（要望本体）
   - **PK**: `request_id` (`S`)
   - **GSI**: `github_issue_number-index`（PK: `github_issue_number` (`N`) — Webhook受信時の高速逆引き用）
   - **主な属性**: `title`, `category_id`, `status` (`open` / `in_review` / `planned` / `in_progress` / `released` / `closed`), `github_issue_number`, `github_state`, `milestone_id`, `milestone_title`, `milestone_due_on`, `form_answers`, `customer_markdown`, `attachments`, `created_by_email`, `created_by_name`, `source` (`portal` | `github`), `is_visible` (`Boolean` — ラベル解除時に `false` 化), `comment_count`, `created_at`, `updated_at`

2. **`<prefix>-comments` テーブル**（公開コメント履歴）
   - **PK**: `request_id` (`S`), **SK**: `sort_key` (`S` — `<created_at>#<comment_id>`)
   - **GSI**: `github_comment_id-index`（PK: `github_comment_id` (`N`) — GHEC側コメント編集・削除時の同期用）
   - **主な属性**: `comment_id`, `author_type` (`customer` | `developer`), `author_name`（開発者側は「開発チーム」に表示名を統一）, `body`（`/public` 除去＆画像URL書き換え後のMarkdown）, `attachments`, `created_at`, `updated_at`

3. **`<prefix>-milestones` テーブル**（GHECマイルストーンキャッシュ）
   - **PK**: `milestone_id` (`N` — GitHub Milestone Number)
   - **主な属性**: `title`, `description`, `state` (`open` | `closed`), `due_on`, `updated_at`
   - 公開中のユーザー要望（`is_visible=True`）に1件以上紐づくマイルストーンのみキャッシュする。

### 4.3 GHEC Webhook 同期ルール詳細

| GitHub イベント | アクション | 同期処理内容 |
| :--- | :--- | :--- |
| **`issues`** | `opened`, `labeled` | `customer-portal` と有効な `category:*` ラベルの両方が付いている場合のみ、新規登録または `is_visible=true` で公開（代理起票対応）。PRは除外。 |
| **`issues`** | `unlabeled`, `deleted` | `customer-portal` ラベルが外された場合または削除された場合、`is_visible=false` に更新しユーザー画面から即座に非表示化。紐づいていたマイルストーンの公開要望が0件になった場合は `milestones` キャッシュからも削除。 |
| **`issues`** | `edited`, `closed`, `reopened`, `milestoned`, `demilestoned` | 登録済みIssueのみ、タイトル・状態・進行ラベル（`status:*`）・マイルストーン情報を更新。マイルストーン解除・付け替えにより旧マイルストーンの公開要望が0件になった場合は `milestones` キャッシュからも削除。 |
| **`issue_comment`** | `created` | ① ポータル自身が投稿したコメント（HTMLコメントマーカー `<!-- portal-comment-id: ... -->` 付き）は二重登録防止のため無視。<br/>② 先頭が `/public` または `[ユーザー共有]` の場合のみプレフィックスを除去し、GHEC内画像があればS3へ複製して `comments` へ保存。 |
| **`issue_comment`** | `edited` | 公開済みコメントなら本文更新。編集で `/public` が外された場合は `comments` から削除（即時非公開化）。逆に後から `/public` が追記された場合は新規公開。 |
| **`issue_comment`** | `deleted` | `github_comment_id` が一致するレコードを `comments` から削除。 |
| **`milestone`** | `created`, `edited`, `closed`, `deleted` | 公開中のユーザー要望（`is_visible=True`）に紐づくマイルストーンのみ `milestones` テーブルおよび該当 `requests` の情報（タイトル・予定日）を同期。未紐づけのマイルストーンは保存せず無視（残存キャッシュがあれば削除）。 |

### 4.4 API エンドポイント設計（FastAPI）

- **ユーザー向けAPI（すべて API Gateway の Cognito JWT Authorizer で保護）**
  - `GET /api/categories`: カテゴリ一覧と動的フォーム定義の取得
  - `GET /api/milestones`: 公開中のユーザー要望に紐づくマイルストーン一覧の取得
  - `GET /api/requests`: 要望一覧取得（`category_id`, `milestone` (`<id>` | `unassigned`), `status`, `q` フィルタ対応）
  - `POST /api/requests`: 新規要望の登録（バリデーション → Markdown変換 → GHEC Issue作成 → DynamoDB保存）
  - `GET /api/requests/{request_id}`: 要望詳細＋公開コメント一覧＋添付署名付きGET URL取得
  - `POST /api/requests/{request_id}/comments`: ユーザーコメント投稿（GHEC Issueへコメント同期）
  - `POST /api/attachments/presign`: 添付ファイルアップロード用のS3署名付きPUT URL発行（MIMEタイプ・最大10MBバリデーション付き）
- **Webhook API（HMAC-SHA256 `X-Hub-Signature-256` 検証で保護）**
  - `POST /webhooks/github`: GHECからのイベント受信・同期処理
- **ヘルスチェック**
  - `GET /healthz`: 死活確認（API Gateway経由の公開ルート外）

### 4.5 添付ファイル（画像・資料）の双方向プロキシ仕様

既存 S3 バケットへの影響回避・GitHub 添付 API 不在・DynamoDB 400KB 制約を踏まえ、新規の専用プライベート S3 バケットを採用しています（判断根拠は [ADR-0006](./adr/0006-dedicated-s3-bucket-for-attachments.md) を参照）。

1. **ユーザー → 開発者（ポータルで添付）**: Webアプリから S3 Presigned PUT URL を用いて直接非公開バケットへアップロードし、GHEC Issue / コメント本文にはファイル名・ポータル参照リンクを記載します。
2. **開発者 → ユーザー（GHEC Issue上で画像添付）**: `/public` コメント内に含まれる GHEC 画像URL（Markdown画像 / `<img>` タグ）を Webhook 処理時に GitHub App トークンでダウンロードし、S3 へ複製保存（`github-mirror/` プレフィックス）した上で `attachment://<id>` プレースホルダへ置換します。ユーザーが詳細APIを呼び出した際に短命な Presigned GET URL へ展開して表示します。

---

## 5. セキュリティ・情報隔離（多層防御）

| 防御層 | 仕組み | 効果 |
| :--- | :--- | :--- |
| **① データストア分離** | ユーザーAPIはDynamoDBのみを参照し、ユーザーリクエスト時にGHECの検索/一覧APIを呼び出さない | GHEC上の他Issueが誤って検索ヒットする可能性が構造的にゼロ |
| **② ホワイトリスト同期** | `customer-portal` + 有効な `category:*` ラベルを持つIssue（または追跡済みID）以外のWebhookは即時破棄。マイルストーンも公開中のユーザー要望に紐づくもののみ同期・表示 | 開発タスク・障害チケット・セキュリティIssue・社内専用マイルストーンはDynamoDBへ一切入らず、ユーザー画面にも露出しない |
| **③ メタデータ最小化** | 担当者（Assignee）、内部ラベル、Project内部フィールド、PRリンク・コミット参照を同期対象から除外。開発者コメント表示名も「開発チーム」に統一 | 社内体制・個人アカウント・コード情報の漏洩を防止 |
| **④ Opt-in コメント公開** | 開発者コメントは `/public` または `[ユーザー共有]` プレフィックス付きのみ同期し、削除・編集による取り消しにも対応 | 社内議論の誤公開事故を構造的に防止 |
| **⑤ 通信・認証・IP制限保護** | CloudFront Functions による `/*`・`/api/*` のユーザー IP CIDR 制限、`X-Origin-Verify` による API Gateway 直叩き遮断、既存Cognito Hosted UI（OAuth2 PKCE `S256` + `state` 検証）、JWT Authorizer、Webhook HMAC-SHA256＋リポジトリ名検証、S3パブリックアクセス完全ブロック | 許可外 IP からのアクセス・API 直叩き・なりすましリクエスト・トークン奪取を防止 |

---

## 6. ローカル検証環境構成（Docker Compose）

実環境のAWSやGHECへ接続せず、`docker compose up --build` だけで全連携を一気通貫検証できます。Compose定義は `compose/` 配下にサービス単位で分割管理しています。

- **`compose/frontend.yaml`** (`http://localhost:3000`): Next.js ユーザーポータル（`NEXT_PUBLIC_DEV_AUTH=true` でオフライン簡易ログイン）
- **`compose/backend.yaml`** (`http://localhost:8000`): FastAPI バックエンド（起動時に DynamoDB テーブル3つと RustFS バケットを自動作成）
- **`compose/dynamodb-local.yaml`** (`http://localhost:8001`): Amazon DynamoDB Local
- **`compose/rustfs.yaml`** (`http://localhost:9000` / コンソール `http://localhost:9001`): RustFS（S3互換ストレージ）
- **`compose/mock-ghe.yaml`** (`http://localhost:8002`): GHEC 開発者側シミュレーター（REST API互換＋HMAC署名付きWebhook送信UI）

---

## 7. 関連ドキュメント・ADR

- [ADR 一覧（docs/adr/README.md）](./adr/README.md)
  - [ADR-0001: 既存AWS環境非干渉のサーバーレス独立構成](./adr/0001-serverless-isolated-aws-architecture.md)
  - [ADR-0002: Cognito Hosted UI 自動リダイレクト（OAuth2 PKCE）の採用](./adr/0002-cognito-hosted-ui-oauth2-pkce.md)
  - [ADR-0003: GHECホワイトリスト同期・Opt-inコメント公開・S3画像プロキシ](./adr/0003-ghe-sync-whitelist-and-opt-in-comments.md)
  - [ADR-0004: 設定ファイル分割・Docker Compose分割とRustFSの採用](./adr/0004-split-config-and-local-docker-stack.md)
  - [ADR-0005: 第三者アクセス制限（CloudFront Functions IP 制限と入口分離）](./adr/0005-third-party-access-restriction-options.md)
  - [ADR-0006: 添付ファイル保管への新規専用 S3 バケット採用](./adr/0006-dedicated-s3-bucket-for-attachments.md)
  - [ADR-0007: Next.js 16 と ESLint 10 の採用](./adr/0007-nextjs-16-eslint-10.md)
- [セットアップ・デプロイ・運用手順書](./setup.md)
