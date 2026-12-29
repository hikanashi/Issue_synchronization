# ---------------------------------------------------------------------------
# Terraform 一括自動化（事前設定チェック / Lambdaビルド / GHEC設定 / フロントエンド配信）
# 追加プロバイダは不要（Terraform 1.6+ 標準の terraform_data のみ使用）
# ---------------------------------------------------------------------------

locals {
  has_github_private_key_input = local.raw_github_key_path != "" || trimspace(var.github_private_key) != ""
  has_any_github_app_input     = trimspace(var.github_app_id) != "" || trimspace(var.github_installation_id) != "" || local.has_github_private_key_input
  has_all_github_app_input     = trimspace(var.github_app_id) != "" && trimspace(var.github_installation_id) != "" && local.has_github_private_key_input

  backend_app_files = [
    for f in sort(fileset("${path.module}/../backend/app", "**")) : f
    if !can(regex("(__pycache__|\\.pyc$)", f))
  ]
  portal_config_files = sort(fileset("${path.module}/../config", "**"))

  lambda_source_hash = sha256(join("", concat(
    [for f in local.backend_app_files : "${f}:${filesha256("${path.module}/../backend/app/${f}")}"],
    [for f in local.portal_config_files : "${f}:${filesha256("${path.module}/../config/${f}")}"],
    [
      "backend/requirements.txt:${filesha256("${path.module}/../backend/requirements.txt")}",
      "backend/Dockerfile.tools:${filesha256("${path.module}/../backend/Dockerfile.tools")}",
      "mock_ghe/requirements.txt:${filesha256("${path.module}/../mock_ghe/requirements.txt")}",
      "scripts/build_lambda_package.sh:${filesha256("${path.module}/../scripts/build_lambda_package.sh")}",
    ],
  )))
  auto_lambda_zip_path = abspath("${path.module}/build/lambda-${substr(local.lambda_source_hash, 0, 12)}.zip")

  portal_config_hash = sha256(join("", [
    for f in local.portal_config_files : "${f}:${filesha256("${path.module}/../config/${f}")}"
  ]))

  frontend_src_files  = sort(fileset("${path.module}/../frontend/src", "**"))
  frontend_lock_files = sort(fileset("${path.module}/../frontend", "package-lock.json"))
  frontend_source_hash = sha256(join("", concat(
    [for f in local.frontend_src_files : "frontend/src/${f}:${filesha256("${path.module}/../frontend/src/${f}")}"],
    [for f in local.frontend_lock_files : "frontend/${f}:${filesha256("${path.module}/../frontend/${f}")}"],
    [
      "frontend/package.json:${filesha256("${path.module}/../frontend/package.json")}",
      "backend/Dockerfile.tools:${filesha256("${path.module}/../backend/Dockerfile.tools")}",
      "mock_ghe/requirements.txt:${filesha256("${path.module}/../mock_ghe/requirements.txt")}",
      "frontend/next.config.ts:${filesha256("${path.module}/../frontend/next.config.ts")}",
      "frontend/tailwind.config.ts:${filesha256("${path.module}/../frontend/tailwind.config.ts")}",
      "frontend/postcss.config.js:${filesha256("${path.module}/../frontend/postcss.config.js")}",
      "frontend/tsconfig.json:${filesha256("${path.module}/../frontend/tsconfig.json")}",
      "scripts/deploy_frontend.sh:${filesha256("${path.module}/../scripts/deploy_frontend.sh")}",
      "scripts/prune_frontend_assets.py:${filesha256("${path.module}/../scripts/prune_frontend_assets.py")}",
    ],
  )))

  github_webhook_endpoint = "${aws_apigatewayv2_api.http_api.api_endpoint}/webhooks/github"
}

# 1. 事前設定の存在・整合性チェック（terraform plan 時点で即座に検知）
resource "terraform_data" "preflight_checks" {
  lifecycle {
    precondition {
      condition     = local.resolved_cognito_domain != ""
      error_message = "指定された Cognito User Pool に Hosted UI ドメインが設定されていません。existing_cognito_domain を指定するか、新規ドメインを作成する場合は create_cognito_domain_prefix を設定してください（事前確認: ./scripts/preflight_check.sh）。"
    }

    precondition {
      condition     = !(local.create_cognito_user_pool && !local.create_cognito_client)
      error_message = "Cognito User Pool を新規作成する場合 (existing_cognito_user_pool_id = \"\")、existing_cognito_client_id は空文字 (\"\") にしてください。"
    }

    precondition {
      condition = (
        (local.create_cognito_user_pool || local.create_cognito_client)
        ? true
        : (
          data.aws_cognito_user_pool_client.existing[0].allowed_oauth_flows_user_pool_client == true &&
          contains(tolist(data.aws_cognito_user_pool_client.existing[0].allowed_oauth_flows), "code")
        )
      )
      error_message = "existing_cognito_client_id の既存 App Client で OAuth2 Authorization code grant が有効になっていません。既存設定を変更せず利用するには existing_cognito_client_id = \"\" にして専用 SPA クライアントを自動作成してください。"
    }

    precondition {
      condition = (
        (local.create_cognito_user_pool || local.create_cognito_client)
        ? true
        : (
          (
            data.aws_cognito_user_pool_client.existing[0].client_secret != null
            ? trimspace(data.aws_cognito_user_pool_client.existing[0].client_secret)
            : ""
          ) == ""
        )
      )
      error_message = "existing_cognito_client_id の既存 App Client には ClientSecret が設定されています。SPA (Authorization Code + PKCE) には Secret なしのパブリッククライアントが必要なため、existing_cognito_client_id = \"\" にして専用 SPA クライアントを自動作成してください。"
    }

    precondition {
      condition     = local.raw_github_key_path == "" || local.resolved_github_private_key_path != ""
      error_message = "github_private_key_path で指定された秘密鍵 (.pem) ファイルが見つかりません。パスを確認してください。"
    }

    precondition {
      condition     = !local.has_any_github_app_input || local.has_all_github_app_input
      error_message = "GitHub App 連携情報（github_app_id / github_installation_id / github_private_key_path）の一部のみが設定されています。3つすべてを設定するか、すべて空欄にしてください（Installation ID が不明な場合は ./scripts/preflight_check.sh で自動取得できます）。"
    }

    precondition {
      condition     = local.has_all_github_app_input || var.allow_unconfigured_github_parameters
      error_message = "GitHub App 情報が未設定のままでは SSM の既存認証情報を上書きする可能性があります。新規の未設定パラメーターを作成する場合のみ、初回 apply で -var='allow_unconfigured_github_parameters=true' を指定してください。"
    }
  }
}

# 2. Lambda デプロイパッケージ (ARM64 / Python 3.12) の自動ビルド
resource "terraform_data" "lambda_build" {
  count = var.auto_build_lambda ? 1 : 0

  triggers_replace = [
    local.lambda_source_hash,
    fileexists(local.auto_lambda_zip_path) ? "present" : "missing",
  ]

  provisioner "local-exec" {
    command = "bash \"${abspath("${path.module}/../scripts/build_lambda_package.sh")}\" \"${local.auto_lambda_zip_path}\""
  }

  depends_on = [terraform_data.preflight_checks]
}

# 3. GHEC リポジトリラベル同期 & GitHub App Webhook URL / Secret 自動設定
resource "terraform_data" "github_setup" {
  count = var.auto_configure_github ? 1 : 0

  triggers_replace = [
    local.portal_config_hash,
    trimspace(var.github_api_base_url),
    trimspace(var.github_repo_owner),
    trimspace(var.github_repo_name),
    trimspace(var.github_app_id),
    trimspace(var.github_installation_id),
    local.resolved_github_private_key_path != "" ? filesha256(local.resolved_github_private_key_path) : sha256(var.github_private_key),
    sha256(local.effective_webhook_secret),
    sha256(var.github_token),
    local.github_webhook_endpoint,
  ]

  provisioner "local-exec" {
    command = "python3 \"${abspath("${path.module}/../scripts/configure_github.py")}\""
    environment = {
      GITHUB_API_BASE_URL     = trimspace(var.github_api_base_url)
      GITHUB_REPO_OWNER       = trimspace(var.github_repo_owner)
      GITHUB_REPO_NAME        = trimspace(var.github_repo_name)
      GITHUB_APP_ID           = trimspace(var.github_app_id)
      GITHUB_INSTALLATION_ID  = trimspace(var.github_installation_id)
      GITHUB_PRIVATE_KEY_PATH = local.resolved_github_private_key_path
      GITHUB_PRIVATE_KEY      = var.github_private_key
      GITHUB_TOKEN            = var.github_token
      WEBHOOK_URL             = local.github_webhook_endpoint
      WEBHOOK_SECRET          = local.effective_webhook_secret
    }
  }

  depends_on = [
    terraform_data.preflight_checks,
    aws_apigatewayv2_stage.default,
    aws_apigatewayv2_route.github_webhook,
    aws_lambda_permission.apigw_invoke,
    aws_ssm_parameter.webhook_secret,
  ]
}

# 4. Next.js フロントエンドの静的ビルド・S3 同期・CloudFront キャッシュ無効化
resource "terraform_data" "frontend_deploy" {
  count = var.auto_deploy_frontend ? 1 : 0

  triggers_replace = [
    local.frontend_source_hash,
    local.portal_base_url,
    local.resolved_cognito_domain,
    local.cognito_client_id,
    aws_s3_bucket.frontend.bucket,
    aws_cloudfront_distribution.frontend.id,
    var.aws_region,
  ]

  provisioner "local-exec" {
    command = "bash \"${abspath("${path.module}/../scripts/deploy_frontend.sh")}\""
    environment = {
      NEXT_PUBLIC_API_BASE_URL      = local.portal_base_url
      NEXT_PUBLIC_COGNITO_DOMAIN    = local.resolved_cognito_domain
      NEXT_PUBLIC_COGNITO_CLIENT_ID = local.cognito_client_id
      FRONTEND_S3_BUCKET            = aws_s3_bucket.frontend.bucket
      CLOUDFRONT_DISTRIBUTION_ID    = aws_cloudfront_distribution.frontend.id
      AWS_REGION                    = var.aws_region
    }
  }

  depends_on = [
    terraform_data.preflight_checks,
    aws_s3_bucket_policy.frontend,
    aws_cloudfront_distribution.frontend,
    aws_apigatewayv2_stage.default,
  ]
}
