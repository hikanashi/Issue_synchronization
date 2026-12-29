# SSM Parameter Store Standard (SecureString) を採用し、Secrets Managerの固定費($0.40/月×個数)をゼロ化
# terraform.tfvars に GitHub App 認証情報を設定すると Terraform がそのまま実値を登録・更新します。
# 未設定時は仮値 "CHANGE_ME" で初期化され、後から tfvars に記入して terraform apply すれば反映されます。

resource "random_password" "github_webhook_secret" {
  length  = 64
  special = false
}

locals {
  raw_github_key_path      = trimspace(var.github_private_key_path)
  expanded_github_key_path = local.raw_github_key_path != "" ? pathexpand(local.raw_github_key_path) : ""
  candidate_github_key_paths = local.raw_github_key_path == "" ? [] : [
    local.expanded_github_key_path,
    "${path.module}/${local.raw_github_key_path}",
    "${path.module}/../${local.raw_github_key_path}",
  ]
  existing_github_key_paths = [
    for p in local.candidate_github_key_paths : abspath(p) if fileexists(p)
  ]
  resolved_github_private_key_path = (
    length(local.existing_github_key_paths) > 0 ? local.existing_github_key_paths[0] : ""
  )

  effective_github_app_id = (
    trimspace(var.github_app_id) != "" ? trimspace(var.github_app_id) : "CHANGE_ME"
  )
  effective_github_installation_id = (
    trimspace(var.github_installation_id) != "" ? trimspace(var.github_installation_id) : "CHANGE_ME"
  )
  effective_github_private_key = (
    trimspace(var.github_private_key) != ""
    ? var.github_private_key
    : (
      local.resolved_github_private_key_path != ""
      ? sensitive(file(local.resolved_github_private_key_path))
      : "CHANGE_ME"
    )
  )
  effective_webhook_secret = (
    trimspace(var.github_webhook_secret) != ""
    ? trimspace(var.github_webhook_secret)
    : random_password.github_webhook_secret.result
  )
}

resource "aws_ssm_parameter" "github_app_id" {
  name        = "${local.ssm_prefix}/github_app_id"
  description = "GitHub App ID"
  type        = "SecureString"
  value       = local.effective_github_app_id
}

resource "aws_ssm_parameter" "github_installation_id" {
  name        = "${local.ssm_prefix}/github_installation_id"
  description = "GitHub App Installation ID"
  type        = "SecureString"
  value       = local.effective_github_installation_id
}

resource "aws_ssm_parameter" "github_private_key" {
  name        = "${local.ssm_prefix}/github_private_key"
  description = "GitHub App Private Key (PEM)"
  type        = "SecureString"
  value       = local.effective_github_private_key
}

resource "aws_ssm_parameter" "webhook_secret" {
  name        = "${local.ssm_prefix}/webhook_secret"
  description = "GitHub Webhook HMAC Secret"
  type        = "SecureString"
  value       = local.effective_webhook_secret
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
