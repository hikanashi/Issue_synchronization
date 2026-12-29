"""FastAPI entrypoint and AWS Lambda (Mangum) handler."""

from __future__ import annotations

from contextlib import asynccontextmanager
from functools import lru_cache
import logging
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mangum import Mangum
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

from app.auth import (
    AuthenticatedUser,
    extract_user_from_apigw_event,
    verify_origin_header,
)
from app.config import Settings, load_portal_config
from app.domain import (
    AttachmentMeta,
    NotFoundError,
    SignatureVerificationError,
    ValidationError,
)
from app.local_bootstrap import bootstrap_local_storage
from app.repositories.store import DynamoDBRepository, InMemoryRepository, PortalRepository
from app.services.github_client import FakeGitHubClient, GitHubAppClient, GitHubClient
from app.services.portal_service import PortalService
from app.services.s3_attachments import (
    AttachmentStorage,
    InMemoryAttachmentService,
    S3AttachmentService,
)
from app.services.webhook_sync import WebhookSyncService, verify_github_signature
from app.ssm import get_ssm_parameter


# --- Pydantic API Schemas ---


class CreateRequestPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    category_id: str
    answers: dict[str, Any] = Field(default_factory=dict)
    attachment_ids: list[str] = Field(default_factory=list)


class CreateCommentPayload(BaseModel):
    body: str = ""
    attachment_ids: list[str] = Field(default_factory=list)


class PresignUploadPayload(BaseModel):
    filename: str
    content_type: str
    size_bytes: int = Field(..., gt=0)


# --- Dependency Wiring ---


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_repository() -> PortalRepository:
    s = get_settings()
    if s.env == "local":
        return InMemoryRepository()
    return DynamoDBRepository(
        requests_table_name=s.ddb_requests_table,
        comments_table_name=s.ddb_comments_table,
        milestones_table_name=s.ddb_milestones_table,
        region=s.aws_region,
        endpoint_url=s.ddb_endpoint_url,
    )


@lru_cache(maxsize=1)
def get_attachment_storage() -> AttachmentStorage:
    s = get_settings()
    if s.env == "local":
        return InMemoryAttachmentService(
            max_bytes=s.max_attachment_bytes, ttl_seconds=s.presign_ttl_seconds
        )
    return S3AttachmentService(
        bucket=s.s3_attachments_bucket,
        region=s.aws_region,
        ttl_seconds=s.presign_ttl_seconds,
        max_bytes=s.max_attachment_bytes,
        endpoint_url=s.s3_endpoint_url,
        public_endpoint_url=s.s3_public_endpoint_url,
    )


@lru_cache(maxsize=1)
def get_github_client() -> GitHubClient:
    s = get_settings()
    if s.env == "local":
        return FakeGitHubClient()
    if s.github_static_token:
        return GitHubAppClient(
            api_base_url=s.github_api_base_url,
            repo_owner=s.github_repo_owner,
            repo_name=s.github_repo_name,
            static_token=s.github_static_token,
            max_attachment_bytes=s.max_attachment_bytes,
        )
    return GitHubAppClient(
        api_base_url=s.github_api_base_url,
        repo_owner=s.github_repo_owner,
        repo_name=s.github_repo_name,
        app_id=get_ssm_parameter(s.ssm_github_app_id_param, s.aws_region),
        installation_id=get_ssm_parameter(
            s.ssm_github_installation_id_param, s.aws_region
        ),
        private_key_pem=get_ssm_parameter(
            s.ssm_github_private_key_param, s.aws_region
        ),
        max_attachment_bytes=s.max_attachment_bytes,
    )


@lru_cache(maxsize=1)
def get_portal_service() -> PortalService:
    s = get_settings()
    cfg = load_portal_config(s.categories_config_path)
    return PortalService(
        portal_config=cfg,
        repository=get_repository(),
        github_client=get_github_client(),
        attachment_storage=get_attachment_storage(),
        portal_base_url=s.portal_base_url,
    )


def get_origin_verify_secret() -> str:
    s = get_settings()
    if s.origin_verify_secret_override:
        return s.origin_verify_secret_override
    if s.env != "local" and s.ssm_origin_verify_param:
        return get_ssm_parameter(s.ssm_origin_verify_param, s.aws_region)
    return ""


@lru_cache(maxsize=1)
def get_webhook_service() -> WebhookSyncService:
    s = get_settings()
    cfg = load_portal_config(s.categories_config_path)
    expected_repo = (
        f"{s.github_repo_owner}/{s.github_repo_name}"
        if s.github_repo_owner and s.github_repo_name
        else ""
    )
    return WebhookSyncService(
        portal_config=cfg,
        repository=get_repository(),
        github_client=get_github_client(),
        attachment_storage=get_attachment_storage(),
        expected_repo_full_name=expected_repo,
    )


def require_current_user(request: Request) -> AuthenticatedUser:
    if not verify_origin_header(
        request.headers.get("x-origin-verify"), get_origin_verify_secret()
    ):
        raise HTTPException(status_code=403, detail="許可されていないアクセス経路です。")
    s = get_settings()
    aws_event = request.scope.get("aws.event")
    user = extract_user_from_apigw_event(
        aws_event,
        allow_local_dev_fallback=s.allow_dev_auth,
        headers=dict(request.headers),
    )
    if user is None:
        raise HTTPException(status_code=401, detail="認証が必要です。")
    return user


# --- FastAPI Application ---


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    if s.auto_bootstrap_storage:
        bootstrap_local_storage(s)
    yield


class _CatchUnhandledExceptionMiddleware:
    """Convert unhandled exceptions into JSON 500 inside CORSMiddleware."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        response_started = False

        async def _send(message: dict[str, Any]) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, _send)
        except Exception as exc:
            logger.exception("Unhandled error while processing request: %s", exc)
            if response_started:
                raise
            resp = JSONResponse(
                status_code=500,
                content={"detail": "サーバー内部エラーが発生しました。"},
            )
            await resp(scope, receive, send)


app = FastAPI(
    title="Customer Request & GitHub Issue Synchronization API",
    version="0.1.0",
    lifespan=lifespan,
)

# Register inside CORSMiddleware so unexpected 500 responses still carry CORS headers
app.add_middleware(_CatchUnhandledExceptionMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/healthz")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/categories")
def api_list_categories(
    _user: AuthenticatedUser = Depends(require_current_user),
    service: PortalService = Depends(get_portal_service),
) -> dict[str, Any]:
    return {"categories": service.list_categories()}


@app.get("/api/milestones")
def api_list_milestones(
    _user: AuthenticatedUser = Depends(require_current_user),
    service: PortalService = Depends(get_portal_service),
) -> dict[str, Any]:
    return {"milestones": service.list_milestones()}


@app.get("/api/requests")
def api_list_requests(
    category_id: str | None = Query(default=None),
    milestone: str | None = Query(
        default=None, description="Milestone ID integer or 'unassigned'"
    ),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_current_user),
    service: PortalService = Depends(get_portal_service),
) -> dict[str, Any]:
    ms_id: int | None = None
    unassigned = False
    if milestone == "unassigned":
        unassigned = True
    elif milestone:
        try:
            ms_id = int(milestone)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="milestoneパラメータが不正です。") from exc

    items = service.list_requests(
        category_id=category_id,
        milestone_id=ms_id,
        unassigned_milestone=unassigned,
        status=status,
        query=q,
    )
    return {"requests": items}


@app.post("/api/requests", status_code=201)
def api_create_request(
    payload: CreateRequestPayload,
    user: AuthenticatedUser = Depends(require_current_user),
    service: PortalService = Depends(get_portal_service),
) -> dict[str, Any]:
    try:
        return service.create_request(
            title=payload.title,
            category_id=payload.category_id,
            answers=payload.answers,
            attachment_ids=payload.attachment_ids,
            user_email=user.email,
            user_name=user.name,
            user_sub=user.sub,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/requests/{request_id}")
def api_get_request_detail(
    request_id: str,
    _user: AuthenticatedUser = Depends(require_current_user),
    service: PortalService = Depends(get_portal_service),
) -> dict[str, Any]:
    try:
        return service.get_request_detail(request_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/requests/{request_id}/comments", status_code=201)
def api_create_comment(
    request_id: str,
    payload: CreateCommentPayload,
    user: AuthenticatedUser = Depends(require_current_user),
    service: PortalService = Depends(get_portal_service),
) -> dict[str, Any]:
    try:
        return service.add_customer_comment(
            request_id=request_id,
            body=payload.body,
            attachment_ids=payload.attachment_ids,
            user_email=user.email,
            user_name=user.name,
            user_sub=user.sub,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/attachments/presign")
def api_presign_upload(
    payload: PresignUploadPayload,
    user: AuthenticatedUser = Depends(require_current_user),
    service: PortalService = Depends(get_portal_service),
) -> dict[str, Any]:
    try:
        res = service.create_presigned_upload(
            filename=payload.filename,
            content_type=payload.content_type,
            size_bytes=payload.size_bytes,
            user_sub=user.sub,
        )
        attachment_dict = res.attachment.to_dict()
        attachment_dict.pop("s3_key", None)
        return {
            "upload_url": res.upload_url,
            "expires_in": res.expires_in,
            "attachment": attachment_dict,
        }
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/webhooks/github")
async def github_webhook_endpoint(
    request: Request,
    x_github_event: str = Header(default=""),
    x_hub_signature_256: str | None = Header(default=None),
    webhook_service: WebhookSyncService = Depends(get_webhook_service),
) -> dict[str, Any]:
    s = get_settings()
    raw_body = await request.body()

    if s.webhook_secret_override:
        secret = s.webhook_secret_override
    elif s.env == "local":
        secret = "local-webhook-secret"
    else:
        secret = get_ssm_parameter(s.ssm_webhook_secret_param, s.aws_region)

    try:
        verify_github_signature(raw_body, x_hub_signature_256, secret)
    except SignatureVerificationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    payload = await request.json()
    return webhook_service.handle_event(x_github_event, payload)


# AWS Lambda handler
handler = Mangum(app)
