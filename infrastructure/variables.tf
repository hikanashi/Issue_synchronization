variable "project_name" {
  description = "新規作成するAWSリソース名の先頭に付ける識別用プレフィックス（既存環境と衝突しなければデフォルトのままでOK）"
  type        = string
  default     = "issue-sync-portal"

  validation {
    condition     = can(regex("^[a-z0-9-]+$", trimspace(var.project_name)))
    error_message = "project_name は半角英小文字・数字・ハイフンのみで指定してください。"
  }
}

variable "environment" {
  description = "環境識別子 (staging / prod など)"
  type        = string
  default     = "prod"

  validation {
    condition     = can(regex("^[a-z0-9-]+$", trimspace(var.environment)))
    error_message = "environment は半角英小文字・数字・ハイフンのみで指定してください。"
  }
}

variable "aws_region" {
  description = "デプロイ先AWSリージョン（東京リージョンは ap-northeast-1）"
  type        = string
  default     = "ap-northeast-1"
}

variable "existing_cognito_user_pool_id" {
  description = "既存の Amazon Cognito User Pool ID (例: ap-northeast-1_AbCdEf123)。空文字 (\"\") の場合は本システム専用の Cognito User Pool と Hosted UI ドメインを新規作成します。"
  type        = string
  default     = ""

  validation {
    condition     = trimspace(var.existing_cognito_user_pool_id) != "ap-northeast-1_XXXXXXXXX"
    error_message = "existing_cognito_user_pool_id がサンプル値のままです。既存プールを使う場合は実 ID、新規作成する場合は空文字 (\"\") を設定してください。"
  }
}

variable "existing_cognito_client_id" {
  description = "既存のCognito App Client IDをそのまま流用する場合に指定。空文字の場合は既存User Poolに本ポータル専用SPA App Clientのみ1つ追加します。"
  type        = string
  default     = ""
}

variable "existing_cognito_domain" {
  description = "既存Cognito Hosted UIドメインURL。空文字（推奨）の場合は existing_cognito_user_pool_id から設定済みドメインを自動検出します。"
  type        = string
  default     = ""

  validation {
    condition     = trimspace(var.existing_cognito_domain) != "https://your-domain.auth.ap-northeast-1.amazoncognito.com"
    error_message = "existing_cognito_domain がサンプル値のままです。自動検出させる場合は空文字 (\"\") にしてください。"
  }
}

variable "create_cognito_domain_prefix" {
  description = "Hosted UIドメインのプレフィックス（半角英小文字・数字・ハイフン、予約語 aws/amazon/cognito 不可）。既存 User Pool にドメイン設定済みの場合は空文字にしてください。新規 User Pool 作成時に空文字の場合は自動生成します。"
  type        = string
  default     = ""

  validation {
    condition = (
      trimspace(var.create_cognito_domain_prefix) == "" ||
      (
        can(regex("^[a-z0-9-]+$", trimspace(var.create_cognito_domain_prefix))) &&
        !can(regex("(aws|amazon|cognito)", trimspace(var.create_cognito_domain_prefix)))
      )
    )
    error_message = "create_cognito_domain_prefix は空文字、または予約語 (aws/amazon/cognito) を含まない半角英小文字・数字・ハイフンのみで指定してください。"
  }
}

variable "cognito_allow_self_signup" {
  description = "新規 Cognito User Pool 作成時 (existing_cognito_user_pool_id = \"\") にログイン画面での自己サインアップを許可するか（デフォルト false: 管理者が作成したユーザーのみログイン可能）"
  type        = bool
  default     = false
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

  validation {
    condition     = trimspace(var.github_repo_owner) != "" && trimspace(var.github_repo_owner) != "your-enterprise-org"
    error_message = "github_repo_owner に実際の Organization 名（オーナー名）を設定してください。"
  }
}

variable "github_repo_name" {
  description = "連携先GHECリポジトリ名"
  type        = string

  validation {
    condition     = trimspace(var.github_repo_name) != "" && trimspace(var.github_repo_name) != "your-system-repository"
    error_message = "github_repo_name に実際の GHEC リポジトリ名を設定してください。"
  }
}

variable "github_app_id" {
  description = "GitHub App ID（指定するとSSM登録・Webhook URL/Secret更新・ラベル同期をTerraformから自動実行）"
  type        = string
  default     = ""
}

variable "github_installation_id" {
  description = "対象リポジトリへInstall後のGitHub App Installation ID（不明な場合は ./scripts/preflight_check.sh で自動確認可能）"
  type        = string
  default     = ""
}

variable "github_private_key_path" {
  description = "GitHub Appの秘密鍵 (.pem) ファイルパス（絶対パス・~・リポジトリルート相対・infrastructure相対に対応）"
  type        = string
  default     = ""
}

variable "github_private_key" {
  description = "GitHub Appの秘密鍵 (PEM本文)。CI/CD等でファイルパスではなく直接渡す場合のみ使用（通常は github_private_key_path を使用）"
  type        = string
  sensitive   = true
  default     = ""
}

variable "github_webhook_secret" {
  description = "GitHub Webhook署名検証用シークレット。空文字（推奨）の場合はTerraformが64文字のランダム値を自動生成し、SSMとGitHub App双方へ反映します。"
  type        = string
  sensitive   = true
  default     = ""
}

variable "allow_unconfigured_github_parameters" {
  description = "GitHub App 情報が未設定の初回 apply で、未設定の SSM パラメーターを作成することを明示的に許可する"
  type        = bool
  default     = false
}

variable "github_token" {
  description = "任意: GitHub App認証情報を使わずラベル同期のみPATで実行する場合に指定（通常は空文字でOK）"
  type        = string
  sensitive   = true
  default     = ""
}

variable "lambda_package_path" {
  description = "auto_build_lambda = false 時に使用する手動ビルド済みLambda ZIPのパス"
  type        = string
  default     = "./build/lambda.zip"
}

variable "auto_build_lambda" {
  description = "terraform apply 時に scripts/build_lambda_package.sh を自動実行してLambda ZIPをビルドするか"
  type        = bool
  default     = true
}

variable "auto_configure_github" {
  description = "terraform apply 時に scripts/configure_github.py を自動実行してGHECラベル同期とGitHub App Webhook設定を行うか"
  type        = bool
  default     = true
}

variable "auto_deploy_frontend" {
  description = "terraform apply 時に scripts/deploy_frontend.sh を自動実行してNext.jsビルド・S3同期・CloudFrontキャッシュ無効化を行うか"
  type        = bool
  default     = true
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
  description = "CloudFront Functions で許可するユーザー送信元 IP / CIDR リスト（例: [\"203.0.113.10/32\"]）。空配列の場合はIP制限無効（初期疎通確認用）、1件以上指定すると許可外IPを 403 Forbidden で即時遮断します。"
  type        = list(string)
  default     = []
}
