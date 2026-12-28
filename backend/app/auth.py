"""Cognito user identity extraction from API Gateway HTTP API JWT Authorizer."""

from __future__ import annotations

from dataclasses import dataclass
import hmac
from typing import Any


@dataclass(frozen=True)
class AuthenticatedUser:
    sub: str
    email: str
    name: str


def extract_user_from_apigw_event(
    aws_event: dict[str, Any] | None,
    *,
    allow_local_dev_fallback: bool = False,
    headers: dict[str, str] | None = None,
) -> AuthenticatedUser | None:
    """Extract validated JWT claims injected by API Gateway V2 Cognito JWT Authorizer."""
    if aws_event:
        claims = (
            aws_event.get("requestContext", {})
            .get("authorizer", {})
            .get("jwt", {})
            .get("claims", {})
        )
        if claims and claims.get("sub"):
            sub = str(claims["sub"])
            email = str(claims.get("email") or claims.get("cognito:username") or "")
            name = str(
                claims.get("name")
                or claims.get("cognito:username")
                or (email.split("@")[0] if email else "顧客ユーザー")
            )
            return AuthenticatedUser(sub=sub, email=email, name=name)

    if allow_local_dev_fallback:
        hdrs = {k.lower(): v for k, v in (headers or {}).items()}
        auth_header = hdrs.get("authorization", "")
        if auth_header.startswith("Bearer dev:"):
            token_email = auth_header[len("Bearer dev:") :].strip()
            if token_email:
                name_part = token_email.split("@")[0]
                return AuthenticatedUser(
                    sub=f"dev-{name_part}",
                    email=token_email,
                    name=hdrs.get("x-dev-user-name", name_part),
                )
        email = hdrs.get("x-dev-user-email", "customer@example.com")
        name = hdrs.get("x-dev-user-name", "テスト顧客担当者")
        return AuthenticatedUser(sub="local-dev-user", email=email, name=name)

    return None


def verify_origin_header(
    provided_header: str | None, expected_secret: str | None
) -> bool:
    """Verify CloudFront X-Origin-Verify header using constant-time comparison.

    When expected_secret is empty/unset (e.g. local Docker Compose), verification is skipped.
    """
    if not expected_secret:
        return True
    if not provided_header:
        return False
    return hmac.compare_digest(provided_header.strip(), expected_secret.strip())
