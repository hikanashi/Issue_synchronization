"""Idempotent local storage bootstrapper for Docker Compose (DynamoDB Local + RustFS S3)."""

from __future__ import annotations

import logging
import time
from typing import Any

from app.config import Settings

logger = logging.getLogger(__name__)


def bootstrap_local_storage(settings: Settings, max_retries: int = 20) -> None:
    """Ensure DynamoDB tables and S3 attachments bucket exist in local Docker environment."""
    _bootstrap_dynamodb(settings, max_retries=max_retries)
    _bootstrap_s3(settings, max_retries=max_retries)


def _bootstrap_dynamodb(settings: Settings, max_retries: int) -> None:
    import boto3

    client = boto3.client(
        "dynamodb",
        region_name=settings.aws_region,
        endpoint_url=settings.ddb_endpoint_url or None,
    )

    existing: list[str] = []
    for attempt in range(1, max_retries + 1):
        try:
            existing = client.list_tables().get("TableNames", [])
            break
        except Exception as exc:
            if attempt == max_retries:
                raise
            logger.info("Waiting for DynamoDB Local (%d/%d): %s", attempt, max_retries, exc)
            time.sleep(1.0)

    table_specs: list[dict[str, Any]] = [
        {
            "TableName": settings.ddb_requests_table,
            "BillingMode": "PAY_PER_REQUEST",
            "KeySchema": [{"AttributeName": "request_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "request_id", "AttributeType": "S"},
                {"AttributeName": "github_issue_number", "AttributeType": "N"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "github_issue_number-index",
                    "KeySchema": [
                        {"AttributeName": "github_issue_number", "KeyType": "HASH"}
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        },
        {
            "TableName": settings.ddb_comments_table,
            "BillingMode": "PAY_PER_REQUEST",
            "KeySchema": [
                {"AttributeName": "request_id", "KeyType": "HASH"},
                {"AttributeName": "sort_key", "KeyType": "RANGE"},
            ],
            "AttributeDefinitions": [
                {"AttributeName": "request_id", "AttributeType": "S"},
                {"AttributeName": "sort_key", "AttributeType": "S"},
                {"AttributeName": "github_comment_id", "AttributeType": "N"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "github_comment_id-index",
                    "KeySchema": [
                        {"AttributeName": "github_comment_id", "KeyType": "HASH"}
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        },
        {
            "TableName": settings.ddb_milestones_table,
            "BillingMode": "PAY_PER_REQUEST",
            "KeySchema": [{"AttributeName": "milestone_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "milestone_id", "AttributeType": "N"}
            ],
        },
    ]

    for spec in table_specs:
        name = spec["TableName"]
        if name not in existing:
            logger.info("Creating local DynamoDB table: %s", name)
            client.create_table(**spec)


def _bootstrap_s3(settings: Settings, max_retries: int) -> None:
    import boto3
    from botocore.config import Config

    s3 = boto3.client(
        "s3",
        region_name=settings.aws_region,
        endpoint_url=settings.s3_endpoint_url or None,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    buckets: list[str] = []
    for attempt in range(1, max_retries + 1):
        try:
            buckets = [b["Name"] for b in s3.list_buckets().get("Buckets", [])]
            break
        except Exception as exc:
            if attempt == max_retries:
                raise
            logger.info("Waiting for S3 / RustFS (%d/%d): %s", attempt, max_retries, exc)
            time.sleep(1.0)

    if settings.s3_attachments_bucket not in buckets:
        logger.info("Creating local S3 bucket: %s", settings.s3_attachments_bucket)
        create_kwargs: dict[str, Any] = {"Bucket": settings.s3_attachments_bucket}
        if settings.aws_region != "us-east-1" and not settings.s3_endpoint_url:
            create_kwargs["CreateBucketConfiguration"] = {
                "LocationConstraint": settings.aws_region
            }
        s3.create_bucket(**create_kwargs)

    # Best-effort CORS setup (LocalStack supports it; RustFS also configures CORS via RUSTFS_CORS_ALLOWED_ORIGINS)
    try:
        s3.put_bucket_cors(
            Bucket=settings.s3_attachments_bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedHeaders": ["*"],
                        "AllowedMethods": ["GET", "PUT", "HEAD"],
                        "AllowedOrigins": ["*"],
                        "MaxAgeSeconds": 3000,
                    }
                ]
            },
        )
    except Exception:
        pass
