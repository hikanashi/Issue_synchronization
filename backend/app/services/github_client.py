"""GitHub Enterprise Cloud App client for Issue/Comment creation and private attachment download."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urljoin, urlparse

ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
}

TRUSTED_GITHUB_HOST_SUFFIXES = (
    ".githubusercontent.com",
    ".ghe.com",
)
TRUSTED_GITHUB_EXACT_HOSTS = {
    "github.com",
    "api.github.com",
}


@dataclass(frozen=True)
class CreatedIssueResult:
    issue_number: int
    html_url: str


@dataclass(frozen=True)
class CreatedCommentResult:
    comment_id: int
    html_url: str


class GitHubClientError(RuntimeError):
    pass

@dataclass(frozen=True)
class DownloadedAsset:
    data: bytes
    content_type: str
    filename: str


class GitHubClient(Protocol):
    def create_issue(
        self, *, title: str, body: str, labels: list[str]
    ) -> CreatedIssueResult: ...

    def update_issue_body(self, *, issue_number: int, body: str) -> None: ...

    def create_issue_comment(
        self, *, issue_number: int, body: str
    ) -> CreatedCommentResult: ...

    def download_private_asset(self, url: str) -> DownloadedAsset | None: ...


class GitHubAppClient:
    """Authenticates as a GitHub App using RS256 JWT + Installation Access Token."""

    def __init__(
        self,
        *,
        api_base_url: str,
        repo_owner: str,
        repo_name: str,
        app_id: str = "",
        installation_id: str = "",
        private_key_pem: str = "",
        static_token: str = "",
        max_attachment_bytes: int = 10 * 1024 * 1024,
    ) -> None:
        self.api_base_url = api_base_url.rstrip("/")
        self.repo_owner = repo_owner
        self.repo_name = repo_name
        self.app_id = app_id
        self.installation_id = installation_id
        self.private_key_pem = private_key_pem
        self.static_token = static_token.strip()
        self.max_attachment_bytes = max_attachment_bytes
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

    def _trusted_hosts(self) -> set[str]:
        parsed = urlparse(self.api_base_url)
        hosts = set(TRUSTED_GITHUB_EXACT_HOSTS)
        if parsed.hostname:
            api_host = parsed.hostname.lower()
            hosts.add(api_host)
            if api_host.startswith("api."):
                hosts.add(api_host[4:])
        return hosts

    def is_trusted_asset_url(self, url: str, *, allow_redirect_https: bool = False) -> bool:
        """Allow only trusted GitHub asset origins (or exact api_base_url origin for local mock)."""
        try:
            parsed = urlparse(url)
            api_parsed = urlparse(self.api_base_url)
        except ValueError:
            return False

        if not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        scheme = parsed.scheme.lower()

        # Local mock support: allow exact scheme + host + port of configured api_base_url
        if (
            api_parsed.hostname
            and scheme == api_parsed.scheme.lower()
            and host == api_parsed.hostname.lower()
            and parsed.port == api_parsed.port
        ):
            return True

        if scheme != "https":
            return False

        if allow_redirect_https:
            # GitHub asset redirects may target signed S3/CDN HTTPS origins without Authorization header
            return True

        if host in self._trusted_hosts():
            return True
        return any(host.endswith(suffix) for suffix in TRUSTED_GITHUB_HOST_SUFFIXES)

    def _generate_app_jwt(self) -> str:
        import jwt  # PyJWT[crypto]

        now = int(time.time())
        payload = {
            "iat": now - 60,
            "exp": now + (9 * 60),
            "iss": self.app_id,
        }
        return str(jwt.encode(payload, self.private_key_pem, algorithm="RS256"))

    def _get_installation_token(self) -> str:
        if self.static_token:
            return self.static_token

        import httpx

        now = time.time()
        if self._cached_token and now < self._token_expires_at - 60:
            return self._cached_token

        app_jwt = self._generate_app_jwt()
        url = f"{self.api_base_url}/app/installations/{self.installation_id}/access_tokens"
        resp = httpx.post(
            url,
            headers={
                "Authorization": f"Bearer {app_jwt}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        self._cached_token = str(data["token"])
        self._token_expires_at = now + 3000  # Installation tokens last 1 hour
        return self._cached_token

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._get_installation_token()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def create_issue(
        self, *, title: str, body: str, labels: list[str]
    ) -> CreatedIssueResult:
        import httpx

        url = f"{self.api_base_url}/repos/{self.repo_owner}/{self.repo_name}/issues"
        resp = httpx.post(
            url,
            headers=self._headers(),
            json={"title": title, "body": body, "labels": labels},
            timeout=15.0,
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return CreatedIssueResult(
            issue_number=int(data["number"]),
            html_url=str(data.get("html_url", "")),
        )

    def update_issue_body(self, *, issue_number: int, body: str) -> None:
        import httpx

        url = (
            f"{self.api_base_url}/repos/{self.repo_owner}/{self.repo_name}"
            f"/issues/{issue_number}"
        )
        try:
            resp = httpx.patch(
                url,
                headers=self._headers(),
                json={"body": body},
                timeout=15.0,
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise GitHubClientError(
                f"Failed to update GitHub issue #{issue_number} body"
            ) from exc

    def create_issue_comment(
        self, *, issue_number: int, body: str
    ) -> CreatedCommentResult:
        import httpx

        url = (
            f"{self.api_base_url}/repos/{self.repo_owner}/{self.repo_name}"
            f"/issues/{issue_number}/comments"
        )
        resp = httpx.post(
            url,
            headers=self._headers(),
            json={"body": body},
            timeout=15.0,
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return CreatedCommentResult(
            comment_id=int(data["id"]),
            html_url=str(data.get("html_url", "")),
        )

    def download_private_asset(self, url: str) -> DownloadedAsset | None:
        """Download a private GHEC image with host allowlisting, redirect checks, and byte cap."""
        if not self.is_trusted_asset_url(url):
            return None

        import httpx

        current_url = url
        send_auth = True
        origin_host = (urlparse(url).hostname or "").lower()

        try:
            with httpx.Client(follow_redirects=False, timeout=20.0) as client:
                for _ in range(4):
                    headers = (
                        {"Authorization": f"Bearer {self._get_installation_token()}"}
                        if send_auth
                        else {}
                    )
                    with client.stream("GET", current_url, headers=headers) as resp:
                        if resp.status_code in (301, 302, 303, 307, 308):
                            location = resp.headers.get("location")
                            if not location:
                                return None
                            next_url = urljoin(current_url, location)
                            next_host = (urlparse(next_url).hostname or "").lower()
                            if not self.is_trusted_asset_url(
                                next_url, allow_redirect_https=True
                            ):
                                return None
                            # Never forward GitHub App token across hosts on redirect
                            if next_host != origin_host:
                                send_auth = False
                            current_url = next_url
                            continue

                        if resp.status_code != 200:
                            return None

                        content_type = (
                            resp.headers.get("content-type", "")
                            .split(";")[0]
                            .strip()
                            .lower()
                        )
                        if content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
                            return None

                        content_length = resp.headers.get("content-length")
                        if content_length and content_length.isdigit():
                            if int(content_length) > self.max_attachment_bytes:
                                return None

                        chunks: list[bytes] = []
                        total = 0
                        for chunk in resp.iter_bytes():
                            total += len(chunk)
                            if total > self.max_attachment_bytes:
                                return None
                            chunks.append(chunk)

                        if total == 0:
                            return None

                        filename = (
                            urlparse(current_url).path.rstrip("/").split("/")[-1]
                            or "image.png"
                        )
                        if "." not in filename:
                            ext = content_type.split("/")[-1]
                            filename = f"{filename}.{ext}"
                        return DownloadedAsset(
                            data=b"".join(chunks),
                            content_type=content_type,
                            filename=filename,
                        )
        except Exception:
            return None
        return None


class FakeGitHubClient:
    """Fake GitHub client for testing and local offline runs."""

    def __init__(self) -> None:
        self._next_issue_num = 101
        self._next_comment_id = 5001
        self.created_issues: list[dict[str, Any]] = []
        self.created_comments: list[dict[str, Any]] = []
        self.assets: dict[str, DownloadedAsset] = {}

    def create_issue(
        self, *, title: str, body: str, labels: list[str]
    ) -> CreatedIssueResult:
        num = self._next_issue_num
        self._next_issue_num += 1
        self.created_issues.append(
            {"number": num, "title": title, "body": body, "labels": list(labels)}
        )
        return CreatedIssueResult(
            issue_number=num, html_url=f"https://github.example.com/org/repo/issues/{num}"
        )

    def update_issue_body(self, *, issue_number: int, body: str) -> None:
        for iss in self.created_issues:
            if iss["number"] == issue_number:
                iss["body"] = body
                return

    def create_issue_comment(
        self, *, issue_number: int, body: str
    ) -> CreatedCommentResult:
        cid = self._next_comment_id
        self._next_comment_id += 1
        self.created_comments.append(
            {"id": cid, "issue_number": issue_number, "body": body}
        )
        return CreatedCommentResult(
            comment_id=cid,
            html_url=f"https://github.example.com/org/repo/issues/{issue_number}#issuecomment-{cid}",
        )

    def download_private_asset(self, url: str) -> DownloadedAsset | None:
        return self.assets.get(url)
