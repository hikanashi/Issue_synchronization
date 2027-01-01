# ---------------------------------------------------------------------------
# 1. 添付ファイル保管用 S3 バケット（完全非公開・署名付きURLアクセスのみ）
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "attachments" {
  bucket = "${local.name_prefix}-attachments-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_public_access_block" "attachments" {
  bucket                  = aws_s3_bucket.attachments.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "attachments" {
  bucket = aws_s3_bucket.attachments.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "attachments" {
  bucket = aws_s3_bucket.attachments.id
  rule {
    id     = "abort-incomplete-multipart"
    status = "Enabled"
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_bucket_cors_configuration" "attachments" {
  bucket = aws_s3_bucket.attachments.id

  cors_rule {
    allowed_headers = ["*"]
    allowed_methods = ["GET", "PUT", "HEAD"]
    allowed_origins = [local.portal_base_url]
    max_age_seconds = 3000
  }
}

# ---------------------------------------------------------------------------
# 2. Next.js 静的フロントエンド配信用 S3 + CloudFront (OAC)
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "frontend" {
  bucket = "${local.name_prefix}-frontend-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_public_access_block" "frontend" {
  bucket                  = aws_s3_bucket.frontend.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_cloudfront_origin_access_control" "frontend" {
  name                              = "${local.name_prefix}-frontend-oac"
  description                       = "OAC for Customer Request Portal SPA"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# 1. ユーザー IP CIDR 制限（var.allowed_cidrs 指定時のみ有効。許可外IPは 403 Forbidden でエッジ遮断）
# 2. Next.js static export (trailingSlash: true) のサブパス (/new/, /requests/, /auth/callback/) で index.html を解決
resource "aws_cloudfront_function" "viewer_guard" {
  name    = "${local.name_prefix}-viewer-guard"
  runtime = "cloudfront-js-2.0"
  publish = true
  code    = <<-EOT
    var ALLOWED_CIDRS = ${jsonencode(var.allowed_cidrs)};

    function ipv4ToInt(ip) {
      var parts = ip.split('.');
      if (parts.length !== 4) {
        return null;
      }
      var result = 0;
      for (var i = 0; i < 4; i++) {
        var octet = parseInt(parts[i], 10);
        if (isNaN(octet) || octet < 0 || octet > 255 || String(octet) !== parts[i]) {
          return null;
        }
        result = ((result << 8) | octet) >>> 0;
      }
      return result;
    }

    function isIpAllowed(clientIp, allowedList) {
      if (allowedList.length === 0) {
        return true;
      }
      var clientInt = ipv4ToInt(clientIp);
      for (var i = 0; i < allowedList.length; i++) {
        var entry = allowedList[i].trim();
        if (!entry) {
          continue;
        }
        if (entry === clientIp) {
          return true;
        }
        var slashIdx = entry.indexOf('/');
        if (slashIdx === -1 || clientInt === null) {
          continue;
        }
        var baseIp = entry.substring(0, slashIdx);
        var prefixLen = parseInt(entry.substring(slashIdx + 1), 10);
        var baseInt = ipv4ToInt(baseIp);
        if (baseInt === null || isNaN(prefixLen) || prefixLen < 0 || prefixLen > 32) {
          continue;
        }
        var mask = prefixLen === 0 ? 0 : (0xffffffff << (32 - prefixLen)) >>> 0;
        if ((clientInt & mask) === (baseInt & mask)) {
          return true;
        }
      }
      return false;
    }

    function handler(event) {
      var clientIp = (event.viewer && event.viewer.ip) ? event.viewer.ip : '';
      if (!isIpAllowed(clientIp, ALLOWED_CIDRS)) {
        return {
          statusCode: 403,
          statusDescription: 'Forbidden',
          headers: {
            'content-type': { value: 'text/plain; charset=utf-8' },
            'cache-control': { value: 'no-store' }
          },
          body: 'Forbidden'
        };
      }

      var request = event.request;
      var uri = request.uri;
      if (!uri.startsWith('/api/')) {
        if (uri.endsWith('/')) {
          request.uri += 'index.html';
        } else if (!uri.includes('.')) {
          request.uri += '/index.html';
        }
      }
      return request;
    }
  EOT
}

resource "aws_cloudfront_distribution" "frontend" {
  enabled             = true
  is_ipv6_enabled     = true
  default_root_object = "index.html"
  price_class         = "PriceClass_200"
  comment             = "${local.name_prefix} Customer Request Portal"

  origin {
    domain_name              = aws_s3_bucket.frontend.bucket_regional_domain_name
    origin_id                = "s3-frontend"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # /api/* 向け API Gateway HTTP API オリジン（X-Origin-Verify カスタムヘッダで直叩きを遮断）
  origin {
    domain_name = replace(aws_apigatewayv2_api.http_api.api_endpoint, "https://", "")
    origin_id   = "api-gateway"

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }

    custom_header {
      name  = "X-Origin-Verify"
      value = random_password.cloudfront_origin_verify.result
    }
  }

  default_cache_behavior {
    allowed_methods        = ["GET", "HEAD", "OPTIONS"]
    cached_methods         = ["GET", "HEAD"]
    target_origin_id       = "s3-frontend"
    viewer_protocol_policy = "redirect-to-https"
    compress               = true

    # AWS Managed CachingOptimized policy
    cache_policy_id = "658327ea-f89d-4fab-a63d-7e88639e58f6"

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.viewer_guard.arn
    }
  }

  ordered_cache_behavior {
    path_pattern           = "/api/*"
    allowed_methods        = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods         = ["GET", "HEAD"]
    target_origin_id       = "api-gateway"
    viewer_protocol_policy = "redirect-to-https"
    compress               = true

    # AWS Managed CachingDisabled policy
    cache_policy_id = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
    # AWS Managed AllViewerExceptHostHeader policy（Authorization JWT・クエリ文字列を転送しつつ Host はオリジン向けに設定）
    origin_request_policy_id = "b689b0a8-53d0-40ab-baf2-68738e2966ac"

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.viewer_guard.arn
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}

data "aws_iam_policy_document" "frontend_s3_policy" {
  statement {
    sid       = "AllowCloudFrontServicePrincipalReadOnly"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.frontend.arn}/*"]

    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.frontend.arn]
    }
  }
}

resource "aws_s3_bucket_policy" "frontend" {
  bucket = aws_s3_bucket.frontend.id
  policy = data.aws_iam_policy_document.frontend_s3_policy.json
}
