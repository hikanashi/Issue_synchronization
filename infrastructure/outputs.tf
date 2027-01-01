output "portal_url" {
  description = "ユーザー向け要望ポータルURL (CloudFront)"
  value       = local.portal_base_url
}

output "api_base_url" {
  description = "ユーザー向けAPIベースURL（CloudFront同一オリジン経由で /api/* をルーティング・IP制限対象）"
  value       = local.portal_base_url
}

output "github_webhook_url" {
  description = "GitHub Appに設定するWebhook受信URL"
  value       = local.github_webhook_endpoint
}

output "cognito_user_pool_id" {
  description = "連携または新規作成された Amazon Cognito User Pool ID"
  value       = local.cognito_user_pool_id
}

output "cognito_user_pool_created" {
  description = "Terraform が Cognito User Pool を新規作成したかどうか"
  value       = local.create_cognito_user_pool
}

output "cognito_client_id" {
  description = "フロントエンドの NEXT_PUBLIC_COGNITO_CLIENT_ID に設定する App Client ID"
  value       = local.cognito_client_id
}

output "cognito_hosted_ui_domain" {
  description = "フロントエンドの NEXT_PUBLIC_COGNITO_DOMAIN に設定する Hosted UI ドメインURL（自動解決結果）"
  value       = local.resolved_cognito_domain
}

output "cognito_callback_url" {
  description = "Cognito App Client に登録される OAuth2 コールバックURL"
  value       = "${local.portal_base_url}/auth/callback/"
}

output "frontend_s3_bucket" {
  description = "Next.js ビルド成果物 (frontend/out/) の同期先S3バケット名"
  value       = aws_s3_bucket.frontend.bucket
}

output "cloudfront_distribution_id" {
  description = "デプロイ時のキャッシュ無効化用 CloudFront Distribution ID"
  value       = aws_cloudfront_distribution.frontend.id
}

output "ssm_parameter_names" {
  description = "GitHub App認証情報を登録するSSMパラメータ名一覧"
  value = {
    github_app_id          = aws_ssm_parameter.github_app_id.name
    github_installation_id = aws_ssm_parameter.github_installation_id.name
    github_private_key     = aws_ssm_parameter.github_private_key.name
    webhook_secret         = aws_ssm_parameter.webhook_secret.name
  }
}

output "automation_enabled" {
  description = "terraform apply で有効化されている自動処理の一覧"
  value = {
    auto_build_lambda     = var.auto_build_lambda
    auto_configure_github = var.auto_configure_github
    auto_deploy_frontend  = var.auto_deploy_frontend
  }
}
