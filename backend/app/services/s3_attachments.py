"""S3 attachment service for presigned upload/download URLs and GHEC image mirroring."""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from app.domain import AttachmentMeta, ValidationError

ALLOWED_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "application/pdf",
    "text/plain",
    "text/csv",
    "application/zip",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

FILENAME_SANITIZE_RE = re.compile(
    r"[^A-Za-z0-9._\u3000-\u9fff\uf900-\ufaff\uff00-\uffef\U00020000-\U0002fa1f-]"
)


def sanitize_filename(filename: str) -> str:
    base = os.path.basename(filename.strip()) or "attachment"
    cleaned = FILENAME_SANITIZE_RE.sub("_", base)
    return cleaned[:120]


@dataclass(frozen=True)
class PresignedUpload:
    attachment: AttachmentMeta
    upload_url: str
    expires_in: int


class AttachmentStorage(Protocol):
    def create_presigned_upload(
        self, *, filename: str, content_type: str, size_bytes: int
    ) -> PresignedUpload: ...

    def create_presigned_download_url(self, attachment: AttachmentMeta) -> str: ...

    def store_bytes(
        self, *, filename: str, content_type: str, data: bytes, prefix: str = "github-mirror"
    ) -> AttachmentMeta: ...


class S3AttachmentService:
    """Production & S3-compatible (RustFS / AWS S3) implementation using short-lived presigned URLs."""

    def __init__(
        self,
        *,
        bucket: str,
        region: str = "ap-northeast-1",
        ttl_seconds: int = 900,
        max_bytes: int = 10 * 1024 * 1024,
        endpoint_url: str = "",
        public_endpoint_url: str = "",
        s3_client: Any | None = None,
    ) -> None:
        self.bucket = bucket
        self.region = region
        self.ttl_seconds = ttl_seconds
        self.max_bytes = max_bytes
        self.endpoint_url = endpoint_url.strip()
        self.public_endpoint_url = (public_endpoint_url or endpoint_url).strip()
        self._s3_internal = s3_client
        self._s3_presign = s3_client

    def _build_client(self, endpoint: str) -> Any:
        import boto3
        from botocore.config import Config

        if endpoint:
            resolved_endpoint = endpoint
            addressing_style = "path"
        else:
            # AWS S3ではグローバルエンドポイント (s3.amazonaws.com) が 307 リダイレクトし
            # CORS ヘッダ欠落によるブラウザ Failed to fetch を起こすためリージョナル仮想ホスト形式を強制する
            resolved_endpoint = f"https://s3.{self.region}.amazonaws.com"
            addressing_style = "virtual"

        return boto3.client(
            "s3",
            region_name=self.region,
            endpoint_url=resolved_endpoint,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": addressing_style},
            ),
        )

    @property
    def s3_internal(self) -> Any:
        if self._s3_internal is None:
            self._s3_internal = self._build_client(self.endpoint_url)
        return self._s3_internal

    @property
    def s3_presign(self) -> Any:
        if self._s3_presign is None:
            self._s3_presign = self._build_client(self.public_endpoint_url)
        return self._s3_presign

    def validate_upload_request(
        self, *, filename: str, content_type: str, size_bytes: int
    ) -> str:
        if not filename or not filename.strip():
            raise ValidationError("ファイル名を指定してください。")
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise ValidationError(f"許可されていないファイル形式です: {content_type}")
        if size_bytes <= 0:
            raise ValidationError("ファイルサイズが不正です。")
        if size_bytes > self.max_bytes:
            max_mb = self.max_bytes // (1024 * 1024)
            raise ValidationError(f"ファイルサイズは {max_mb}MB 以下にしてください。")
        return sanitize_filename(filename)

    def create_presigned_upload(
        self, *, filename: str, content_type: str, size_bytes: int
    ) -> PresignedUpload:
        safe_name = self.validate_upload_request(
            filename=filename, content_type=content_type, size_bytes=size_bytes
        )
        att_id = uuid.uuid4().hex
        s3_key = f"uploads/{att_id}/{safe_name}"
        url = self.s3_presign.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self.bucket,
                "Key": s3_key,
                "ContentType": content_type,
                "ContentLength": size_bytes,
            },
            ExpiresIn=self.ttl_seconds,
        )
        meta = AttachmentMeta(
            attachment_id=att_id,
            filename=safe_name,
            content_type=content_type,
            s3_key=s3_key,
            size_bytes=size_bytes,
        )
        return PresignedUpload(attachment=meta, upload_url=url, expires_in=self.ttl_seconds)

    def create_presigned_download_url(self, attachment: AttachmentMeta) -> str:
        return str(
            self.s3_presign.generate_presigned_url(
                ClientMethod="get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": attachment.s3_key,
                    "ResponseContentType": attachment.content_type,
                },
                ExpiresIn=self.ttl_seconds,
            )
        )

    def store_bytes(
        self, *, filename: str, content_type: str, data: bytes, prefix: str = "github-mirror"
    ) -> AttachmentMeta:
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise ValidationError(f"許可されていないファイル形式です: {content_type}")
        if len(data) <= 0 or len(data) > self.max_bytes:
            max_mb = self.max_bytes // (1024 * 1024)
            raise ValidationError(f"ファイルサイズは 1 バイト以上 {max_mb}MB 以下にしてください。")
        safe_name = sanitize_filename(filename)
        att_id = uuid.uuid4().hex
        s3_key = f"{prefix}/{att_id}/{safe_name}"
        self.s3_internal.put_object(
            Bucket=self.bucket,
            Key=s3_key,
            Body=data,
            ContentType=content_type,
        )
        return AttachmentMeta(
            attachment_id=att_id,
            filename=safe_name,
            content_type=content_type,
            s3_key=s3_key,
            size_bytes=len(data),
        )


class InMemoryAttachmentService:
    """In-memory attachment storage for local development and automated testing."""

    def __init__(self, max_bytes: int = 10 * 1024 * 1024, ttl_seconds: int = 900) -> None:
        self.max_bytes = max_bytes
        self.ttl_seconds = ttl_seconds
        self.objects: dict[str, bytes] = {}
        self.metadata: dict[str, AttachmentMeta] = {}

    def create_presigned_upload(
        self, *, filename: str, content_type: str, size_bytes: int
    ) -> PresignedUpload:
        if not filename or not filename.strip():
            raise ValidationError("ファイル名を指定してください。")
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise ValidationError(f"許可されていないファイル形式です: {content_type}")
        if size_bytes <= 0 or size_bytes > self.max_bytes:
            raise ValidationError("ファイルサイズが許容範囲外です。")

        safe_name = sanitize_filename(filename)
        att_id = uuid.uuid4().hex
        s3_key = f"uploads/{att_id}/{safe_name}"
        meta = AttachmentMeta(
            attachment_id=att_id,
            filename=safe_name,
            content_type=content_type,
            s3_key=s3_key,
            size_bytes=size_bytes,
        )
        self.metadata[att_id] = meta
        return PresignedUpload(
            attachment=meta,
            upload_url=f"https://example-s3.local/put/{s3_key}",
            expires_in=self.ttl_seconds,
        )

    def create_presigned_download_url(self, attachment: AttachmentMeta) -> str:
        return f"https://example-s3.local/get/{attachment.s3_key}?token=presigned"

    def store_bytes(
        self, *, filename: str, content_type: str, data: bytes, prefix: str = "github-mirror"
    ) -> AttachmentMeta:
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise ValidationError(f"許可されていないファイル形式です: {content_type}")
        if len(data) <= 0 or len(data) > self.max_bytes:
            raise ValidationError("ファイルサイズが許容範囲外です。")
        safe_name = sanitize_filename(filename)
        att_id = uuid.uuid4().hex
        s3_key = f"{prefix}/{att_id}/{safe_name}"
        self.objects[s3_key] = data
        meta = AttachmentMeta(
            attachment_id=att_id,
            filename=safe_name,
            content_type=content_type,
            s3_key=s3_key,
            size_bytes=len(data),
        )
        self.metadata[att_id] = meta
        return meta
