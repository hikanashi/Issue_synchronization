# オンデマンド課金（PAY_PER_REQUEST）により待機コスト$0で運用

resource "aws_dynamodb_table" "requests" {
  name         = "${local.name_prefix}-requests"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "request_id"

  attribute {
    name = "request_id"
    type = "S"
  }

  attribute {
    name = "github_issue_number"
    type = "N"
  }

  global_secondary_index {
    name            = "github_issue_number-index"
    projection_type = "ALL"

    key_schema {
      attribute_name = "github_issue_number"
      key_type       = "HASH"
    }
  }

  point_in_time_recovery {
    enabled = var.enable_dynamodb_pitr
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  server_side_encryption {
    enabled = true
  }
}

resource "aws_dynamodb_table" "comments" {
  name         = "${local.name_prefix}-comments"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "request_id"
  range_key    = "sort_key"

  attribute {
    name = "request_id"
    type = "S"
  }

  attribute {
    name = "sort_key"
    type = "S"
  }

  attribute {
    name = "github_comment_id"
    type = "N"
  }

  global_secondary_index {
    name            = "github_comment_id-index"
    projection_type = "ALL"

    key_schema {
      attribute_name = "github_comment_id"
      key_type       = "HASH"
    }
  }

  point_in_time_recovery {
    enabled = var.enable_dynamodb_pitr
  }

  server_side_encryption {
    enabled = true
  }
}

resource "aws_dynamodb_table" "milestones" {
  name         = "${local.name_prefix}-milestones"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "milestone_id"

  attribute {
    name = "milestone_id"
    type = "N"
  }

  point_in_time_recovery {
    enabled = var.enable_dynamodb_pitr
  }

  server_side_encryption {
    enabled = true
  }
}
