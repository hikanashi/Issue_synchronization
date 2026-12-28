"""Cached AWS SSM Parameter Store secret loader (zero monthly fixed cost)."""

from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=16)
def get_ssm_parameter(param_name: str, region: str = "ap-northeast-1") -> str:
    import boto3

    client = boto3.client("ssm", region_name=region)
    resp = client.get_parameter(Name=param_name, WithDecryption=True)
    return str(resp["Parameter"]["Value"])
