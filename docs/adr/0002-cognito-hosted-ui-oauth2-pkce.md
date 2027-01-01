# ADR-0002: Cognito Hosted UI 自動リダイレクト（OAuth2 PKCE）の採用

- **ステータス**: Accepted
- **決定日**: 2026-12-29

## コンテキスト

既存環境では Amazon Cognito User Pool を構築済みであり、ALB の認証アクションによって未認証リクエストを Cognito へ誘導している。ユーザー向け要望ポータルでは既存と同じ ID / パスワードを利用できるようにしたいが、CloudFront 標準機能には ALB と同等の組み込み Cognito 認証アクションが存在しない。

## 決定内容

既存 Cognito User Pool のみを利用（新規または既存の SPA 用 App Client を連携）し、**方法2：フロントエンドから Cognito Hosted UI への自動リダイレクト（OAuth2 Authorization Code Flow + PKCE `S256`）**を採用する。

- 未認証でポータルへアクセスした場合、フロントエンド（`AuthGate.tsx`）が自動的に既存 Cognito の `/oauth2/authorize` へリダイレクトする。
- コールバックルート `/auth/callback/` で CSRF `state` を検証し、`code` + `code_verifier` を `/oauth2/token` へ送信して ID / Access / Refresh Token を取得する。
- 外部 SDK のバンドル肥大化を避けるため、ブラウザ標準の Web Crypto API で PKCE を実装する。
- すべてのユーザー向け API（`/api/*`）は引き続き **API Gateway HTTP API の Cognito JWT Authorizer** で厳格に保護する。
- オフラインのローカル Docker Compose 環境では `NEXT_PUBLIC_DEV_AUTH=true` により簡易開発ログインへ切り替え可能とする。

## 検討した代替案

1. **方法1：CloudFront + Lambda@Edge によるエッジ認証（`cloudfront-authorization-at-edge` パターン）**
   - 利点: 未認証ユーザーに静的ファイル（HTML / JS）自体を一切返さない（ALB と完全同等）。
   - 懸念・見送り理由: Lambda@Edge は `us-east-1` 配置が必須で、環境変数が使えず設定ファイルのビルド時同梱が必要になり、Terraform 構成・運用複雑度と削除時の伝播待ち負荷が高いため不採用。
2. **自前ログインフォーム（`USER_PASSWORD_AUTH`）**
   - 利点: リダイレクトやコールバックルートが不要。
   - 懸念・見送り理由: 既存システムと異なるログイン UI になり、MFA や将来の外部 IdP（Entra ID 等）連携・Hosted UI のセキュリティ保護機能を活用できないため不採用。

## 影響・結果

- ユーザー体験は既存環境と同じ Cognito Hosted UI によるログインとなり、MFA や IdP 連携にもそのまま対応できる。
- `us-east-1` への Lambda@Edge デプロイや追加コストが不要となり、Terraform とフロントエンドの運用がシンプルになる。
- 静的ファイル（Next.js の JS/HTML バンドル）自体は認証前にも配信可能だが、ユーザーデータ・API レスポンス・添付ファイルは JWT Authorizer および S3 署名付き URL で完全に保護される。
- `output: "export"` + `trailingSlash: true` の Next.js 構成のため、Terraform の `callback_urls` とフロントエンドの `redirect_uri` は双方とも末尾スラッシュ付き `/auth/callback/` で完全一致させる。
