# ADR-0001: 既存AWS環境非干渉のサーバーレス独立構成

- **ステータス**: Accepted
- **決定日**: 2026-12-29

## コンテキスト

開発チームは既に AWS 上で ECS Fargate（Next.js + FastAPI）および RDS PostgreSQL・ALB・Cognito を Terraform 管理下で運用している。新規にユーザー要望管理・GitHub Enterprise Cloud（GHEC）Issue 同期システムを構築するにあたり、以下の制約・要求がある。

- 既存環境（ALB / ECS / RDS / VPC）に影響を与えないこと
- AWS の運用コストを極力増やさないこと
- 開発チームが習熟している Next.js / FastAPI / Terraform で保守できること
- GHEC はクラウド版（GitHub Enterprise Cloud）であり、AWS からインターネット経由で API 通信・Webhook 受信が可能であること

## 決定内容

既存環境とは完全に独立した Terraform State（`infrastructure/`）で、常時稼働リソースを持たない**フルサーバーレス構成**を採用する。

- フロントエンド: **CloudFront + S3**（Next.js Static Export）
- API / Webhook: **API Gateway (HTTP API) + AWS Lambda (ARM64 / Python 3.12 / FastAPI + Mangum)**
- データストア: **Amazon DynamoDB**（オンデマンド課金 `PAY_PER_REQUEST`、3テーブル構成）
- 添付ストレージ: **Amazon S3**（完全非公開バケット＋署名付き URL）
- シークレット管理: **SSM Parameter Store**（Standard / `SecureString`）
- Lambda は VPC 外で実行し、NAT Gateway を不要にする

## 検討した代替案

1. **既存 ECS Fargate / RDS への相乗り**: 待機コストは増えにくいが、既存 VPC / ALB / DB スキーマ / Terraform State への変更や障害波及リスクが高く「既存環境に影響を与えない」要求に反するため見送り。
2. **REST API Gateway + Secrets Manager 構成**: HTTP API + SSM Parameter Store に比べて固定費・単価が高く（Secrets Manager は 1 シークレット \$0.40/月、REST API は HTTP API の約 3 倍）、コスト極小化方針に反するため見送り。

## 影響・結果

- 待機コストはほぼゼロ（小〜中規模利用で **月額 約\$0.2〜\$2.0**）に抑えられる。
- 既存 ALB / ECS / RDS の停止・再起動・マイグレーションは一切発生しない。
- 一方で、DynamoDB 採用により複雑なリレーショナル集計や全文検索には制約があるため、単一ユーザー規模の要望一覧・フィルタリングに特化したデータモデルとする。
- Terraform State は `infrastructure/versions.tf` の `backend "s3"` で既存システムと必ず別キーに分離する運用とする。
