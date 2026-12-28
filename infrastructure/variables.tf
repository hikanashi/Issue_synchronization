variable "project_name" {
  description = "リソース名のプレフィックス（既存環境のリソース名と衝突しない固有名称）"
  type        = string
  default     = "issue-sync-portal"
}

variable "environment" {
  description = "環境識別子 (staging / prod)"
  type        = string
  default     = "prod"
}

variable "aws_region" {
  description = "デプロイ先AWSリージョン"
  type        = string
  default     = "ap-northeast-1"
}

variable "existing_cognito_user_pool_id" {
  description = "既存環境で構築済みの Amazon Cognito User Pool ID (例: ap-northeast-1_XXXXXXXXX)"
  type        = string
}

variable "existing_cognito_client_id" {
  description = "既存のCognito App Client IDをそのまま流用する場合に指定。空文字の場合は既存User Poolに本ポータル専用App Clientのみ1つ追加します。"
  type        = string
  default     = ""
}

variable "existing_cognito_domain" {
  description = "既存Cognito Hosted UIドメインURL (例: https://your-domain.auth.ap-northeast-1.amazoncognito.com)"
  type        = string
}

variable "cognito_identity_providers" {
  description = "ポータル用App Clientで許可するIdentity Provider名一覧（外部IdP連携時は追加指定）"
  type        = list(string)
  default     = ["COGNITO"]
}

variable "cognito_additional_callback_urls" {
  description = "CloudFront標準URL (/auth/callback/) 以外に追加許可するOAuth2コールバックURL（カスタムドメインや検証環境用）"
  type        = list(string)
  default     = []
}

variable "cognito_additional_logout_urls" {
  description = "CloudFront標準URL (/) 以外に追加許可するログアウト後リダイレクトURL"
  type        = list(string)
  default     = []
}

variable "github_api_base_url" {
  description = "GitHub Enterprise Cloud APIベースURL（通常 https://api.github.com、Data Residency利用時は https://api.<subdomain>.ghe.com）"
  type        = string
  default     = "https://api.github.com"
}

variable "github_repo_owner" {
  description = "連携先GHECリポジトリのOrganization名（オーナー名）"
  type        = string
}

variable "github_repo_name" {
  description = "連携先GHECリポジトリ名"
  type        = string
}

variable "lambda_package_path" {
  description = "scripts/build_lambda_package.sh で生成したLambdaデプロイZIPのパス"
  type        = string
  default     = "./build/lambda.zip"
}

variable "enable_dynamodb_pitr" {
  description = "DynamoDBのポイントインタイムリカバリ(PITR)を有効化するか（コスト最小化のためデフォルトfalse）"
  type        = bool
  default     = false
}

variable "log_retention_days" {
  description = "CloudWatch Logs保持日数（ログ保管コスト抑制のため短めに設定）"
  type        = number
  default     = 14
}

variable "allowed_cidrs" {
  description = "CloudFront Functions で許可する顧客送信元 IP / CIDR リスト（例: [\"203.0.113.10/32\"]）。空配列の場合はIP制限無効（初期疎通確認用）、1件以上指定すると許可外IPを 403 Forbidden で即時遮断します。"
  type        = list(string)
  default     = []
}
