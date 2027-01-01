#!/usr/bin/env python3
"""Verify and configure GitHub Enterprise Cloud App Webhook and repository labels.

Uses only the Python 3 standard library plus the `openssl` CLI so no extra pip
packages are required on the operator machine.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.config import load_portal_config  # noqa: E402

CATEGORY_COLORS = ["1F883D", "CF222E", "8250DF", "0E8A16", "5319E7"]
STATUS_COLORS = ["BF8700", "0550AE", "BC4C00", "116329", "6E7781"]
REQUIRED_EVENTS = ("issues", "issue_comment", "milestone", "pull_request")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _materialize_key_file(key_path: str, key_pem: str) -> tuple[Path, bool]:
    """Return (path_to_pem, should_delete_after_use)."""
    if key_pem.strip():
        fd, tmp_name = tempfile.mkstemp(prefix="gh_app_key_", suffix=".pem")
        try:
            os.chmod(tmp_name, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(key_pem)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return Path(tmp_name), True

    resolved = Path(key_path).expanduser()
    if not resolved.is_file():
        raise FileNotFoundError(f"秘密鍵ファイルが見つかりません: {resolved}")
    return resolved, False


def _validate_private_key(pem_file: Path) -> None:
    res = subprocess.run(
        ["openssl", "pkey", "-in", str(pem_file), "-noout"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip()
        raise ValueError(f"秘密鍵 (.pem) の形式が不正です: {detail}")


def _generate_app_jwt(app_id: str, pem_file: Path) -> str:
    _validate_private_key(pem_file)
    now = int(time.time())
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = b64url(
        json.dumps({"iat": now - 60, "exp": now + 300, "iss": app_id}, separators=(",", ":")).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    res = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(pem_file)],
        input=signing_input,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"openssl での RS256 JWT 署名に失敗しました: {detail}")
    return f"{header}.{payload}.{b64url(res.stdout)}"


def _api_request(
    api_base: str,
    method: str,
    path: str,
    token: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    url = f"{api_base.rstrip('/')}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "issue-synchronization-setup/1.0",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body: Any = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            body = raw
        return exc.code, body


def _mint_installation_token(api_base: str, app_jwt: str, installation_id: str) -> str:
    status, data = _api_request(
        api_base,
        "POST",
        f"/app/installations/{installation_id}/access_tokens",
        app_jwt,
        {},
    )
    if status not in (200, 201) or not isinstance(data, dict) or "token" not in data:
        raise RuntimeError(f"Installation Token 取得失敗 (HTTP {status}): {data}")
    return str(data["token"])


def _desired_labels(config_dir: Path) -> list[tuple[str, str, str]]:
    cfg = load_portal_config(config_dir)
    labels: list[tuple[str, str, str]] = [
        (cfg.portal_label, "0969DA", "【必須】ユーザー公開ホワイトリスト")
    ]
    for idx, cat in enumerate(cfg.categories):
        labels.append(
            (cat.github_label, CATEGORY_COLORS[idx % len(CATEGORY_COLORS)], f"カテゴリ：{cat.name}")
        )
    for idx, (lbl, mapping) in enumerate(cfg.status_label_mapping.items()):
        labels.append(
            (lbl, STATUS_COLORS[idx % len(STATUS_COLORS)], f"進行ステータス：{mapping.label}")
        )
    return labels


def _sync_labels(api_base: str, repo: str, token: str, config_dir: Path) -> None:
    labels = _desired_labels(config_dir)
    for name, color, desc in labels:
        body = {"name": name, "color": color, "description": desc}
        status, data = _api_request(api_base, "POST", f"/repos/{repo}/labels", token, body)
        if status in (200, 201):
            print(f"[OK] Label created: {name}")
            continue
        if status == 422:
            encoded = urllib.parse.quote(name, safe="")
            p_status, p_data = _api_request(
                api_base,
                "PATCH",
                f"/repos/{repo}/labels/{encoded}",
                token,
                {"new_name": name, "color": color, "description": desc},
            )
            if p_status in (200, 201):
                print(f"[OK] Label updated: {name}")
                continue
            raise RuntimeError(f"ラベル更新失敗 ({name}, HTTP {p_status}): {p_data}")
        raise RuntimeError(f"ラベル作成失敗 ({name}, HTTP {status}): {data}")


def _verify_only(
    api_base: str,
    owner: str,
    repo_name: str,
    app_id: str,
    installation_id: str,
    key_path: str,
    key_pem: str,
    github_token: str,
) -> int:
    repo = f"{owner}/{repo_name}"
    has_key = bool(key_path.strip() or key_pem.strip())

    if not app_id and not has_key:
        if github_token:
            status, data = _api_request(api_base, "GET", f"/repos/{repo}", github_token)
            if status == 200:
                print(f"[OK] github_token でリポジトリ {repo} へのアクセスを確認しました。")
                return 0
            print(f"[NG] github_token でリポジトリ {repo} にアクセスできませんでした (HTTP {status}): {data}", file=sys.stderr)
            return 1
        print("[WARN] GitHub App 認証情報および github_token が未設定です。")
        return 0

    if not app_id or not has_key:
        print("[NG] github_app_id と github_private_key_path（または github_private_key）はセットで設定してください。", file=sys.stderr)
        return 1

    pem_file, should_delete = _materialize_key_file(key_path, key_pem)
    try:
        app_jwt = _generate_app_jwt(app_id, pem_file)
    finally:
        if should_delete:
            try:
                pem_file.unlink()
            except OSError:
                pass

    failed = False
    status, app_info = _api_request(api_base, "GET", "/app", app_jwt)
    if status != 200 or not isinstance(app_info, dict):
        print(f"[NG] GitHub App 認証に失敗しました (HTTP {status}): {app_info}", file=sys.stderr)
        return 1

    app_name = app_info.get("name") or app_info.get("slug") or app_id
    print(f"[OK] GitHub App 認証成功: {app_name} (ID: {app_info.get('id', app_id)})")

    permissions = app_info.get("permissions") or {}
    if permissions.get("issues") == "write":
        print("[OK] GitHub App 権限: issues = write")
    else:
        print(
            f"[NG] GitHub App の Repository permissions で Issues を 'Read and write' にしてください (現在: {permissions.get('issues')})",
            file=sys.stderr,
        )
        failed = True

    if permissions.get("pull_requests") == "read":
        print("[OK] GitHub App 権限: pull_requests = read")
    else:
        print(
            "[NG] GitHub App の Repository permissions で Pull requests を 'Read-only' にしてください "
            f"(現在: {permissions.get('pull_requests')})",
            file=sys.stderr,
        )
        failed = True

    events = set(app_info.get("events") or [])
    missing_events = [e for e in REQUIRED_EVENTS if e not in events]
    if not missing_events:
        print(f"[OK] GitHub App Webhook イベント: {', '.join(REQUIRED_EVENTS)}")
    else:
        print(
            f"[NG] GitHub App で必須 Webhook イベントが未購読です: {', '.join(missing_events)}",
            file=sys.stderr,
        )
        failed = True

    inst_status, inst_data = _api_request(api_base, "GET", f"/repos/{repo}/installation", app_jwt)
    if inst_status == 404:
        print(
            f"[NG] GitHub App が対象リポジトリ {repo} にインストールされていません。"
            "GitHub の App 設定画面から Install App を実行し、対象リポジトリを追加してください。",
            file=sys.stderr,
        )
        return 1
    if inst_status != 200 or not isinstance(inst_data, dict):
        print(f"[NG] Installation 情報の取得に失敗しました (HTTP {inst_status}): {inst_data}", file=sys.stderr)
        return 1

    detected_id = str(inst_data["id"])
    if not installation_id:
        print(
            f"[NG] github_installation_id が未設定です。"
            f'検出された Installation ID: github_installation_id = "{detected_id}" を terraform.tfvars に設定してください。',
            file=sys.stderr,
        )
        return 1
    if installation_id != detected_id:
        print(
            f"[NG] github_installation_id が一致しません (設定値: {installation_id}, 検出値: {detected_id})。"
            f'terraform.tfvars を github_installation_id = "{detected_id}" に修正してください。',
            file=sys.stderr,
        )
        return 1

    print(f"[OK] GitHub App Installation ID 一致: {detected_id} ({repo})")

    installation_permissions = inst_data.get("permissions") or {}
    if installation_permissions.get("issues") == "write":
        print("[OK] Installation 権限: issues = write")
    else:
        print(
            "[NG] Installation に issues: write が付与されていません。"
            "GitHub App の権限変更を対象リポジトリへ適用してください。",
            file=sys.stderr,
        )
        failed = True
    if installation_permissions.get("pull_requests") == "read":
        print("[OK] Installation 権限: pull_requests = read")
    else:
        print(
            "[NG] Installation に pull_requests: read が付与されていません。"
            "GitHub App の権限変更を対象リポジトリへ適用してください。",
            file=sys.stderr,
        )
        failed = True

    try:
        inst_token = _mint_installation_token(api_base, app_jwt, detected_id)
    except Exception as exc:
        print(f"[NG] {exc}", file=sys.stderr)
        return 1

    repo_status, repo_data = _api_request(api_base, "GET", f"/repos/{repo}", inst_token)
    if repo_status != 200:
        print(f"[NG] Installation Token でリポジトリ {repo} にアクセスできませんでした (HTTP {repo_status}): {repo_data}", file=sys.stderr)
        return 1

    print(f"[OK] リポジトリ {repo} へのアクセス確認完了")
    return 1 if failed else 0


def _print_installation_id(
    api_base: str,
    owner: str,
    repo_name: str,
    app_id: str,
    key_path: str,
    key_pem: str,
) -> int:
    """apply 前に Installation ID だけを標準出力へ出力する（他は stderr）。"""
    if not app_id or not (key_path.strip() or key_pem.strip()):
        print("[NG] github_app_id と秘密鍵 (.pem) が必要です。", file=sys.stderr)
        return 1
    pem_file, should_delete = _materialize_key_file(key_path, key_pem)
    try:
        app_jwt = _generate_app_jwt(app_id, pem_file)
    finally:
        if should_delete:
            try:
                pem_file.unlink()
            except OSError:
                pass
    status, data = _api_request(api_base, "GET", f"/repos/{owner}/{repo_name}/installation", app_jwt)
    if status == 404:
        print(f"[NG] GitHub App が {owner}/{repo_name} にインストールされていません。", file=sys.stderr)
        return 1
    if status != 200 or not isinstance(data, dict):
        print(f"[NG] Installation 情報の取得に失敗しました (HTTP {status}): {data}", file=sys.stderr)
        return 1
    print(str(data["id"]))
    return 0


def _apply_config(
    api_base: str,
    owner: str,
    repo_name: str,
    app_id: str,
    installation_id: str,
    key_path: str,
    key_pem: str,
    github_token: str,
    webhook_url: str,
    webhook_secret: str,
    config_dir: Path,
) -> int:
    repo = f"{owner}/{repo_name}"
    has_key = bool(key_path.strip() or key_pem.strip())
    has_app_creds = bool(app_id and installation_id and has_key)

    if not has_app_creds and not github_token:
        print(
            "[SKIP] GitHub App 認証情報および github_token が未設定のため、"
            "GHEC ラベル同期と Webhook 自動設定をスキップしました。"
            "設定後に再度 terraform apply を実行すると自動反映されます。"
        )
        return 0

    label_token = github_token
    if has_app_creds:
        pem_file, should_delete = _materialize_key_file(key_path, key_pem)
        try:
            app_jwt = _generate_app_jwt(app_id, pem_file)
        finally:
            if should_delete:
                try:
                    pem_file.unlink()
                except OSError:
                    pass

        if webhook_url:
            hook_payload: dict[str, Any] = {
                "url": webhook_url,
                "content_type": "json",
                "insecure_ssl": "0",
            }
            if webhook_secret:
                hook_payload["secret"] = webhook_secret
            status, data = _api_request(api_base, "PATCH", "/app/hook/config", app_jwt, hook_payload)
            if status not in (200, 201):
                raise RuntimeError(f"Webhook 設定更新失敗 (HTTP {status}): {data}")
            print(f"[OK] GitHub App Webhook URL/Secret updated: {webhook_url}")
        else:
            print("[SKIP] WEBHOOK_URL 未指定のため Webhook 設定更新をスキップしました。")

        label_token = _mint_installation_token(api_base, app_jwt, installation_id)
    elif webhook_url:
        print(
            "[SKIP] github_token のみが指定されているため GitHub App Webhook 自動更新はスキップしました（ラベル同期のみ実行します）。"
        )

    _sync_labels(api_base, repo, label_token, config_dir)
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify or configure GitHub Enterprise Cloud App Webhook and labels."
    )
    parser.add_argument(
        "--api-base-url",
        default=os.getenv("GITHUB_API_BASE_URL", "https://api.github.com"),
    )
    parser.add_argument("--repo-owner", default=os.getenv("GITHUB_REPO_OWNER", ""))
    parser.add_argument("--repo-name", default=os.getenv("GITHUB_REPO_NAME", ""))
    parser.add_argument("--app-id", default=os.getenv("GITHUB_APP_ID", ""))
    parser.add_argument("--installation-id", default=os.getenv("GITHUB_INSTALLATION_ID", ""))
    parser.add_argument("--private-key-path", default=os.getenv("GITHUB_PRIVATE_KEY_PATH", ""))
    parser.add_argument("--private-key", default=os.getenv("GITHUB_PRIVATE_KEY", ""))
    parser.add_argument("--github-token", default=os.getenv("GITHUB_TOKEN", ""))
    parser.add_argument("--webhook-url", default=os.getenv("WEBHOOK_URL", ""))
    parser.add_argument("--webhook-secret", default=os.getenv("WEBHOOK_SECRET", ""))
    parser.add_argument("--config-dir", default=str(ROOT_DIR / "config"))
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument(
        "--print-installation-id",
        action="store_true",
        help="Installation ID のみを標準出力へ出力する（terraform apply 前の tfvars 設定用）",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    owner = args.repo_owner.strip()
    repo_name = args.repo_name.strip()
    if not owner or not repo_name:
        print("[NG] GITHUB_REPO_OWNER と GITHUB_REPO_NAME は必須です。", file=sys.stderr)
        return 1

    try:
        if args.print_installation_id:
            return _print_installation_id(
                api_base=args.api_base_url.strip(),
                owner=owner,
                repo_name=repo_name,
                app_id=args.app_id.strip(),
                key_path=args.private_key_path.strip(),
                key_pem=args.private_key,
            )
        if args.verify_only:
            return _verify_only(
                api_base=args.api_base_url.strip(),
                owner=owner,
                repo_name=repo_name,
                app_id=args.app_id.strip(),
                installation_id=args.installation_id.strip(),
                key_path=args.private_key_path.strip(),
                key_pem=args.private_key,
                github_token=args.github_token.strip(),
            )
        return _apply_config(
            api_base=args.api_base_url.strip(),
            owner=owner,
            repo_name=repo_name,
            app_id=args.app_id.strip(),
            installation_id=args.installation_id.strip(),
            key_path=args.private_key_path.strip(),
            key_pem=args.private_key,
            github_token=args.github_token.strip(),
            webhook_url=args.webhook_url.strip(),
            webhook_secret=args.webhook_secret,
            config_dir=Path(args.config_dir),
        )
    except Exception as exc:
        print(f"[NG] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
