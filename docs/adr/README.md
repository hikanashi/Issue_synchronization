# Architecture Decision Records (ADR)

本ディレクトリには、ユーザー要望管理・GitHub Issue同期システムの設計・構築過程で行われた主要な意思決定（ADR）を記録しています。

| ID | タイトル | ステータス | 要旨 |
| :--- | :--- | :--- | :--- |
| [ADR-0001](./0001-serverless-isolated-aws-architecture.md) | 既存AWS環境非干渉のサーバーレス独立構成 | Accepted | 既存ALB/ECS/RDS/VPCを変更せず、`infrastructure/` の別Terraform Stateによるフルサーバーレス構成（月額約\$0.2〜\$2.0）を採用 |
| [ADR-0002](./0002-cognito-hosted-ui-oauth2-pkce.md) | Cognito Hosted UI 自動リダイレクト（OAuth2 PKCE）の採用 | Accepted | 既存Cognito User Poolへ連携し、Lambda@Edgeではなくフロントエンド主導のHosted UI自動リダイレクト（方法2）を採用 |
| [ADR-0003](./0003-ghe-sync-whitelist-and-opt-in-comments.md) | GHECホワイトリスト同期・Opt-inコメント公開・S3画像プロキシ | Accepted | 非公開Issue隔離・`/public` Opt-inコメント・代理起票・GHEC非公開画像のS3自動複製を採用 |
| [ADR-0004](./0004-split-config-and-local-docker-stack.md) | 設定ファイル分割・Docker Compose分割とRustFSの採用 | Accepted | 1カテゴリ1ファイルYAML、サービス別Composeファイル、MinIOからRustFSへの置換、Mock GHECシミュレーターを採用 |
| [ADR-0005](./0005-third-party-access-restriction-options.md) | 第三者アクセス制限（CloudFront Functions IP 制限と入口分離） | Accepted | CloudFront Functions で `/*`・`/api/*` を IP 制限し、`X-Origin-Verify` で直叩きを遮断（Webhook は署名＋リポジトリ名検証で分離） |
| [ADR-0006](./0006-dedicated-s3-bucket-for-attachments.md) | 添付ファイル保管への新規専用 S3 バケット採用 | Accepted | 既存 S3/RDS への影響ゼロ・SVG/Mermaid/DynamoDBバイナリ+GitHub添付の制約を踏まえ、新規専用プライベート S3 バケットを採用 |
| [ADR-0007](./0007-nextjs-16-eslint-10.md) | Next.js 16 と ESLint 10 の採用 | Accepted | PostCSS の脆弱性対応と lint の移行方針、Node.js の要件、lint 警告と peer dependency への対応を記録 |
| [ADR-0008](./0008-containerized-tooling.md) | 開発・テスト・デプロイ用ツールのコンテナ化 | Accepted | Docker Compose にツールを集約し、ホストの言語ランタイムとデプロイ CLI を不要にする |
