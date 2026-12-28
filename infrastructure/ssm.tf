# SSM Parameter Store Standard (SecureString) を採用し、Secrets Managerの固定費($0.40/月×個数)をゼロ化
# 実運用値はデプロイ後に AWS CLI またはマネジメントコンソールから上書き登録します（ignore_changes で保護）

resource "aws_ssm_parameter" "github_app_id" {
  name        = "${local.ssm_prefix}/github_app_id"
  description = "GitHub App ID"
  type        = "SecureString"
  value       = "CHANGE_ME"

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "github_installation_id" {
  name        = "${local.ssm_prefix}/github_installation_id"
  description = "GitHub App Installation ID"
  type        = "SecureString"
  value       = "CHANGE_ME"

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "github_private_key" {
  name        = "${local.ssm_prefix}/github_private_key"
  description = "GitHub App Private Key (PEM)"
  type        = "SecureString"
  value       = "CHANGE_ME"

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "webhook_secret" {
  name        = "${local.ssm_prefix}/webhook_secret"
  description = "GitHub Webhook HMAC Secret"
  type        = "SecureString"
  value       = "CHANGE_ME"

  lifecycle {
    ignore_changes = [value]
  }
}

# CloudFront -> API Gateway 間のオリジン検証用ランダムシークレット（API Gateway直叩き遮断用）
resource "random_password" "cloudfront_origin_verify" {
  length  = 48
  special = false
}

resource "aws_ssm_parameter" "origin_verify_secret" {
  name        = "${local.ssm_prefix}/origin_verify_secret"
  description = "CloudFront X-Origin-Verify shared secret for blocking direct API Gateway /api/* access"
  type        = "SecureString"
  value       = random_password.cloudfront_origin_verify.result
}
