"""Validation of dynamic category form inputs and conversion to GitHub Issue Markdown."""

from __future__ import annotations

import re
from typing import Any

from app.config import CategorySchema, FormFieldSchema
from app.domain import AttachmentMeta, ValidationError

PORTAL_ORIGIN_MARKER = "<!-- portal-origin: portal -->"
PORTAL_REQUEST_MARKER_PREFIX = "<!-- portal-request-id:"
PORTAL_COMMENT_MARKER_PREFIX = "<!-- portal-comment-id:"
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_form_answers(category: CategorySchema, answers: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize form answers against the category field definitions."""
    normalized: dict[str, Any] = {}
    allowed_ids = {f.id for f in category.fields}

    unknown = set(answers.keys()) - allowed_ids
    if unknown:
        raise ValidationError(f"未定義の入力項目が含まれています: {', '.join(sorted(unknown))}")

    for field_def in category.fields:
        raw_val = answers.get(field_def.id)
        normalized[field_def.id] = _validate_single_field(field_def, raw_val)

    return normalized


def _validate_single_field(field_def: FormFieldSchema, raw_val: Any) -> Any:
    ftype = field_def.type

    if ftype in ("text", "textarea"):
        text_val = "" if raw_val is None else str(raw_val).strip()
        if field_def.required and not text_val:
            raise ValidationError(f"「{field_def.label}」は必須項目です。")
        return text_val

    if ftype == "select":
        text_val = "" if raw_val is None else str(raw_val).strip()
        if field_def.required and not text_val:
            raise ValidationError(f"「{field_def.label}」を選択してください。")
        if text_val and field_def.options and text_val not in field_def.options:
            raise ValidationError(f"「{field_def.label}」の選択値が不正です: {text_val}")
        return text_val

    if ftype == "checkboxes":
        if raw_val is None or raw_val == "":
            selected: list[str] = []
        elif isinstance(raw_val, list):
            selected = [str(v).strip() for v in raw_val if str(v).strip()]
        else:
            raise ValidationError(f"「{field_def.label}」は配列形式で指定してください。")
        if field_def.required and not selected:
            raise ValidationError(f"「{field_def.label}」を1つ以上選択してください。")
        if field_def.options:
            invalid = [v for v in selected if v not in field_def.options]
            if invalid:
                raise ValidationError(
                    f"「{field_def.label}」の選択値が不正です: {', '.join(invalid)}"
                )
        return selected

    if ftype == "date":
        text_val = "" if raw_val is None else str(raw_val).strip()
        if field_def.required and not text_val:
            raise ValidationError(f"「{field_def.label}」は必須項目です。")
        if text_val and not DATE_PATTERN.match(text_val):
            raise ValidationError(
                f"「{field_def.label}」は YYYY-MM-DD 形式で入力してください。"
            )
        return text_val

    raise ValidationError(f"未対応のフィールド種別です: {ftype}")


def render_customer_markdown(
    category: CategorySchema,
    normalized_answers: dict[str, Any],
) -> str:
    """Render clean Markdown shown to customers (without internal metadata markers)."""
    sections: list[str] = []
    for field_def in category.fields:
        val = normalized_answers.get(field_def.id)
        sections.append(f"### {field_def.label}")
        if field_def.type == "checkboxes":
            if val:
                for opt in val:
                    sections.append(f"- [x] {opt}")
            else:
                sections.append("_（未選択）_")
        else:
            sections.append(str(val) if val else "_（未入力）_")
        sections.append("")
    return "\n".join(sections).strip()


def render_github_issue_markdown(
    *,
    request_id: str,
    category: CategorySchema,
    normalized_answers: dict[str, Any],
    created_by_name: str,
    created_by_email: str,
    created_at: str,
    attachments: list[AttachmentMeta],
    portal_base_url: str = "",
) -> str:
    """Render full GitHub Issue Markdown body with metadata table, answers, and attachments."""
    customer_md = render_customer_markdown(category, normalized_answers)
    portal_link = (
        f"{portal_base_url.rstrip('/')}/requests?id={request_id}"
        if portal_base_url
        else f"Request ID: `{request_id}`"
    )

    lines: list[str] = [
        PORTAL_ORIGIN_MARKER,
        f"{PORTAL_REQUEST_MARKER_PREFIX} {request_id} -->",
        "## ユーザー要望ポータルからの起票",
        "",
        "| 項目 | 内容 |",
        "| :--- | :--- |",
        f"| **要望ID** | `{request_id}` |",
        f"| **カテゴリ** | {category.name} (`{category.github_label}`) |",
        f"| **起票者** | {created_by_name} (`{created_by_email}`) |",
        f"| **起票日時** | {created_at} |",
        f"| **ポータル参照** | {portal_link} |",
        "",
        "---",
        "",
        customer_md,
    ]

    if attachments:
        lines.extend(["", "---", "", "### 添付ファイル"])
        for att in attachments:
            if portal_base_url:
                url = f"{portal_base_url.rstrip('/')}/requests?id={request_id}#attachment-{att.attachment_id}"
                lines.append(f"- [{att.filename}]({url}) (`{att.content_type}`)")
            else:
                lines.append(f"- `{att.filename}` (ID: `{att.attachment_id}`, `{att.content_type}`)")

    lines.extend(
        [
            "",
            "---",
            "> 💡 **開発者向けメモ**: このIssue上でユーザーへ返信する場合は、コメント先頭に `/public` または `[ユーザー共有]` を付けて投稿してください（付いていないコメントは社内専用となりユーザーへは公開されません）。",
        ]
    )
    return "\n".join(lines)


def render_github_customer_comment(
    *,
    comment_id: str,
    request_id: str,
    author_name: str,
    author_email: str,
    body: str,
    attachments: list[AttachmentMeta],
    portal_base_url: str = "",
) -> str:
    """Format a customer comment posted via the portal into a GitHub Issue comment."""
    lines = [
        f"{PORTAL_COMMENT_MARKER_PREFIX} {comment_id} -->",
        f"**ユーザーコメント** — {author_name} (`{author_email}`)",
        "",
        body.strip(),
    ]
    if attachments:
        lines.extend(["", "**添付ファイル:**"])
        for att in attachments:
            if portal_base_url:
                url = f"{portal_base_url.rstrip('/')}/requests?id={request_id}#attachment-{att.attachment_id}"
                lines.append(f"- [{att.filename}]({url})")
            else:
                lines.append(f"- `{att.filename}` (ID: `{att.attachment_id}`)")
    return "\n".join(lines)


def is_portal_origin_issue(issue_body: str | None) -> bool:
    if not issue_body:
        return False
    return PORTAL_ORIGIN_MARKER in issue_body


def extract_portal_request_id(issue_body: str | None) -> str | None:
    if not issue_body:
        return None
    m = re.search(r"<!--\s*portal-request-id:\s*([A-Za-z0-9_-]+)\s*-->", issue_body)
    return m.group(1) if m else None


def is_portal_echo_comment(comment_body: str | None) -> bool:
    if not comment_body:
        return False
    return PORTAL_COMMENT_MARKER_PREFIX in comment_body
