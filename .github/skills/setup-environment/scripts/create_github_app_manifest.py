#!/usr/bin/env python3
"""Create a GitHub App via the GitHub App Manifest flow (stdlib only).

Saves the generated private key (.pem) with 0600 permissions without printing the
raw private key or webhook secret to stdout.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import secrets
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Interactive GitHub App Manifest creator."
    )
    parser.add_argument(
        "--org",
        default="",
        help="GitHub Enterprise Cloud Organization name (omit only with --user).",
    )
    parser.add_argument(
        "--user",
        action="store_true",
        help="Create the GitHub App under the signed-in personal account instead of an organization.",
    )
    parser.add_argument(
        "--app-name",
        default="issue-sync-portal-app",
        help="Display name for the new GitHub App (default: issue-sync-portal-app).",
    )
    parser.add_argument(
        "--web-host",
        default="github.com",
        help="GitHub web hostname (default: github.com; for Data Residency use <subdomain>.ghe.com).",
    )
    parser.add_argument(
        "--api-base",
        default="",
        help="GitHub API base URL (default: https://api.<web-host>).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8787,
        help="Local callback port on 127.0.0.1 (default: 8787).",
    )
    parser.add_argument(
        "--bind",
        choices=("127.0.0.1", "0.0.0.0"),
        default="127.0.0.1",
        help="Listen address. Use 0.0.0.0 only inside a container with a loopback-only published port.",
    )
    parser.add_argument(
        "--output-key",
        default="private-key.pem",
        help="Destination path for the downloaded private key PEM (default: private-key.pem).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting an existing file at --output-key.",
    )
    parser.add_argument(
        "--portal-url",
        default="https://example.com",
        help="Homepage URL recorded on the App (default: https://example.com).",
    )
    parser.add_argument(
        "--webhook-url",
        default="https://example.com/webhooks/github",
        help="Initial webhook URL (default: https://example.com/webhooks/github; updated automatically by terraform apply).",
    )
    return parser.parse_args()


def save_private_key(key_path: Path, pem: str, *, overwrite: bool) -> None:
    key_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{key_path.name}.", dir=key_path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(pem)
        if overwrite:
            os.replace(temp_path, key_path)
        else:
            os.link(temp_path, key_path)
    finally:
        temp_path.unlink(missing_ok=True)


def main() -> int:
    args = parse_args()

    if not args.user and not args.org.strip():
        print("Error: --org <ORG_NAME> を指定してください（個人アカウントの場合は --user）。", file=sys.stderr)
        return 1

    key_path = Path(args.output_key).expanduser().resolve()
    if key_path.exists() and not args.overwrite:
        print(
            f"Error: {key_path} は既に存在します。別パスを --output-key で指定するか、上書きする場合は --overwrite を付けてください。",
            file=sys.stderr,
        )
        return 1

    web_host = args.web_host.strip()
    if web_host.startswith("https://"):
        web_host = web_host[len("https://") :]
    elif web_host.startswith("http://"):
        web_host = web_host[len("http://") :]
    web_host = web_host.rstrip("/")
    api_base = args.api_base.strip().rstrip("/") or f"https://api.{web_host}"

    if args.user:
        action_url = f"https://{web_host}/settings/apps/new"
    else:
        org_slug = urllib.parse.quote(args.org.strip(), safe="")
        action_url = f"https://{web_host}/organizations/{org_slug}/settings/apps/new"

    redirect_url = f"http://127.0.0.1:{args.port}/callback"
    manifest = {
        "name": args.app_name,
        "url": args.portal_url,
        "hook_attributes": {"url": args.webhook_url, "active": False},
        "redirect_url": redirect_url,
        "public": False,
        "default_permissions": {
            "issues": "write",
            "pull_requests": "read",
            "metadata": "read",
        },
        "default_events": ["issues", "issue_comment", "milestone", "pull_request"],
    }
    state = secrets.token_hex(16)
    done = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            pass

        def do_GET(self) -> None:
            nonlocal done
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/":
                body = (
                    "<!doctype html><meta charset='utf-8'>"
                    f"<title>GitHub App 作成: {html.escape(args.app_name)}</title>"
                    "<div style='font-family:sans-serif;max-width:600px;margin:48px auto;line-height:1.6'>"
                    f"<h2>GitHub App「{html.escape(args.app_name)}」を作成</h2>"
                    "<p>権限: <code>Issues: Read and write</code>, "
                    "<code>Pull requests: Read-only</code>, <code>Metadata: Read-only</code><br>"
                    "イベント: <code>issues</code>, <code>issue_comment</code>, "
                    "<code>milestone</code>, <code>pull_request</code></p>"
                    f"<form method='post' action='{html.escape(action_url, quote=True)}'>"
                    f"<input type='hidden' name='manifest' value='{html.escape(json.dumps(manifest), quote=True)}'/>"
                    f"<input type='hidden' name='state' value='{html.escape(state, quote=True)}'/>"
                    "<button type='submit' style='padding:10px 18px;font-size:15px;cursor:pointer'>"
                    "GitHub で App を作成する"
                    "</button></form></div>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path == "/callback":
                qs = urllib.parse.parse_qs(parsed.query)
                if qs.get("state", [""])[0] != state:
                    self.send_error(400, "Invalid state")
                    return
                codes = qs.get("code", [])
                if not codes:
                    self.send_error(400, "Missing code")
                    return

                req = urllib.request.Request(
                    f"{api_base}/app-manifests/{urllib.parse.quote(codes[0], safe='')}/conversions",
                    method="POST",
                    headers={
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                        "User-Agent": "issue-synchronization-setup/1.0",
                    },
                )
                try:
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                except urllib.error.HTTPError as exc:
                    detail = exc.read().decode("utf-8", errors="replace")
                    self.send_error(502, f"GitHub API error (HTTP {exc.code})")
                    print(f"Error: Manifest conversion failed (HTTP {exc.code}): {detail}", file=sys.stderr)
                    return

                try:
                    save_private_key(key_path, data["pem"], overwrite=args.overwrite)
                except FileExistsError:
                    self.send_error(409, "Output key already exists")
                    print(
                        f"Error: {key_path} は既に存在するため秘密鍵を保存できませんでした。",
                        file=sys.stderr,
                    )
                    return

                print("=== GitHub App 作成完了 ===")
                print(f'github_app_id           = "{data["id"]}"')
                print(f'github_private_key_path = "{key_path}"')
                print(f"Install URL: {data['html_url']}/installations/new")
                print("※ Webhook Secret は出力しません（後の terraform apply が自動生成・更新します）。")

                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    "GitHub App の作成と秘密鍵の保存が完了しました。"
                    "ターミナルに表示された Install URL を開き、対象リポジトリ1つへインストールしてください。"
                    .encode("utf-8")
                )
                done = True
                return

            self.send_error(404)

    server = HTTPServer((args.bind, args.port), Handler)
    print(f"ブラウザで http://127.0.0.1:{args.port} を開き、作成ボタンを押してください（Ctrl+C で中断）...")
    try:
        while not done:
            server.handle_request()
    except KeyboardInterrupt:
        print("\n中断しました。", file=sys.stderr)
        return 130
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
