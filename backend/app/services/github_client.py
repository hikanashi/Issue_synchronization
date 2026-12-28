"""GitHub Enterprise Cloud App client for Issue/Comment creation and private attachment download."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class CreatedIssueResult:
    issue_number: int
    html_url: str


@dataclass(frozen=True)
class CreatedCommentResult:
    comment_id: int
    html_url: str


@dataclass(frozen=True)
class DownloadedAsset:
    data: bytes
    content_type: str
    filename: str


class GitHubClient(Protocol):
    def create_issue(
        self, *, title: str, body: str, labels: list[str]
    ) -> CreatedIssueResult: ...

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
    ) -> None:
        self.api_base_url = api_base_url.rstrip("/")
        self.repo_owner = repo_owner
        self.repo_name = repo_name
        self.app_id = app_id
        self.installation_id = installation_id
        self.private_key_pem = private_key_pem
        self.static_token = static_token.strip()
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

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
        """Download an image/attachment pasted in a GHEC issue comment using the App token."""
        import httpx

        try:
            resp = httpx.get(
                url,
                headers={"Authorization": f"Bearer {self._get_installation_token()}"},
                follow_redirects=True,
                timeout=20.0,
            )
            if resp.status_code != 200:
                return None
            content_type = resp.headers.get("content-type", "image/png").split(";")[0].strip()
            filename = url.rstrip("/").split("/")[-1].split("?")[0] or "image.png"
            if "." not in filename:
                ext = content_type.split("/")[-1] if "/" in content_type else "png"
                filename = f"{filename}.{ext}"
            return DownloadedAsset(
                data=resp.content, content_type=content_type, filename=filename
            )
        except Exception:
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
