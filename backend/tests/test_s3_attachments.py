"""Unit tests for S3AttachmentService client endpoint & addressing style configuration."""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.s3_attachments import S3AttachmentService


class _FakeConfig:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs


def _install_boto3_stubs(recorded_calls: list[dict[str, Any]]) -> dict[str, Any]:
    names = ("boto3", "botocore", "botocore.config")
    prev = {name: sys.modules.get(name) for name in names}

    fake_boto3 = types.ModuleType("boto3")

    def fake_client(service_name: str, **kwargs: Any) -> dict[str, Any]:
        call = {"service_name": service_name, **kwargs}
        recorded_calls.append(call)
        return call

    fake_boto3.client = fake_client  # type: ignore[attr-defined]

    fake_botocore = types.ModuleType("botocore")
    fake_botocore_config = types.ModuleType("botocore.config")
    fake_botocore_config.Config = _FakeConfig  # type: ignore[attr-defined]
    fake_botocore.config = fake_botocore_config  # type: ignore[attr-defined]

    sys.modules["boto3"] = fake_boto3
    sys.modules["botocore"] = fake_botocore
    sys.modules["botocore.config"] = fake_botocore_config
    return prev


def _restore_modules(prev: dict[str, Any]) -> None:
    for name, mod in prev.items():
        if mod is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = mod


class S3AttachmentServiceTestCase(unittest.TestCase):
    def test_aws_mode_uses_regional_virtual_hosted_endpoint(self) -> None:
        calls: list[dict[str, Any]] = []
        prev = _install_boto3_stubs(calls)
        try:
            service = S3AttachmentService(bucket="my-bucket", region="ap-northeast-1")
            _ = service.s3_presign

            self.assertEqual(len(calls), 1)
            call = calls[0]
            self.assertEqual(call["service_name"], "s3")
            self.assertEqual(call["region_name"], "ap-northeast-1")
            self.assertEqual(call["endpoint_url"], "https://s3.ap-northeast-1.amazonaws.com")
            self.assertEqual(
                call["config"].kwargs,
                {
                    "signature_version": "s3v4",
                    "s3": {"addressing_style": "virtual"},
                },
            )
        finally:
            _restore_modules(prev)

    def test_custom_endpoint_mode_uses_path_style(self) -> None:
        calls: list[dict[str, Any]] = []
        prev = _install_boto3_stubs(calls)
        try:
            service = S3AttachmentService(
                bucket="my-bucket",
                region="ap-northeast-1",
                endpoint_url="http://rustfs:9000",
                public_endpoint_url="http://localhost:9000",
            )
            _ = service.s3_internal
            _ = service.s3_presign

            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0]["endpoint_url"], "http://rustfs:9000")
            self.assertEqual(
                calls[0]["config"].kwargs,
                {
                    "signature_version": "s3v4",
                    "s3": {"addressing_style": "path"},
                },
            )
            self.assertEqual(calls[1]["endpoint_url"], "http://localhost:9000")
            self.assertEqual(
                calls[1]["config"].kwargs,
                {
                    "signature_version": "s3v4",
                    "s3": {"addressing_style": "path"},
                },
            )
        finally:
            _restore_modules(prev)


if __name__ == "__main__":
    unittest.main()
