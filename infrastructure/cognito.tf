data "aws_cognito_user_pool" "existing" {
  count        = local.create_cognito_user_pool ? 0 : 1
  user_pool_id = trimspace(var.existing_cognito_user_pool_id)
}

data "aws_cognito_user_pool_client" "existing" {
  count        = (!local.create_cognito_user_pool && trimspace(var.existing_cognito_client_id) != "") ? 1 : 0
  user_pool_id = trimspace(var.existing_cognito_user_pool_id)
  client_id    = trimspace(var.existing_cognito_client_id)
}

locals {
  name_prefix = "${trimspace(var.project_name)}-${trimspace(var.environment)}"
  ssm_prefix  = "/${trimspace(var.project_name)}/${trimspace(var.environment)}"

  create_cognito_user_pool = trimspace(var.existing_cognito_user_pool_id) == ""
  cognito_user_pool_id = (
    local.create_cognito_user_pool
    ? aws_cognito_user_pool.created[0].id
    : data.aws_cognito_user_pool.existing[0].id
  )

  detected_pool_domain = (
    local.create_cognito_user_pool
    ? ""
    : (
      data.aws_cognito_user_pool.existing[0].domain != null
      ? trimspace(data.aws_cognito_user_pool.existing[0].domain)
      : ""
    )
  )
  detected_pool_custom_domain = (
    local.create_cognito_user_pool
    ? ""
    : (
      data.aws_cognito_user_pool.existing[0].custom_domain != null
      ? trimspace(data.aws_cognito_user_pool.existing[0].custom_domain)
      : ""
    )
  )
  explicit_cognito_domain_raw = trimsuffix(trimspace(var.existing_cognito_domain), "/")
  explicit_cognito_domain = (
    local.explicit_cognito_domain_raw == ""
    ? ""
    : (
      startswith(local.explicit_cognito_domain_raw, "https://") || startswith(local.explicit_cognito_domain_raw, "http://")
      ? local.explicit_cognito_domain_raw
      : "https://${local.explicit_cognito_domain_raw}"
    )
  )

  auto_generated_domain_prefix = replace(
    "${local.name_prefix}-${substr(sha256(data.aws_caller_identity.current.account_id), 0, 8)}",
    "/aws|amazon|cognito/",
    "p"
  )
  effective_cognito_domain_prefix = (
    trimspace(var.create_cognito_domain_prefix) != ""
    ? trimspace(var.create_cognito_domain_prefix)
    : (local.create_cognito_user_pool ? local.auto_generated_domain_prefix : "")
  )
  create_cognito_domain = local.effective_cognito_domain_prefix != ""

  resolved_cognito_domain = (
    local.explicit_cognito_domain != ""
    ? local.explicit_cognito_domain
    : (
      local.create_cognito_domain
      ? "https://${aws_cognito_user_pool_domain.portal[0].domain}.auth.${var.aws_region}.amazoncognito.com"
      : (
        local.detected_pool_custom_domain != ""
        ? "https://${trimsuffix(replace(local.detected_pool_custom_domain, "https://", ""), "/")}"
        : (
          local.detected_pool_domain != ""
          ? "https://${local.detected_pool_domain}.auth.${var.aws_region}.amazoncognito.com"
          : ""
        )
      )
    )
  )

  create_cognito_client = trimspace(var.existing_cognito_client_id) == ""
  cognito_client_id = (
    local.create_cognito_client
    ? aws_cognito_user_pool_client.portal[0].id
    : trimspace(var.existing_cognito_client_id)
  )
  cognito_issuer_url = "https://cognito-idp.${var.aws_region}.amazonaws.com/${local.cognito_user_pool_id}"
  portal_base_url    = "https://${aws_cloudfront_distribution.frontend.domain_name}"
}

# existing_cognito_user_pool_id が空文字の場合のみ、本システム専用の Cognito User Pool を新規作成
resource "aws_cognito_user_pool" "created" {
  count = local.create_cognito_user_pool ? 1 : 0

  name                     = "${local.name_prefix}-users"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  admin_create_user_config {
    allow_admin_create_user_only = !var.cognito_allow_self_signup
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_numbers                  = true
    require_symbols                  = false
    require_uppercase                = true
    temporary_password_validity_days = 7
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

# 新規 User Pool 作成時、または既存 User Pool に Hosted UI ドメイン未設定かつ create_cognito_domain_prefix 指定時のみ追加
resource "aws_cognito_user_pool_domain" "portal" {
  count        = local.create_cognito_domain ? 1 : 0
  domain       = local.effective_cognito_domain_prefix
  user_pool_id = local.cognito_user_pool_id

  lifecycle {
    precondition {
      condition = (
        (
          local.detected_pool_domain == "" &&
          local.detected_pool_custom_domain == ""
        ) ||
        (
          local.detected_pool_domain != "" &&
          local.detected_pool_domain == local.effective_cognito_domain_prefix
        )
      )
      error_message = "指定された Cognito User Pool には別の Hosted UI ドメインが設定されています。Terraform 管理中のプレフィックスは変更せず、設定済みの値を維持してください。"
    }
  }
}

# 既存のCognito User Pool自体には一切変更を加えず、Hosted UI (OAuth2 Authorization Code + PKCE) 用の専用SPAクライアントのみ追加（オプション）
resource "aws_cognito_user_pool_client" "portal" {
  count = local.create_cognito_client ? 1 : 0

  name         = "${local.name_prefix}-spa-client"
  user_pool_id = local.cognito_user_pool_id

  generate_secret = false

  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = var.cognito_identity_providers

  callback_urls = concat(
    ["${local.portal_base_url}/auth/callback/"],
    var.cognito_additional_callback_urls,
  )
  logout_urls = concat(
    ["${local.portal_base_url}/"],
    var.cognito_additional_logout_urls,
  )

  explicit_auth_flows = [
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]

  prevent_user_existence_errors = "ENABLED"
  access_token_validity         = 60
  id_token_validity             = 60
  refresh_token_validity        = 30

  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }

  depends_on = [terraform_data.preflight_checks]
}
