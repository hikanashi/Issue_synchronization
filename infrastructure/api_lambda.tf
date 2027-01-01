# ---------------------------------------------------------------------------
# IAM Role & Least-Privilege Policy for FastAPI Lambda
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda_exec" {
  name               = "${local.name_prefix}-lambda-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "lambda_permissions" {
  statement {
    sid = "CloudWatchLogs"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }

  statement {
    sid = "DynamoDBAccess"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
      "dynamodb:Scan",
    ]
    resources = [
      aws_dynamodb_table.requests.arn,
      "${aws_dynamodb_table.requests.arn}/index/*",
      aws_dynamodb_table.comments.arn,
      "${aws_dynamodb_table.comments.arn}/index/*",
      aws_dynamodb_table.milestones.arn,
    ]
  }

  statement {
    sid = "S3AttachmentsAccess"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = ["${aws_s3_bucket.attachments.arn}/*"]
  }

  statement {
    sid = "SSMReadSecrets"
    actions = [
      "ssm:GetParameter",
    ]
    resources = [
      aws_ssm_parameter.github_app_id.arn,
      aws_ssm_parameter.github_installation_id.arn,
      aws_ssm_parameter.github_private_key.arn,
      aws_ssm_parameter.webhook_secret.arn,
      aws_ssm_parameter.origin_verify_secret.arn,
    ]
  }
}

resource "aws_iam_role_policy" "lambda_permissions" {
  name   = "${local.name_prefix}-lambda-policy"
  role   = aws_iam_role.lambda_exec.id
  policy = data.aws_iam_policy_document.lambda_permissions.json
}

# ---------------------------------------------------------------------------
# AWS Lambda (ARM64 Graviton2 / Python 3.12 / VPC外実行で既存ネットワーク非干渉・NAT費用ゼロ)
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.name_prefix}-api"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "api" {
  function_name    = "${local.name_prefix}-api"
  role             = aws_iam_role.lambda_exec.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "app.main.handler"
  filename         = var.auto_build_lambda ? local.auto_lambda_zip_path : var.lambda_package_path
  source_code_hash = var.auto_build_lambda ? null : (fileexists(var.lambda_package_path) ? filebase64sha256(var.lambda_package_path) : null)
  memory_size      = 256
  timeout          = 30

  environment {
    variables = {
      ENV                              = var.environment
      CATEGORIES_CONFIG_PATH           = "/var/task/config"
      DDB_REQUESTS_TABLE               = aws_dynamodb_table.requests.name
      DDB_COMMENTS_TABLE               = aws_dynamodb_table.comments.name
      DDB_MILESTONES_TABLE             = aws_dynamodb_table.milestones.name
      S3_ATTACHMENTS_BUCKET            = aws_s3_bucket.attachments.bucket
      GITHUB_API_BASE_URL              = var.github_api_base_url
      GITHUB_REPO_OWNER                = var.github_repo_owner
      GITHUB_REPO_NAME                 = var.github_repo_name
      SSM_GITHUB_APP_ID_PARAM          = aws_ssm_parameter.github_app_id.name
      SSM_GITHUB_INSTALLATION_ID_PARAM = aws_ssm_parameter.github_installation_id.name
      SSM_GITHUB_PRIVATE_KEY_PARAM     = aws_ssm_parameter.github_private_key.name
      SSM_WEBHOOK_SECRET_PARAM         = aws_ssm_parameter.webhook_secret.name
      SSM_ORIGIN_VERIFY_PARAM          = aws_ssm_parameter.origin_verify_secret.name
      SSM_CONFIG_VERSION               = sha256("${aws_ssm_parameter.github_app_id.version}:${aws_ssm_parameter.github_installation_id.version}:${aws_ssm_parameter.github_private_key.version}:${aws_ssm_parameter.webhook_secret.version}")
      PORTAL_BASE_URL                  = local.portal_base_url
      CORS_ALLOW_ORIGINS               = local.portal_base_url
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.lambda,
    terraform_data.preflight_checks,
    terraform_data.lambda_build,
  ]
}

# ---------------------------------------------------------------------------
# Amazon API Gateway HTTP API (REST API比で約70%低コスト + 既存Cognito JWT Authorizer内蔵)
# ---------------------------------------------------------------------------
# /api/* は CloudFront 経由の同一オリジン配信になるため CORS 設定は不要（かつ CloudFront との依存循環を回避）
resource "aws_apigatewayv2_api" "http_api" {
  name          = "${local.name_prefix}-http-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http_api.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_apigatewayv2_authorizer" "cognito_jwt" {
  api_id           = aws_apigatewayv2_api.http_api.id
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  name             = "${local.name_prefix}-cognito-jwt"

  jwt_configuration {
    audience = [local.cognito_client_id]
    issuer   = local.cognito_issuer_url
  }
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.http_api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

# ユーザー向けAPIルート（既存Cognito JWT Authorizerを強制）
resource "aws_apigatewayv2_route" "customer_get" {
  api_id             = aws_apigatewayv2_api.http_api.id
  route_key          = "GET /api/{proxy+}"
  target             = "integrations/${aws_apigatewayv2_integration.lambda.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito_jwt.id
}

resource "aws_apigatewayv2_route" "customer_post" {
  api_id             = aws_apigatewayv2_api.http_api.id
  route_key          = "POST /api/{proxy+}"
  target             = "integrations/${aws_apigatewayv2_integration.lambda.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito_jwt.id
}

# GitHub Enterprise Cloud Webhookルート（FastAPI内でHMAC-SHA256署名を強制検証）
resource "aws_apigatewayv2_route" "github_webhook" {
  api_id             = aws_apigatewayv2_api.http_api.id
  route_key          = "POST /webhooks/github"
  target             = "integrations/${aws_apigatewayv2_integration.lambda.id}"
  authorization_type = "NONE"
}

resource "aws_lambda_permission" "apigw_invoke" {
  statement_id  = "AllowExecutionFromAPIGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http_api.execution_arn}/*/*"
}
