locals {
  name_prefix = "${var.project_name}-${var.environment}"
  ssm_prefix  = "/${var.project_name}/${var.environment}"

  create_cognito_client = var.existing_cognito_client_id == ""
  cognito_client_id = (
    local.create_cognito_client
    ? aws_cognito_user_pool_client.portal[0].id
    : var.existing_cognito_client_id
  )
  cognito_issuer_url = "https://cognito-idp.${var.aws_region}.amazonaws.com/${var.existing_cognito_user_pool_id}"
  portal_base_url    = "https://${aws_cloudfront_distribution.frontend.domain_name}"
}

# 既存のCognito User Pool自体には一切変更を加えず、Hosted UI (OAuth2 Authorization Code + PKCE) 用の専用SPAクライアントのみ追加（オプション）
resource "aws_cognito_user_pool_client" "portal" {
  count = local.create_cognito_client ? 1 : 0

  name         = "${local.name_prefix}-spa-client"
  user_pool_id = var.existing_cognito_user_pool_id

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
}
