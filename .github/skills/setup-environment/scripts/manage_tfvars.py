#!/usr/bin/env python3
"""infrastructure/terraform.tfvars の内容確認・初期化・項目設定ヘルパー（標準ライブラリのみ）。

- 既定は読み取り専用の診断 (--inspect)。機密値は常にマスク表示する。
- 書き込み系 (--init / --set / --set-json / --sync-missing-keys) は --dry-run で変更内容のみ確認できる。
- 既存のコメント・他の項目は保持したまま対象項目だけ更新する。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

SENSITIVE = {"github_private_key", "github_webhook_secret", "github_token"}
PLACEHOLDERS = {
    "existing_cognito_user_pool_id": "ap-northeast-1_XXXXXXXXX",
    "existing_cognito_domain": "https://your-domain.auth.ap-northeast-1.amazoncognito.com",
    "github_repo_owner": "your-enterprise-org",
    "github_repo_name": "your-system-repository",
}
REQUIRED = ("github_repo_owner", "github_repo_name")
NAME_RE = re.compile(r"^[a-z0-9-]+$")
ASSIGN = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(.*)$")
HEREDOC = re.compile(r"^\s*<<-?([A-Za-z_][A-Za-z0-9_]*)\s*(?:#.*)?$")


def strip_comments(raw: str) -> str:
    out, in_str, i = [], False, 0
    while i < len(raw):
        ch = raw[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < len(raw):
                out.append(raw[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            out.append(ch)
        elif ch == "#":
            while i < len(raw) and raw[i] != "\n":
                i += 1
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def bracket_depth(raw: str) -> int:
    depth, in_str, i = 0, False, 0
    text = strip_comments(raw)
    while i < len(text):
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        i += 1
    return depth


def parse_value(raw: str) -> Any:
    lines = raw.splitlines()
    heredoc = HEREDOC.match(lines[0]) if lines else None
    if heredoc:
        return "\n".join(lines[1:-1])
    text = strip_comments(raw).strip()
    if text == "true":
        return True
    if text == "false":
        return False
    if re.fullmatch(r"-?[0-9]+", text):
        return int(text)
    if text.startswith(("\"", "[")):
        text = re.sub(r",\s*\]", "]", text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return text


def scan(text: str) -> tuple[list[str], dict[str, tuple[int, int, Any]]]:
    lines = text.splitlines()
    items: dict[str, tuple[int, int, Any]] = {}
    i = 0
    while i < len(lines):
        m = ASSIGN.match(lines[i])
        if m:
            key, raw, start = m.group(1), m.group(2), i
            heredoc = HEREDOC.match(raw)
            if heredoc:
                marker = heredoc.group(1)
                end = next(
                    (j for j in range(i + 1, len(lines)) if lines[j].strip() == marker),
                    None,
                )
                if end is None:
                    raise ValueError(f"{key}: heredoc terminator {marker} is missing")
                raw = "\n".join([raw, *lines[start + 1 : end + 1]])
                i = end
            else:
                while bracket_depth(raw) > 0 and i + 1 < len(lines):
                    i += 1
                    raw += "\n" + lines[i]
            items[key] = (start, i, parse_value(raw))
        i += 1
    return lines, items


def example_blocks(text: str) -> list[tuple[str, list[str], Any]]:
    """terraform.tfvars.example から (変数名, 直前コメント, 値) を順序付きで取得する。"""
    lines, items = scan(text)
    blocks = []
    for key, (start, _end, value) in sorted(items.items(), key=lambda kv: kv[1][0]):
        comments: list[str] = []
        j = start - 1
        while j >= 0 and lines[j].lstrip().startswith("#") and not set(lines[j].strip()) <= {"#", "-", "=", " "}:
            comments.insert(0, lines[j])
            j -= 1
        blocks.append((key, comments, value))
    return blocks


def terraform_defaults(text: str) -> dict[str, Any]:
    defaults: dict[str, Any] = {}
    variable_blocks = re.finditer(
        r'(?ms)^variable\s+"(?P<key>[A-Za-z_][A-Za-z0-9_]*)"\s*\{(?P<body>.*?)^\}',
        text,
    )
    for block in variable_blocks:
        lines = block.group("body").splitlines()
        for i, line in enumerate(lines):
            match = re.match(r"^\s*default\s*=\s*(.*)$", line)
            if not match:
                continue
            raw = match.group(1)
            while bracket_depth(raw) > 0 and i + 1 < len(lines):
                i += 1
                raw += "\n" + lines[i]
            defaults[block.group("key")] = parse_value(raw)
            break
    return defaults


def fmt(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(value, ensure_ascii=False)


def show(key: str, value: Any) -> str:
    if key in SENSITIVE:
        if value in ("", None):
            return '""（未設定）'
        return f'"********"（設定済み・{len(str(value))}文字）'
    return fmt(value)


def coerce(key: str, text: str, example_value: Any) -> Any:
    if isinstance(example_value, bool):
        if text.lower() not in ("true", "false"):
            raise ValueError(f"{key}: true / false で指定してください")
        return text.lower() == "true"
    if isinstance(example_value, int):
        return int(text)
    if isinstance(example_value, list):
        value = json.loads(text)
        if not isinstance(value, list):
            raise ValueError(f"{key}: JSON 配列で指定してください")
        return value
    return text


def classify(values: dict[str, Any], defaults: dict[str, Any], root: Path) -> list[tuple[str, str, str]]:
    rows = []

    def get(k: str) -> Any:
        return values[k] if k in values else defaults.get(k, "")

    for key in defaults:
        v = get(key)
        status, note = "OK", ""
        if key in REQUIRED and (key not in values or values[key] in ("", PLACEHOLDERS.get(key))):
            status, note = "要設定", "必須項目が未設定またはサンプル値のままです"
        elif key == "existing_cognito_user_pool_id":
            if v == PLACEHOLDERS[key]:
                status, note = "要設定", 'サンプル値のままです。既存 ID を設定するか、新規作成する場合は "" にしてください'
            elif v == "":
                status, note = "OK", "新規 Cognito User Pool を自動作成します"
        elif key == "existing_cognito_domain" and v == PLACEHOLDERS[key]:
            status, note = "要設定", 'サンプル値のままです。自動検出する場合は "" にしてください'
        elif key in ("project_name", "environment", "create_cognito_domain_prefix") and v and not NAME_RE.match(str(v)):
            status, note = "要設定", "半角英小文字・数字・ハイフンのみ使用できます"
        elif key == "github_private_key_path" and v:
            cands = [Path(str(v)).expanduser(), root / "infrastructure" / str(v), root / str(v)]
            if not any(c.is_file() for c in cands):
                status, note = "要設定", "秘密鍵ファイルが見つかりません"
        elif key == "allowed_cidrs" and v == []:
            status, note = "注意", "空配列のため IP 制限は無効です"
        elif key not in values:
            status, note = "未記載", "デフォルト値が適用されます"
        rows.append((key, status, note))

    app = [bool(get("github_app_id")), bool(get("github_installation_id")),
           bool(get("github_private_key_path") or get("github_private_key"))]
    if any(app) and not all(app):
        rows.append(("(GitHub App)", "要設定", "github_app_id / github_installation_id / 秘密鍵は3つセットで設定してください"))
    elif not any(app):
        rows.append(("(GitHub App)", "注意", "未設定です。AWS 基盤のみ先行構築され、GHEC 連携は後で再 apply が必要です"))
    return rows


def inspect(tfvars: Path, example: Path, variables: Path, root: Path) -> int:
    blocks = example_blocks(example.read_text(encoding="utf-8"))
    defaults = {k: v for k, _c, v in blocks}
    defaults.update(terraform_defaults(variables.read_text(encoding="utf-8")))
    if not tfvars.exists():
        print(f"[未作成] {tfvars} はまだありません。--init で {example.name} から作成できます。")
        print("必須項目: " + ", ".join(REQUIRED))
        return 0
    _lines, items = scan(tfvars.read_text(encoding="utf-8"))
    values = {k: v[2] for k, v in items.items()}
    unknown = [k for k in values if k not in defaults]
    print(f"対象: {tfvars}")
    for key, status, note in classify(values, defaults, root):
        shown = show(key, values[key]) if key in values else (show(key, defaults[key]) if key in defaults else "")
        print(f"[{status}] {key} = {shown}" + (f"  # {note}" if note else ""))
    for key in unknown:
        print(f"[注意] {key}: variables.tf に存在しない項目です")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="terraform.tfvars の確認・設定ヘルパー")
    ap.add_argument("--tfvars", default="infrastructure/terraform.tfvars")
    ap.add_argument("--example", default="infrastructure/terraform.tfvars.example")
    ap.add_argument("--variables", default="infrastructure/variables.tf")
    ap.add_argument("--inspect", action="store_true", help="内容を診断表示（既定）")
    ap.add_argument("--init", action="store_true", help="example から tfvars を新規作成")
    ap.add_argument("--force-reset", action="store_true", help="--init で既存ファイルを上書き")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--set-json", action="append", default=[], metavar="KEY=JSON")
    ap.add_argument("--sync-missing-keys", action="store_true", help="未記載の項目をコメント付きで追記")
    ap.add_argument("--dry-run", action="store_true", help="書き込まず変更内容のみ表示")
    args = ap.parse_args()

    tfvars, example, variables = Path(args.tfvars), Path(args.example), Path(args.variables)
    root = Path.cwd()
    if not example.is_file():
        print(f"Error: {example} が見つかりません", file=sys.stderr)
        return 1
    if not variables.is_file():
        print(f"Error: {variables} が見つかりません", file=sys.stderr)
        return 1

    mutating = args.init or args.set or args.set_json or args.sync_missing_keys
    if not mutating:
        return inspect(tfvars, example, variables, root)

    ex_text = example.read_text(encoding="utf-8")
    blocks = example_blocks(ex_text)
    example_values = {k: v for k, _c, v in blocks}
    terraform_values = terraform_defaults(variables.read_text(encoding="utf-8"))
    defaults = {**example_values, **terraform_values}

    if args.init and tfvars.exists() and not args.force_reset:
        print(f"Error: {tfvars} は既に存在します（上書きは --force-reset）", file=sys.stderr)
        return 1
    base = ex_text if (args.init or not tfvars.exists()) else tfvars.read_text(encoding="utf-8")
    lines, items = scan(base)

    updates: dict[str, Any] = {}
    try:
        for entry, as_json in [(e, False) for e in args.set] + [(e, True) for e in args.set_json]:
            key, sep, text = entry.partition("=")
            if not sep or key not in defaults:
                raise ValueError(f"不明な項目または形式不正: {entry.split('=')[0]}")
            updates[key] = json.loads(text) if as_json else coerce(key, text, example_values[key])
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    changes: list[str] = []
    if args.init:
        changes.append(f"新規作成: {tfvars}（{example.name} をコピー）")
    for key, new in updates.items():
        old = items[key][2] if key in items else defaults[key]
        changes.append(f"{key}: {show(key, old)} -> {show(key, new)}")

    # 後ろの行から置換して行番号のずれを防ぐ
    appended: list[str] = []
    for key, new in sorted(updates.items(), key=lambda kv: -(items[kv[0]][0] if kv[0] in items else -1)):
        if key in items:
            s, e, _ = items[key]
            lines[s:e + 1] = [f"{key} = {fmt(new)}"]
        else:
            comments = next(c for k, c, _v in blocks if k == key)
            appended += [""] + comments + [f"{key} = {fmt(new)}"]
    if args.sync_missing_keys:
        for key, comments, value in blocks:
            if key not in items and key not in updates and key in terraform_values:
                default = terraform_values[key]
                appended += [""] + comments + [f"{key} = {fmt(default)}"]
                changes.append(f"追記: {key} = {show(key, default)}")
    lines += appended

    for c in changes:
        print(c)
    if not changes:
        print("変更はありません。")
    if args.dry_run:
        print("(dry-run: ファイルは変更していません)")
        return 0
    tfvars.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{tfvars.name}.", suffix=".tmp", dir=tfvars.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        os.replace(tmp, tfvars)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"更新しました: {tfvars}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
