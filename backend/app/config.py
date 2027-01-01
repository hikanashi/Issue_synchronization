"""Configuration loader for categories schema and runtime environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class FormFieldSchema:
    id: str
    label: str
    type: str  # text | textarea | select | checkboxes | date
    required: bool = False
    placeholder: str = ""
    options: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CategorySchema:
    id: str
    name: str
    description: str
    github_label: str
    fields: list[FormFieldSchema] = field(default_factory=list)


@dataclass(frozen=True)
class StatusMapping:
    github_label: str
    id: str
    label: str


@dataclass(frozen=True)
class PortalConfig:
    portal_label: str
    public_comment_prefixes: list[str]
    status_label_mapping: dict[str, StatusMapping]
    categories: list[CategorySchema]

    def get_category(self, category_id: str) -> CategorySchema | None:
        for cat in self.categories:
            if cat.id == category_id:
                return cat
        return None

    def get_category_by_label(self, labels: list[str]) -> CategorySchema | None:
        label_set = set(labels)
        for cat in self.categories:
            if cat.github_label in label_set:
                return cat
        return None

    def resolve_status_from_labels(
        self,
        labels: list[str],
        github_state: str,
        github_state_reason: str | None = None,
        pr_merged: bool = False,
    ) -> str:
        """Issue のステータスを解決する。

        - クローズ時: 紐づく PR がマージ済み、または status:released ラベルありの場合のみ「リリース済」、それ以外は「リリースなし」。
        - オープン時: 複数の status ラベルがあれば portal.yaml の後方定義を優先する。
        """
        if github_state == "closed":
            if pr_merged or "status:released" in set(labels):
                return "released"
            return "not_planned"
        label_set = set(labels)
        for gh_label, mapping in reversed(list(self.status_label_mapping.items())):
            if gh_label in label_set:
                return mapping.id
        return "open"


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: os.getenv("ENV", "production"))
    allow_dev_auth: bool = field(
        default_factory=lambda: os.getenv("ALLOW_DEV_AUTH", "false").lower() == "true"
        or os.getenv("ENV", "production") == "local"
    )
    auto_bootstrap_storage: bool = field(
        default_factory=lambda: os.getenv("AUTO_BOOTSTRAP_STORAGE", "false").lower() == "true"
    )
    aws_region: str = field(default_factory=lambda: os.getenv("AWS_REGION", "ap-northeast-1"))
    ddb_endpoint_url: str = field(default_factory=lambda: os.getenv("DDB_ENDPOINT_URL", ""))
    s3_endpoint_url: str = field(default_factory=lambda: os.getenv("S3_ENDPOINT_URL", ""))
    s3_public_endpoint_url: str = field(
        default_factory=lambda: os.getenv("S3_PUBLIC_ENDPOINT_URL", "")
    )
    categories_config_path: str = field(
        default_factory=lambda: os.getenv(
            "CATEGORIES_CONFIG_PATH",
            str(Path(__file__).resolve().parents[2] / "config"),
        )
    )
    ddb_requests_table: str = field(
        default_factory=lambda: os.getenv("DDB_REQUESTS_TABLE", "issue-sync-requests")
    )
    ddb_comments_table: str = field(
        default_factory=lambda: os.getenv("DDB_COMMENTS_TABLE", "issue-sync-comments")
    )
    ddb_milestones_table: str = field(
        default_factory=lambda: os.getenv("DDB_MILESTONES_TABLE", "issue-sync-milestones")
    )
    s3_attachments_bucket: str = field(
        default_factory=lambda: os.getenv("S3_ATTACHMENTS_BUCKET", "issue-sync-attachments")
    )
    presign_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("PRESIGN_TTL_SECONDS", "900"))
    )
    max_attachment_bytes: int = field(
        default_factory=lambda: int(os.getenv("MAX_ATTACHMENT_BYTES", str(10 * 1024 * 1024)))
    )
    github_api_base_url: str = field(
        default_factory=lambda: os.getenv("GITHUB_API_BASE_URL", "https://api.github.com")
    )
    github_repo_owner: str = field(default_factory=lambda: os.getenv("GITHUB_REPO_OWNER", ""))
    github_repo_name: str = field(default_factory=lambda: os.getenv("GITHUB_REPO_NAME", ""))
    github_static_token: str = field(
        default_factory=lambda: os.getenv("GITHUB_STATIC_TOKEN", "")
    )
    webhook_secret_override: str = field(
        default_factory=lambda: os.getenv("WEBHOOK_SECRET_OVERRIDE", "")
    )
    ssm_github_app_id_param: str = field(
        default_factory=lambda: os.getenv("SSM_GITHUB_APP_ID_PARAM", "/issue-sync/github_app_id")
    )
    ssm_github_installation_id_param: str = field(
        default_factory=lambda: os.getenv(
            "SSM_GITHUB_INSTALLATION_ID_PARAM", "/issue-sync/github_installation_id"
        )
    )
    ssm_github_private_key_param: str = field(
        default_factory=lambda: os.getenv(
            "SSM_GITHUB_PRIVATE_KEY_PARAM", "/issue-sync/github_private_key"
        )
    )
    ssm_webhook_secret_param: str = field(
        default_factory=lambda: os.getenv("SSM_WEBHOOK_SECRET_PARAM", "/issue-sync/webhook_secret")
    )
    ssm_origin_verify_param: str = field(
        default_factory=lambda: os.getenv("SSM_ORIGIN_VERIFY_PARAM", "")
    )
    origin_verify_secret_override: str = field(
        default_factory=lambda: os.getenv("ORIGIN_VERIFY_SECRET_OVERRIDE", "")
    )
    portal_base_url: str = field(default_factory=lambda: os.getenv("PORTAL_BASE_URL", ""))
    cors_allow_origins: list[str] = field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv("CORS_ALLOW_ORIGINS", "*").split(",")
            if o.strip()
        ]
    )


def _minimal_yaml_load(text: str) -> dict[str, Any]:
    """Fallback indentation-based YAML parser for config YAML files when PyYAML is unavailable."""
    lines: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        stripped = raw_line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(stripped)
        lines.append((indent, stripped))

    def parse_scalar(val: str) -> Any:
        val = val.strip()
        if val == "[]":
            return []
        if val == "{}":
            return {}
        if (val.startswith('"') and val.endswith('"')) or (
            val.startswith("'") and val.endswith("'")
        ):
            inner = val[1:-1]
            return inner.replace("\\n", "\n").replace('\\"', '"')
        if val == "true":
            return True
        if val == "false":
            return False
        if val.isdigit():
            return int(val)
        return val

    def split_key_value(line: str) -> tuple[str, str] | None:
        in_quote: str | None = None
        escaped = False
        for i, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if ch == "\\":
                escaped = True
                continue
            if in_quote:
                if ch == in_quote:
                    in_quote = None
                continue
            if ch in ('"', "'"):
                in_quote = ch
                continue
            if ch == ":":
                return line[:i], line[i + 1 :]
        return None

    def parse_block(idx: int, expected_indent: int) -> tuple[Any, int]:
        if idx >= len(lines):
            return {}, idx
        is_list = lines[idx][1].startswith("- ") or lines[idx][1] == "-"
        if is_list:
            items: list[Any] = []
            while idx < len(lines):
                indent, content = lines[idx]
                if indent < expected_indent:
                    break
                if indent > expected_indent or not content.startswith("-"):
                    break
                after_dash = content[1:].strip()
                idx += 1
                if not after_dash:
                    child, idx = parse_block(idx, indent + 2)
                    items.append(child)
                else:
                    kv = split_key_value(after_dash)
                    if kv is not None:
                        k_raw, rest_raw = kv
                        k = parse_scalar(k_raw)
                        rest = rest_raw.strip()
                        obj: dict[str, Any] = {}
                        if rest:
                            obj[k] = parse_scalar(rest)
                        else:
                            child, idx = parse_block(idx, indent + 4)
                            obj[k] = child
                        if idx < len(lines) and lines[idx][0] > indent:
                            more, idx = parse_block(idx, lines[idx][0])
                            if isinstance(more, dict):
                                obj.update(more)
                        items.append(obj)
                    else:
                        items.append(parse_scalar(after_dash))
            return items, idx
        else:
            mapping: dict[str, Any] = {}
            while idx < len(lines):
                indent, content = lines[idx]
                if indent < expected_indent:
                    break
                if indent > expected_indent or content.startswith("-"):
                    break
                kv = split_key_value(content)
                if kv is None:
                    idx += 1
                    continue
                k_raw, rest_raw = kv
                key = str(parse_scalar(k_raw))
                rest = rest_raw.strip()
                idx += 1
                if rest:
                    mapping[key] = parse_scalar(rest)
                else:
                    if idx < len(lines) and lines[idx][0] > indent:
                        child, idx = parse_block(idx, lines[idx][0])
                        mapping[key] = child
                    else:
                        mapping[key] = None
            return mapping, idx

    parsed, _ = parse_block(0, 0)
    return parsed if isinstance(parsed, dict) else {}


def load_raw_yaml(path: str | Path) -> dict[str, Any]:
    content = Path(path).read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(content)
        return data if isinstance(data, dict) else {}
    except ImportError:
        return _minimal_yaml_load(content)


def _parse_category_dict(cat: dict[str, Any]) -> CategorySchema:
    fields = [
        FormFieldSchema(
            id=str(f["id"]),
            label=str(f["label"]),
            type=str(f.get("type", "text")),
            required=bool(f.get("required", False)),
            placeholder=str(f.get("placeholder", "")),
            options=[str(o) for o in (f.get("options") or [])],
        )
        for f in (cat.get("fields") or [])
    ]
    return CategorySchema(
        id=str(cat["id"]),
        name=str(cat["name"]),
        description=str(cat.get("description", "")),
        github_label=str(cat["github_label"]),
        fields=fields,
    )


def _validate_unique_categories(categories: list[CategorySchema]) -> None:
    seen_ids: set[str] = set()
    seen_labels: set[str] = set()
    for cat in categories:
        if cat.id in seen_ids:
            raise ValueError(f"Duplicate category id found: {cat.id}")
        if cat.github_label in seen_labels:
            raise ValueError(f"Duplicate category github_label found: {cat.github_label}")
        seen_ids.add(cat.id)
        seen_labels.add(cat.github_label)


def load_portal_config(path: str | Path) -> PortalConfig:
    target = Path(path)

    if target.is_dir():
        portal_file = target / "portal.yaml"
        raw_portal = load_raw_yaml(portal_file) if portal_file.is_file() else {}

        categories_dir = target / "categories"
        if categories_dir.is_dir():
            category_files = [
                p
                for p in categories_dir.iterdir()
                if p.is_file() and p.suffix in (".yaml", ".yml")
            ]
        else:
            category_files = [
                p
                for p in target.iterdir()
                if p.is_file()
                and p.suffix in (".yaml", ".yml")
                and p.name != "portal.yaml"
            ]

        sortable_categories: list[tuple[int, str, dict[str, Any]]] = []
        for file_path in category_files:
            raw_cat = load_raw_yaml(file_path)
            if not raw_cat:
                continue
            order = int(raw_cat.get("order", 999))
            sortable_categories.append((order, file_path.name, raw_cat))

        sortable_categories.sort(key=lambda item: (item[0], item[1]))
        categories = [_parse_category_dict(item[2]) for item in sortable_categories]
        _validate_unique_categories(categories)
    else:
        raw_portal = load_raw_yaml(target)
        categories = [_parse_category_dict(cat) for cat in (raw_portal.get("categories") or [])]
        _validate_unique_categories(categories)

    portal_label = str(raw_portal.get("portal_label", "customer-portal"))
    prefixes = [
        str(p) for p in raw_portal.get("public_comment_prefixes", ["/public", "[ユーザー共有]"])
    ]

    status_map: dict[str, StatusMapping] = {}
    for gh_label, info in (raw_portal.get("status_label_mapping") or {}).items():
        if isinstance(info, dict):
            status_map[str(gh_label)] = StatusMapping(
                github_label=str(gh_label),
                id=str(info.get("id", gh_label)),
                label=str(info.get("label", gh_label)),
            )

    return PortalConfig(
        portal_label=portal_label,
        public_comment_prefixes=prefixes,
        status_label_mapping=status_map,
        categories=categories,
    )
