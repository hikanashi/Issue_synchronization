terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.60.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.6.0"
    }
  }

  # 本番運用時は既存システムとは別のS3 Stateキーを指定し、Stateを完全分離してください
  # backend "s3" {
  #   bucket         = "your-terraform-state-bucket"
  #   key            = "issue-synchronization/prod/terraform.tfstate"
  #   region         = "ap-northeast-1"
  #   dynamodb_table = "your-terraform-lock-table"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform-issue-sync"
    }
  }
}

data "aws_caller_identity" "current" {}
