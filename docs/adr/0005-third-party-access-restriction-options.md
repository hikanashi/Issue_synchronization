# ADR-0005: 第三者アクセス制限（CloudFront Functions IP 制限と入口分離）

- **ステータス**: Accepted
- **決定日**: 2026-12-29

## コンテキスト

既存環境では Security Group（SG）および WAF を用いて第三者からのアクセスを制限している。本ユーザー要望ポータルについても、既存の SG / WAF 設定と同等に第三者からのアクセスを遮断できるかが検討課題となった。また、[ADR-0002](./0002-cognito-hosted-ui-oauth2-pkce.md) にてフロントエンド主導の Cognito Hosted UI 自動リダイレクト（OAuth2 PKCE）を採用した。

## AWS仕様上の制約

1. **Security Group**: CloudFront および API Gateway HTTP API は VPC 外のマネージドサービスであり、SG を直接アタッチできない。
2. **既存 WAF（ALB 用）**: ALB 用の WAF は `REGIONAL` スコープ（例: `ap-northeast-1`）だが、CloudFront には `CLOUDFRONT` スコープ（`us-east-1`）の WAF しかアタッチできず、**そのまま流用できない**。また API Gateway HTTP API 自体も WAF の直接アタッチに非対応。
3. **GHEC Webhook の通信元**: ユーザー向け画面・API（`/api/*`）をユーザー拠点 IP に制限する場合でも、GHEC からの Webhook（`/webhooks/github`）は GitHub 側 IP から送信されるため、ユーザー IP 制限の対象外とし、HMAC-SHA256 署名検証＋リポジトリ名一致検証で保護する必要がある。

## 決定内容

**案1：CloudFront Functions による IP CIDR 制限 ＋ `/api/*` CloudFront 統合 ＋ `X-Origin-Verify` オリジン検証**を採用する。

1. **ユーザー向け入口（CloudFront: `/*` および `/api/*`）**
   - `aws_cloudfront_function.viewer_guard`（`cloudfront-js-2.0`）をデフォルト動作（S3 静的配信）および `/api/*`（API Gateway オリジン）の双方の `viewer-request` に関連付ける。
   - `var.allowed_cidrs` に設定されたユーザー IP / CIDR 以外からのリクエストは、CloudFront エッジで即座に `403 Forbidden` を返す（HTML/JS も API も一切到達不可）。
   - `/api/*` は同一オリジン配信となるため CORS が不要となり、`AllViewerExceptHostHeader` ポリシーで `Authorization` JWT を API Gateway へ転送する。
2. **API Gateway 直叩き遮断（`X-Origin-Verify`）**
   - Terraform の `random_password` で生成した共有シークレットを CloudFront カスタムヘッダ `X-Origin-Verify` および SSM Parameter Store (`SecureString`) に設定する。
   - FastAPI 側（`require_current_user`）で定数時間比較（`hmac.compare_digest`）によりヘッダを検証し、不一致・未指定の場合は `403` で拒否する。
3. **GHEC Webhook 入口の分離（`POST /webhooks/github`）**
   - API Gateway 上で直接公開し、HMAC-SHA256 署名検証（`X-Hub-Signature-256`）および `repository.full_name` 一致検証を必須とする。

## 検討した代替案

| 案 | 構成 | 評価・見送り理由 |
| :--- | :--- | :--- |
| **案1（採用）** | **CloudFront Functions で IP 制限** | 追加固定費ほぼ \$0/月、既存環境非干渉。ADR-0002（方法2）の「認証前でも静的 JS が取得可能」という弱点も完全に補完できる。 |
| **案2** | **CloudFront + 新規 WAF (`CLOUDFRONT` スコープ)** | 既存環境非干渉のまま L7 マネージドルールまで揃えられるが、Web ACL 等で月額 約\$6〜\$10 の固定費が追加発生するため現時点は見送り（将来必要になれば追加可能）。 |
| **案3** | **既存 ALB 相乗り** | ADR-0002（方法2）採用後は ALB の Cognito 認証と二重認証になり、さらに S3 静的ホスティングを ALB から直接ターゲットにできないため不採用。 |

## 影響・結果・補足

- 許可 CIDR 外の第三者はポータルの HTML/JS および `/api/*` へ一切到達できなくなる（API Gateway URL を直接叩いても `X-Origin-Verify` 検証で `403`）。
- CloudFront Functions の追加コストは 100 万リクエストあたり \$0.10 と極めて低く、小〜中規模利用では **ほぼ \$0 / 月**。
- **Cognito Hosted UI の露出範囲**: リダイレクト先の Cognito Hosted UI 自体は AWS Cognito のエンドポイントのため、URL を直接知る第三者にはログイン画面自体は表示される（既存 ALB＋Cognito 構成と同等）。Hosted UI 自体も IP 制限したい場合は、将来的に既存 `REGIONAL` WAF を既存 Cognito User Pool へ関連付ける運用で対応できる。
- **GHEC Webhook のさらなる厳格化余地**: 組織規定で Webhook 用 HTTPS エンドポイント自体も許可されない場合は、EventBridge Scheduler 定期ポーリングまたは GitHub Actions + AWS OIDC 経由の直接 Lambda 呼び出しへ切り替え可能。
