"""GitHub Primer Light HTML/CSS views and safe GFM Markdown renderer for Mock GHEC."""

from __future__ import annotations

import html
import re
from urllib.parse import urlencode

try:
    from mock_ghe import core
except ImportError:
    import core

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$")
TASK_ITEM_RE = re.compile(r"^[-*]\s+\[([ xX])\]\s+(.*)$")
UL_ITEM_RE = re.compile(r"^[-*]\s+(.*)$")
OL_ITEM_RE = re.compile(r"^\d+\.\s+(.*)$")
HR_RE = re.compile(r"^([-*_])\1{2,}$")

INLINE_CODE_RE = re.compile(r"`([^`]+)`")
MD_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")

PRIVATE_ASSET_RE = re.compile(r"/private-assets/([A-Za-z0-9._-]+)")

# --- Octicon-style inline SVGs ---

ICON_REPO = (
    '<svg viewBox="0 0 16 16" width="16" height="16" class="octicon" aria-hidden="true">'
    '<path fill="currentColor" d="M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 .75.75v12.5a.75.75 0 0 1-.75.75h-2.5a.75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 1-1.072 1.05A2.495 2.495 0 0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8ZM5 12.25a.25.25 0 0 1 .25-.25h3.5a.25.25 0 0 1 .25.25v3.25a.25.25 0 0 1-.4.2l-1.45-1.087a.249.249 0 0 0-.3 0L5.4 15.7a.25.25 0 0 1-.4-.2Z"/>'
    "</svg>"
)

ICON_ISSUE_OPEN = (
    '<svg viewBox="0 0 16 16" width="16" height="16" class="octicon icon-open" aria-hidden="true">'
    '<path fill="currentColor" d="M8 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z"/>'
    '<path fill="currentColor" d="M8 0a8 8 0 1 1 0 16A8 8 0 0 1 8 0ZM1.5 8a6.5 6.5 0 1 0 13 0 6.5 6.5 0 0 0-13 0Z"/>'
    "</svg>"
)

ICON_ISSUE_CLOSED = (
    '<svg viewBox="0 0 16 16" width="16" height="16" class="octicon icon-closed" aria-hidden="true">'
    '<path fill="currentColor" d="M11.28 6.78a.75.75 0 0 0-1.06-1.06L7.25 8.69 5.78 7.22a.75.75 0 0 0-1.06 1.06l2 2a.75.75 0 0 0 1.06 0l3.5-3.5Z"/>'
    '<path fill="currentColor" d="M16 8A8 8 0 1 1 0 8a8 8 0 0 1 16 0Zm-1.5 0a6.5 6.5 0 1 0-13 0 6.5 6.5 0 0 0 13 0Z"/>'
    "</svg>"
)

ICON_MILESTONE = (
    '<svg viewBox="0 0 16 16" width="14" height="14" class="octicon" aria-hidden="true">'
    '<path fill="currentColor" d="M7.75 0a.75.75 0 0 1 .75.75V3h3.634c.414 0 .814.147 1.13.414l2.07 1.75a1.75 1.75 0 0 1 0 2.672l-2.07 1.75a1.75 1.75 0 0 1-1.13.414H8.5v5.25a.75.75 0 0 1-1.5 0V10H2.75A1.75 1.75 0 0 1 1 8.25v-3.5C1 3.784 1.784 3 2.75 3H7V.75A.75.75 0 0 1 7.75 0Zm4.384 8.5a.25.25 0 0 0 .161-.06l2.07-1.75a.248.248 0 0 0 0-.38l-2.07-1.75a.25.25 0 0 0-.161-.06H2.75a.25.25 0 0 0-.25.25v3.5c0 .138.112.25.25.25h9.384Z"/>'
    "</svg>"
)

ICON_COMMENT = (
    '<svg viewBox="0 0 16 16" width="14" height="14" class="octicon" aria-hidden="true">'
    '<path fill="currentColor" d="M1 2.75C1 1.784 1.784 1 2.75 1h10.5c.966 0 1.75.784 1.75 1.75v7.5A1.75 1.75 0 0 1 13.25 12H9.06l-2.573 2.573A1.458 1.458 0 0 1 4 13.543V12H2.75A1.75 1.75 0 0 1 1 10.25Zm1.75-.25a.25.25 0 0 0-.25.25v7.5c0 .138.112.25.25.25h2a.75.75 0 0 1 .75.75v2.19l2.72-2.72a.749.749 0 0 1 .53-.22h4.5a.25.25 0 0 0 .25-.25v-7.5a.25.25 0 0 0-.25-.25Z"/>'
    "</svg>"
)

ICON_WEBHOOK = (
    '<svg viewBox="0 0 16 16" width="14" height="14" class="octicon" aria-hidden="true">'
    '<path fill="currentColor" d="M8.5.75a.75.75 0 0 0-1.5 0v5.19L4.391 3.33a.75.75 0 1 0-1.06 1.061L5.939 7H.75a.75.75 0 0 0 0 1.5h5.19l-2.61 2.609a.75.75 0 1 0 1.061 1.06L7 9.561v5.189a.75.75 0 0 0 1.5 0V9.56l2.609 2.61a.75.75 0 1 0 1.06-1.061L9.561 8.5h5.189a.75.75 0 0 0 0-1.5H9.56l2.61-2.609a.75.75 0 0 0-1.061-1.06L8.5 5.939V.75Z"/>'
    "</svg>"
)

ICON_CHECK = (
    '<svg viewBox="0 0 16 16" width="14" height="14" class="octicon" aria-hidden="true">'
    '<path fill="currentColor" d="M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.751.751 0 0 1 .018-1.042.751.751 0 0 1 1.042-.018L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z"/>'
    "</svg>"
)

ICON_SEARCH = (
    '<svg viewBox="0 0 16 16" width="14" height="14" class="octicon" aria-hidden="true">'
    '<path fill="currentColor" d="M10.68 11.74a6 6 0 0 1-7.922-8.982 6 6 0 0 1 8.982 7.922l3.04 3.04a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215ZM11.5 7a4.499 4.499 0 1 0-8.997 0A4.499 4.499 0 0 0 11.5 7Z"/>'
    "</svg>"
)

ICON_CALENDAR = (
    '<svg viewBox="0 0 16 16" width="14" height="14" class="octicon" aria-hidden="true">'
    '<path fill="currentColor" d="M4.75 0a.75.75 0 0 1 .75.75V2h5V.75a.75.75 0 0 1 1.5 0V2h1.25c.966 0 1.75.784 1.75 1.75v10.5A1.75 1.75 0 0 1 13.25 16H2.75A1.75 1.75 0 0 1 1 14.25V3.75C1 2.784 1.784 2 2.75 2H4V.75A.75.75 0 0 1 4.75 0ZM2.5 7.5v6.75c0 .138.112.25.25.25h10.5a.25.25 0 0 0 .25-.25V7.5Zm10.75-4H2.75a.25.25 0 0 0-.25.25V6h11V3.75a.25.25 0 0 0-.25-.25Z"/>'
    "</svg>"
)

# --- Safe GFM Markdown renderer ---


def _is_safe_url(url: str) -> bool:
    stripped = url.strip()
    lower = stripped.lower()
    if lower.startswith(("http://", "https://")):
        return True
    if stripped.startswith("/") and not stripped.startswith("//"):
        return True
    return False


def _rewrite_preview_image_url(url: str) -> str:
    m = PRIVATE_ASSET_RE.search(url)
    if m:
        return f"/sim/assets/{m.group(1)}"
    return url.strip()


def _render_inline(raw_text: str) -> str:
    tokens: list[str] = []

    def stash(html_fragment: str) -> str:
        idx = len(tokens)
        tokens.append(html_fragment)
        return f"\x00TOK{idx}\x00"

    def repl_code(match: re.Match[str]) -> str:
        return stash(f"<code>{html.escape(match.group(1))}</code>")

    def repl_img(match: re.Match[str]) -> str:
        alt_text = match.group(1)
        url = match.group(2).strip()
        if not _is_safe_url(url):
            return html.escape(match.group(0))
        preview_url = _rewrite_preview_image_url(url)
        return stash(
            f'<img src="{html.escape(preview_url, quote=True)}" '
            f'alt="{html.escape(alt_text, quote=True)}" class="md-img"/>'
        )

    def repl_link(match: re.Match[str]) -> str:
        label = match.group(1)
        url = match.group(2).strip()
        if not _is_safe_url(url):
            return html.escape(label)
        return stash(
            f'<a href="{html.escape(url, quote=True)}" target="_blank" '
            f'rel="noopener noreferrer">{html.escape(label)}</a>'
        )

    work = INLINE_CODE_RE.sub(repl_code, raw_text)
    work = MD_IMG_RE.sub(repl_img, work)
    work = MD_LINK_RE.sub(repl_link, work)

    escaped = html.escape(work)
    escaped = BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    escaped = ITALIC_RE.sub(r"<em>\1</em>", escaped)

    for idx, fragment in enumerate(tokens):
        escaped = escaped.replace(f"\x00TOK{idx}\x00", fragment)
    return escaped


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def render_markdown(md_text: str | None) -> str:
    """Safely render a GFM subset of Markdown into Primer Light HTML."""
    if not md_text:
        return '<p class="muted"><em>（本文なし）</em></p>'

    cleaned = HTML_COMMENT_RE.sub("", md_text).replace("\r\n", "\n")
    lines = cleaned.split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            lang_attr = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
            out.append(
                f"<pre><code{lang_attr}>{html.escape(chr(10).join(code_lines))}</code></pre>"
            )
            continue

        # Horizontal rule
        if HR_RE.match(stripped):
            out.append("<hr/>")
            i += 1
            continue

        # Heading
        h_match = HEADING_RE.match(stripped)
        if h_match:
            level = len(h_match.group(1))
            out.append(f"<h{level}>{_render_inline(h_match.group(2))}</h{level}>")
            i += 1
            continue

        # GFM Table
        if "|" in stripped and i + 1 < n and TABLE_SEP_RE.match(lines[i + 1].strip()):
            headers = _split_table_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(_split_table_row(lines[i]))
                i += 1
            th_html = "".join(f"<th>{_render_inline(h)}</th>" for h in headers)
            body_rows = []
            for r in rows:
                tds = "".join(f"<td>{_render_inline(c)}</td>" for c in r)
                body_rows.append(f"<tr>{tds}</tr>")
            out.append(
                f'<table class="md-table"><thead><tr>{th_html}</tr></thead>'
                f"<tbody>{''.join(body_rows)}</tbody></table>"
            )
            continue

        # Blockquote
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            out.append(f"<blockquote>{render_markdown(chr(10).join(quote_lines))}</blockquote>")
            continue

        # Task list or unordered list
        if TASK_ITEM_RE.match(stripped) or UL_ITEM_RE.match(stripped):
            items: list[str] = []
            is_task_list = False
            while i < n:
                cur = lines[i].strip()
                t_m = TASK_ITEM_RE.match(cur)
                if t_m:
                    is_task_list = True
                    checked = "checked" if t_m.group(1).lower() == "x" else ""
                    items.append(
                        f'<li class="task-item"><input type="checkbox" disabled {checked}/> '
                        f"{_render_inline(t_m.group(2))}</li>"
                    )
                    i += 1
                    continue
                u_m = UL_ITEM_RE.match(cur)
                if u_m:
                    items.append(f"<li>{_render_inline(u_m.group(1))}</li>")
                    i += 1
                    continue
                break
            cls = ' class="task-list"' if is_task_list else ""
            out.append(f"<ul{cls}>{''.join(items)}</ul>")
            continue

        # Ordered list
        if OL_ITEM_RE.match(stripped):
            items = []
            while i < n:
                o_m = OL_ITEM_RE.match(lines[i].strip())
                if not o_m:
                    break
                items.append(f"<li>{_render_inline(o_m.group(1))}</li>")
                i += 1
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        # Paragraph
        para_lines: list[str] = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or cur.startswith("```")
                or cur.startswith(">")
                or HEADING_RE.match(cur)
                or HR_RE.match(cur)
                or TASK_ITEM_RE.match(cur)
                or UL_ITEM_RE.match(cur)
                or OL_ITEM_RE.match(cur)
                or ("|" in cur and i + 1 < n and TABLE_SEP_RE.match(lines[i + 1].strip()))
            ):
                break
            para_lines.append(_render_inline(cur))
            i += 1
        out.append(f"<p>{'<br/>'.join(para_lines)}</p>")

    return "\n".join(out) or '<p class="muted"><em>（本文なし）</em></p>'


# --- Primer Light reusable components ---


def render_label_badge(name: str, *, href: str = "") -> str:
    st = core.get_label_style(name)
    style = (
        f"background:{st['bg']};color:{st['fg']};border-color:{st['border']};"
    )
    esc = html.escape(name)
    if href:
        return (
            f'<a class="label-badge" style="{style}" '
            f'href="{html.escape(href, quote=True)}">{esc}</a>'
        )
    return f'<span class="label-badge" style="{style}">{esc}</span>'


def _render_portal_visibility_pill(labels: list[str]) -> str:
    if core.is_issue_portal_visible(labels):
        return '<span class="portal-pill portal-pill-on">顧客ポータル公開中</span>'
    return '<span class="portal-pill portal-pill-off">社内非公開</span>'


def _format_short_date(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    return iso_str[:10]


def _page_shell(
    *,
    title: str,
    active_tab: str,
    store: core.MockGheStore,
    body_html: str,
    repo_owner: str,
    repo_name: str,
) -> str:
    open_issues_count = sum(1 for i in store.issues.values() if i["state"] == "open")
    ms_open_count = sum(1 for m in store.milestones.values() if m["state"] == "open")
    wh_count = len(store.webhook_logs)

    def tab_cls(name: str) -> str:
        return "repo-tab active" if active_tab == name else "repo-tab"

    return f"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>{html.escape(title)} · {html.escape(repo_owner)}/{html.escape(repo_name)}</title>
  <style>
    :root {{
      --bg-canvas: #ffffff;
      --bg-subtle: #f6f8fa;
      --bg-inset: #eff1f3;
      --border-default: #d0d7de;
      --border-muted: #d8dee4;
      --fg-default: #1f2328;
      --fg-muted: #656d76;
      --accent-fg: #0969da;
      --accent-subtle: #ddf4ff;
      --open-fg: #1f883d;
      --open-hover: #1a7f37;
      --closed-fg: #8250df;
      --danger-fg: #cf222e;
      --danger-bg: #ffebe9;
      --warn-fg: #9a6700;
      --warn-bg: #fff8c5;
      --tab-underline: #fd8c73;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans JP", Helvetica, Arial, sans-serif;
      font-size: 14px;
      line-height: 1.5;
      color: var(--fg-default);
      background: var(--bg-canvas);
    }}
    a {{ color: var(--accent-fg); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .octicon {{ vertical-align: text-bottom; display: inline-block; flex-shrink: 0; }}
    .icon-open {{ color: var(--open-fg); }}
    .icon-closed {{ color: var(--closed-fg); }}
    .muted {{ color: var(--fg-muted); }}
    .small {{ font-size: 12px; }}

    /* Top GitHub Light repository header */
    .gh-header {{
      background: var(--bg-subtle);
      border-bottom: 1px solid var(--border-muted);
    }}
    .gh-header-top {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 14px 24px 10px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .repo-title {{
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 18px;
      color: var(--fg-muted);
    }}
    .repo-title a {{ color: var(--accent-fg); font-weight: 400; }}
    .repo-title strong a {{ font-weight: 600; }}
    .private-badge {{
      font-size: 12px;
      font-weight: 500;
      color: var(--fg-muted);
      border: 1px solid var(--border-default);
      border-radius: 999px;
      padding: 1px 8px;
      background: var(--bg-canvas);
    }}
    .header-links {{
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 12px;
    }}
    .repo-tabs {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 0 24px;
      display: flex;
      gap: 6px;
      overflow-x: auto;
    }}
    .repo-tab {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 12px 10px;
      color: var(--fg-default);
      border-bottom: 2px solid transparent;
      font-size: 14px;
      white-space: nowrap;
    }}
    .repo-tab:hover {{
      text-decoration: none;
      background: #eaeef280;
      border-radius: 6px 6px 0 0;
    }}
    .repo-tab.active {{
      font-weight: 600;
      border-bottom-color: var(--tab-underline);
    }}
    .counter {{
      display: inline-block;
      min-width: 20px;
      padding: 0 6px;
      font-size: 12px;
      font-weight: 500;
      line-height: 18px;
      text-align: center;
      background: #afb8c133;
      color: var(--fg-default);
      border-radius: 999px;
    }}

    /* Main container */
    .container {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 20px 24px 48px;
    }}

    /* Buttons */
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 12px;
      font-size: 13px;
      font-weight: 500;
      line-height: 20px;
      color: var(--fg-default);
      background: var(--bg-subtle);
      border: 1px solid #1f232826;
      border-radius: 6px;
      cursor: pointer;
      box-shadow: 0 1px 0 #1f23280a;
      text-decoration: none;
      white-space: nowrap;
    }}
    .btn:hover {{ background: #f3f4f6; text-decoration: none; }}
    .btn-sm {{ padding: 3px 10px; font-size: 12px; line-height: 18px; }}
    .btn-primary {{
      color: #ffffff;
      background: var(--open-fg);
      border-color: #1f232826;
    }}
    .btn-primary:hover {{ background: var(--open-hover); }}
    .btn-danger {{
      color: var(--danger-fg);
      background: var(--bg-subtle);
      border-color: var(--border-default);
    }}
    .btn-danger:hover {{
      color: #ffffff;
      background: var(--danger-fg);
      border-color: var(--danger-fg);
    }}
    .btn-link {{
      background: none;
      border: none;
      padding: 2px 6px;
      color: var(--fg-muted);
      font-size: 12px;
      cursor: pointer;
      border-radius: 4px;
    }}
    .btn-link:hover {{ color: var(--accent-fg); background: var(--bg-inset); }}

    /* Form controls */
    input[type="text"],
    input[type="search"],
    input[type="date"],
    select,
    textarea {{
      font-family: inherit;
      font-size: 13px;
      color: var(--fg-default);
      background: var(--bg-canvas);
      border: 1px solid var(--border-default);
      border-radius: 6px;
      padding: 5px 10px;
      line-height: 20px;
    }}
    input[type="text"]:focus,
    input[type="search"]:focus,
    input[type="date"]:focus,
    select:focus,
    textarea:focus {{
      outline: 2px solid var(--accent-fg);
      outline-offset: -1px;
      border-color: var(--accent-fg);
    }}
    textarea {{
      width: 100%;
      resize: vertical;
      background: var(--bg-subtle);
    }}
    textarea:focus {{ background: var(--bg-canvas); }}

    /* Labels & badges */
    .label-badge {{
      display: inline-block;
      padding: 0 7px;
      font-size: 12px;
      font-weight: 500;
      line-height: 18px;
      border-radius: 999px;
      border: 1px solid transparent;
      white-space: nowrap;
      text-decoration: none;
    }}
    .label-badge:hover {{ filter: brightness(0.96); text-decoration: none; }}
    .label-dot {{
      display: inline-block;
      width: 10px;
      height: 10px;
      border-radius: 50%;
      flex-shrink: 0;
    }}
    .state-pill {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 12px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 600;
      color: #ffffff;
    }}
    .state-pill-open {{ background: var(--open-fg); }}
    .state-pill-closed {{ background: var(--closed-fg); }}
    .state-pill svg {{ color: #ffffff !important; }}
    .portal-pill {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 8px;
      font-size: 11px;
      font-weight: 600;
      border-radius: 999px;
      border: 1px solid transparent;
      white-space: nowrap;
    }}
    .portal-pill-on {{
      background: #dafbe1;
      color: #116329;
      border-color: #4ac26b66;
    }}
    .portal-pill-off {{
      background: #eff1f3;
      color: #57606a;
      border-color: #d0d7de;
    }}
    .tag-pub {{
      background: #dafbe1;
      color: #116329;
      border: 1px solid #4ac26b66;
      padding: 1px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 500;
    }}
    .tag-int {{
      background: #fff8c5;
      color: #9a6700;
      border: 1px solid #d4a72c66;
      padding: 1px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 500;
    }}
    .tag-cust {{
      background: #ddf4ff;
      color: #0969da;
      border: 1px solid #54aeff66;
      padding: 1px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 500;
    }}

    /* Box (GitHub list / card container) */
    .box {{
      background: var(--bg-canvas);
      border: 1px solid var(--border-default);
      border-radius: 6px;
    }}
    .box-header {{
      background: var(--bg-subtle);
      border-bottom: 1px solid var(--border-default);
      border-radius: 6px 6px 0 0;
      padding: 12px 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .box-row {{
      padding: 10px 16px;
      border-top: 1px solid var(--border-muted);
      display: flex;
      gap: 10px;
      align-items: flex-start;
    }}
    .box-row:first-of-type {{ border-top: none; }}
    .box-row:hover {{ background: var(--bg-subtle); }}
    .empty-state {{
      padding: 40px 24px;
      text-align: center;
      color: var(--fg-muted);
    }}

    /* Filter toolbar */
    .toolbar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 16px;
      flex-wrap: wrap;
    }}
    .filter-form {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex: 1;
      flex-wrap: wrap;
      min-width: 260px;
    }}
    .search-wrap {{
      position: relative;
      flex: 1;
      min-width: 220px;
    }}
    .search-wrap svg {{
      position: absolute;
      left: 10px;
      top: 50%;
      transform: translateY(-50%);
      color: var(--fg-muted);
    }}
    .search-wrap input {{
      width: 100%;
      padding-left: 30px;
      background: var(--bg-subtle);
    }}
    .search-wrap input:focus {{ background: var(--bg-canvas); }}
    .state-tabs {{
      display: inline-flex;
      align-items: center;
      gap: 14px;
      font-size: 13px;
    }}
    .state-tab {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      color: var(--fg-muted);
      font-weight: 400;
    }}
    .state-tab.active {{
      color: var(--fg-default);
      font-weight: 600;
    }}
    .state-tab:hover {{ text-decoration: none; color: var(--fg-default); }}

    /* Issue list row */
    .issue-row-main {{ flex: 1; min-width: 0; }}
    .issue-row-title {{
      font-size: 15px;
      font-weight: 600;
      color: var(--fg-default);
      word-break: break-word;
    }}
    .issue-row-title:hover {{ color: var(--accent-fg); text-decoration: none; }}
    .issue-row-labels {{
      display: inline-flex;
      flex-wrap: wrap;
      gap: 4px;
      margin-left: 6px;
      vertical-align: middle;
    }}
    .issue-row-meta {{
      font-size: 12px;
      color: var(--fg-muted);
      margin-top: 4px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }}
    .issue-row-meta a {{ color: var(--fg-muted); display: inline-flex; align-items: center; gap: 4px; }}
    .issue-row-meta a:hover {{ color: var(--accent-fg); text-decoration: none; }}
    .issue-row-comments {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 12px;
      color: var(--fg-muted);
      font-weight: 600;
      padding-top: 2px;
      white-space: nowrap;
    }}

    /* Issue detail 2-column layout */
    .detail-header {{
      border-bottom: 1px solid var(--border-muted);
      padding-bottom: 16px;
      margin-bottom: 20px;
    }}
    .detail-title-row {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .detail-title {{
      margin: 0;
      font-size: 26px;
      font-weight: 400;
      line-height: 1.25;
      color: var(--fg-default);
      word-break: break-word;
    }}
    .detail-title .issue-number {{
      color: var(--fg-muted);
      font-weight: 300;
      margin-left: 6px;
    }}
    .detail-meta-row {{
      display: flex;
      align-items: center;
      gap: 10px;
      margin-top: 10px;
      flex-wrap: wrap;
      font-size: 13px;
      color: var(--fg-muted);
    }}
    .two-col-layout {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) 296px;
      gap: 24px;
      align-items: start;
    }}
    @media (max-width: 900px) {{
      .two-col-layout {{ grid-template-columns: 1fr; }}
    }}

    /* Timeline & comment cards */
    .timeline {{
      position: relative;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }}
    .timeline::before {{
      content: "";
      position: absolute;
      top: 0;
      bottom: 0;
      left: 56px;
      width: 2px;
      background: var(--border-muted);
      z-index: 0;
    }}
    .timeline-item {{
      position: relative;
      z-index: 1;
      display: grid;
      grid-template-columns: 40px minmax(0, 1fr);
      gap: 12px;
      align-items: start;
    }}
    .avatar {{
      width: 40px;
      height: 40px;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 13px;
      font-weight: 700;
      border: 1px solid #1f232826;
      background: var(--bg-subtle);
      color: var(--fg-default);
      flex-shrink: 0;
    }}
    .avatar-bot {{ background: #ddf4ff; color: #0969da; }}
    .avatar-dev {{ background: #dafbe1; color: #1a7f37; }}
    .comment-card {{
      border: 1px solid var(--border-default);
      border-radius: 6px;
      background: var(--bg-canvas);
      min-width: 0;
    }}
    .comment-card-public {{ border-color: #4ac26b88; }}
    .comment-card-customer {{ border-color: #54aeff88; }}
    .comment-card-header {{
      background: var(--bg-subtle);
      border-bottom: 1px solid var(--border-default);
      border-radius: 6px 6px 0 0;
      padding: 8px 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 13px;
    }}
    .comment-card-public .comment-card-header {{ background: #dafbe166; border-bottom-color: #4ac26b66; }}
    .comment-card-customer .comment-card-header {{ background: #ddf4ff66; border-bottom-color: #54aeff66; }}
    .comment-card-body {{
      padding: 14px 16px;
      overflow-x: auto;
    }}
    .comment-actions {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
    }}
    .timeline-divider {{
      position: relative;
      z-index: 1;
      border-top: 2px solid var(--border-muted);
      margin-left: 52px;
    }}

    /* Markdown typography (Primer Light) */
    .md-body {{ font-size: 14px; line-height: 1.6; word-wrap: break-word; }}
    .md-body > *:first-child {{ margin-top: 0; }}
    .md-body > *:last-child {{ margin-bottom: 0; }}
    .md-body h1, .md-body h2 {{
      padding-bottom: 0.3em;
      border-bottom: 1px solid var(--border-muted);
      margin: 18px 0 10px;
      font-weight: 600;
    }}
    .md-body h1 {{ font-size: 1.5em; }}
    .md-body h2 {{ font-size: 1.25em; }}
    .md-body h3 {{ font-size: 1.08em; margin: 14px 0 8px; font-weight: 600; }}
    .md-body h4 {{ font-size: 1em; margin: 12px 0 6px; font-weight: 600; }}
    .md-body p {{ margin: 0 0 10px; }}
    .md-body hr {{ border: 0; border-top: 1px solid var(--border-muted); margin: 16px 0; }}
    .md-body code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 85%;
      background: #afb8c133;
      padding: 0.2em 0.4em;
      border-radius: 6px;
    }}
    .md-body pre {{
      background: var(--bg-subtle);
      border: 1px solid var(--border-muted);
      border-radius: 6px;
      padding: 12px 14px;
      overflow-x: auto;
      font-size: 12px;
      line-height: 1.5;
      margin: 10px 0;
    }}
    .md-body pre code {{
      background: transparent;
      padding: 0;
      font-size: 12px;
    }}
    .md-body blockquote {{
      margin: 10px 0;
      padding: 0 14px;
      color: var(--fg-muted);
      border-left: 0.25em solid var(--border-default);
    }}
    .md-body ul, .md-body ol {{
      margin: 0 0 10px;
      padding-left: 24px;
    }}
    .md-body ul.task-list {{ list-style: none; padding-left: 4px; }}
    .md-body li.task-item {{ display: flex; align-items: center; gap: 6px; margin: 2px 0; }}
    .md-body .md-table {{
      border-collapse: collapse;
      width: 100%;
      margin: 10px 0;
      font-size: 13px;
    }}
    .md-body .md-table th, .md-body .md-table td {{
      border: 1px solid var(--border-default);
      padding: 6px 12px;
      text-align: left;
    }}
    .md-body .md-table th {{ background: var(--bg-subtle); font-weight: 600; }}
    .md-body .md-table tr:nth-child(2n) td {{ background: #f6f8fa80; }}
    .md-body .md-img {{
      max-width: 100%;
      height: auto;
      border: 1px solid var(--border-default);
      border-radius: 6px;
      margin-top: 6px;
      display: block;
    }}

    /* Composer (Write / Preview tabs) */
    .composer-tabs {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 8px 12px 0;
      background: var(--bg-subtle);
      border-bottom: 1px solid var(--border-default);
      border-radius: 6px 6px 0 0;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .composer-tab-group {{ display: flex; gap: 2px; }}
    .composer-tab {{
      padding: 6px 12px;
      font-size: 13px;
      color: var(--fg-muted);
      background: transparent;
      border: 1px solid transparent;
      border-bottom: none;
      border-radius: 6px 6px 0 0;
      cursor: pointer;
      margin-bottom: -1px;
    }}
    .composer-tab.active {{
      color: var(--fg-default);
      font-weight: 600;
      background: var(--bg-canvas);
      border-color: var(--border-default);
    }}
    .composer-body {{ padding: 12px; }}
    .composer-preview {{
      display: none;
      min-height: 92px;
      padding: 10px 12px;
      border: 1px solid var(--border-muted);
      border-radius: 6px;
      background: var(--bg-canvas);
    }}
    .composer-footer {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-top: 10px;
      flex-wrap: wrap;
    }}
    .inline-edit-panel {{
      display: none;
      padding: 12px 16px;
      background: var(--bg-subtle);
      border-top: 1px solid var(--border-muted);
    }}
    .inline-edit-panel.open {{ display: block; }}

    /* Right Sidebar */
    .sidebar-section {{
      padding: 14px 0;
      border-bottom: 1px solid var(--border-muted);
    }}
    .sidebar-section:first-child {{ padding-top: 0; }}
    .sidebar-section:last-child {{ border-bottom: none; }}
    .sidebar-heading {{
      font-size: 12px;
      font-weight: 600;
      color: var(--fg-muted);
      margin: 0 0 8px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .label-checklist {{
      display: flex;
      flex-direction: column;
      gap: 4px;
      max-height: 290px;
      overflow-y: auto;
      margin-bottom: 8px;
    }}
    .label-check-item {{
      display: flex;
      align-items: flex-start;
      gap: 7px;
      padding: 4px 6px;
      border-radius: 6px;
      font-size: 12px;
      cursor: pointer;
    }}
    .label-check-item:hover {{ background: var(--bg-subtle); }}
    .label-check-item input {{ margin-top: 2px; }}
    .portal-status-box {{
      padding: 10px 12px;
      border-radius: 6px;
      font-size: 12px;
      border: 1px solid var(--border-default);
      background: var(--bg-subtle);
    }}
    .portal-status-box.is-public {{
      background: #dafbe166;
      border-color: #4ac26b66;
    }}

    /* Milestones */
    .ms-row {{
      padding: 16px;
      border-top: 1px solid var(--border-muted);
      display: grid;
      grid-template-columns: minmax(0, 1fr) 260px;
      gap: 20px;
      align-items: start;
    }}
    .ms-row:first-of-type {{ border-top: none; }}
    @media (max-width: 768px) {{
      .ms-row {{ grid-template-columns: 1fr; }}
    }}
    .ms-title {{
      font-size: 18px;
      font-weight: 600;
      color: var(--fg-default);
    }}
    .ms-title:hover {{ color: var(--accent-fg); text-decoration: none; }}
    .progress-bar {{
      height: 8px;
      background: #d8dee4;
      border-radius: 999px;
      overflow: hidden;
      margin-bottom: 6px;
    }}
    .progress-fill {{
      height: 100%;
      background: var(--open-fg);
      border-radius: 999px;
    }}
    .ms-actions {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin-top: 8px;
    }}

    /* Webhooks delivery list */
    .wh-row {{
      border-top: 1px solid var(--border-muted);
      padding: 10px 16px;
    }}
    .wh-row:first-of-type {{ border-top: none; }}
    .wh-row summary {{
      list-style: none;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      cursor: pointer;
      flex-wrap: wrap;
    }}
    .wh-row summary::-webkit-details-marker {{ display: none; }}
    .wh-status {{
      display: inline-block;
      padding: 1px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .wh-ok {{ background: #dafbe1; color: #116329; border: 1px solid #4ac26b66; }}
    .wh-err {{ background: #ffebe9; color: #cf222e; border: 1px solid #ff818266; }}
    .wh-detail {{
      margin-top: 10px;
      background: var(--bg-subtle);
      border: 1px solid var(--border-muted);
      border-radius: 6px;
      padding: 10px 12px;
      font-size: 12px;
    }}
    .wh-detail pre {{
      margin: 6px 0 0;
      white-space: pre-wrap;
      word-break: break-all;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      background: var(--bg-canvas);
      border: 1px solid var(--border-muted);
      border-radius: 6px;
      padding: 8px;
    }}
    .form-grid {{
      display: grid;
      grid-template-columns: 1fr 180px;
      gap: 10px;
    }}
    @media (max-width: 640px) {{
      .form-grid {{ grid-template-columns: 1fr; }}
    }}
    .notice-banner {{
      padding: 10px 14px;
      background: #ddf4ff66;
      border: 1px solid #54aeff66;
      border-radius: 6px;
      font-size: 12px;
      color: var(--fg-default);
      margin-bottom: 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}
  </style>
</head>
<body>
  <header class="gh-header">
    <div class="gh-header-top">
      <div class="repo-title">
        {ICON_REPO}
        <span><a href="/issues">{html.escape(repo_owner)}</a> / <strong><a href="/issues">{html.escape(repo_name)}</a></strong></span>
        <span class="private-badge">Private</span>
      </div>
      <div class="header-links">
        <span class="muted">Mock GHEC 開発者側シミュレーター</span>
        <a class="btn btn-sm" href="http://localhost:3000" target="_blank" rel="noopener noreferrer">顧客ポータルを開く ↗</a>
      </div>
    </div>
    <nav class="repo-tabs" aria-label="Repository navigation">
      <a class="{tab_cls('issues')}" href="/issues">
        {ICON_ISSUE_OPEN}
        Issues
        <span class="counter">{open_issues_count}</span>
      </a>
      <a class="{tab_cls('milestones')}" href="/milestones">
        {ICON_MILESTONE}
        Milestones
        <span class="counter">{ms_open_count}</span>
      </a>
      <a class="{tab_cls('webhooks')}" href="/webhooks">
        {ICON_WEBHOOK}
        Webhooks
        <span class="counter">{wh_count}</span>
      </a>
    </nav>
  </header>
  <main class="container">
    {body_html}
  </main>
  <script>
    function togglePanel(id) {{
      var el = document.getElementById(id);
      if (el) el.classList.toggle('open');
    }}
    function escapeHtml(s) {{
      return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }}
    function safeUrl(u) {{
      if (/^https?:\\/\\//i.test(u)) return u;
      if (u.startsWith('/') && !u.startsWith('//')) return u;
      return '';
    }}
    function simpleMdPreview(text) {{
      if (!text.trim()) return '<p class="muted"><em>Nothing to preview</em></p>';
      var cleaned = text.replace(/<!--[\\s\\S]*?-->/g, '');
      var lines = cleaned.split(/\\r?\\n/);
      var out = [];
      for (var i = 0; i < lines.length; i++) {{
        var line = lines[i];
        var esc = escapeHtml(line);
        esc = esc.replace(/`([^`]+)`/g, '<code>$1</code>');
        esc = esc.replace(/!\\[([^\\]]*)\\]\\(([^)\\s]+)\\)/g, function(_, alt, url) {{
          var s = safeUrl(url);
          if (!s) return _;
          var m = s.match(/\\/private-assets\\/([A-Za-z0-9._-]+)/);
          if (m) s = '/sim/assets/' + m[1];
          return '<img class="md-img" src="' + s + '" alt="' + alt + '"/>';
        }});
        esc = esc.replace(/\\*\\*([^*]+)\\*\\*/g, '<strong>$1</strong>');
        if (/^###\\s+/.test(line)) out.push('<h3>' + esc.replace(/^###\\s+/, '') + '</h3>');
        else if (/^##\\s+/.test(line)) out.push('<h2>' + esc.replace(/^##\\s+/, '') + '</h2>');
        else if (/^#\\s+/.test(line)) out.push('<h1>' + esc.replace(/^#\\s+/, '') + '</h1>');
        else if (/^>\\s?/.test(line)) out.push('<blockquote>' + esc.replace(/^&gt;\\s?/, '') + '</blockquote>');
        else if (/^[-*]\\s+/.test(line)) out.push('<div>• ' + esc.replace(/^[-*]\\s+/, '') + '</div>');
        else if (!line.trim()) out.push('<br/>');
        else out.push('<p>' + esc + '</p>');
      }}
      return out.join('');
    }}
    function switchComposerTab(prefix, mode) {{
      var wBtn = document.getElementById(prefix + '-tab-write');
      var pBtn = document.getElementById(prefix + '-tab-preview');
      var ta = document.getElementById(prefix + '-textarea');
      var pv = document.getElementById(prefix + '-preview');
      if (!ta || !pv) return;
      if (mode === 'preview') {{
        pv.innerHTML = simpleMdPreview(ta.value);
        ta.style.display = 'none';
        pv.style.display = 'block';
        wBtn && wBtn.classList.remove('active');
        pBtn && pBtn.classList.add('active');
      }} else {{
        ta.style.display = 'block';
        pv.style.display = 'none';
        wBtn && wBtn.classList.add('active');
        pBtn && pBtn.classList.remove('active');
      }}
    }}
    function insertPublicPrefix(textareaId) {{
      var ta = document.getElementById(textareaId);
      if (!ta) return;
      var val = ta.value;
      if (!val.trimStart().startsWith('/public')) {{
        ta.value = '/public ' + val;
      }}
      ta.focus();
    }}
  </script>
</body>
</html>"""


# --- Page Renderers ---


def render_issues_list_page(
    store: core.MockGheStore,
    *,
    state: str = "open",
    label: str = "",
    milestone: str = "",
    q: str = "",
    repo_owner: str = "local-enterprise-org",
    repo_name: str = "core-system-repo",
) -> str:
    norm_state = state if state in ("open", "closed", "all") else "open"
    issues = store.filter_issues(state=norm_state, label=label, milestone=milestone, q=q)
    open_count = sum(1 for i in store.issues.values() if i["state"] == "open")
    closed_count = sum(1 for i in store.issues.values() if i["state"] == "closed")

    def build_url(**overrides: str) -> str:
        params: dict[str, str] = {
            "state": overrides.get("state", norm_state),
            "label": overrides.get("label", label),
            "milestone": overrides.get("milestone", milestone),
            "q": overrides.get("q", q),
        }
        cleaned = {k: v for k, v in params.items() if v}
        return "/issues" + (f"?{urlencode(cleaned)}" if cleaned else "")

    label_options = ['<option value="">Label: すべて</option>']
    all_labels = list(core.LABELS_CATALOG.keys())
    for iss in store.issues.values():
        for lbl in iss["labels"]:
            if lbl not in all_labels:
                all_labels.append(lbl)
    for lbl in all_labels:
        sel = "selected" if lbl == label else ""
        label_options.append(f'<option value="{html.escape(lbl, quote=True)}" {sel}>{html.escape(lbl)}</option>')

    ms_options = [
        '<option value="">Milestone: すべて</option>',
        f'<option value="none" {"selected" if milestone in ("none", "unassigned") else ""}>未割当（No milestone）</option>',
    ]
    for m in store.milestones.values():
        sel = "selected" if str(m["number"]) == milestone else ""
        ms_options.append(
            f'<option value="{m["number"]}" {sel}>{html.escape(m["title"])}</option>'
        )

    rows_html: list[str] = []
    for iss in issues:
        num = iss["number"]
        icon = ICON_ISSUE_CLOSED if iss["state"] == "closed" else ICON_ISSUE_OPEN
        labels_html = "".join(
            render_label_badge(lbl, href=build_url(label=lbl))
            for lbl in iss["labels"]
        )
        portal_pill = _render_portal_visibility_pill(iss["labels"])
        ms_meta = ""
        if iss["milestone"]:
            m = iss["milestone"]
            ms_meta = (
                f'<a href="{html.escape(build_url(milestone=str(m["number"])), quote=True)}">'
                f"{ICON_MILESTONE} {html.escape(m['title'])}</a>"
            )
        state_verb = "closed" if iss["state"] == "closed" else "opened"
        cmt_count = len(iss["comments"])
        cmt_html = (
            f'<a class="issue-row-comments" href="/issues/{num}">{ICON_COMMENT} {cmt_count}</a>'
            if cmt_count > 0
            else ""
        )
        rows_html.append(
            f"""
            <div class="box-row" id="issue-{num}">
              <div style="padding-top:3px">{icon}</div>
              <div class="issue-row-main">
                <div>
                  <a class="issue-row-title" href="/issues/{num}">{html.escape(iss['title'])}</a>
                  <span class="issue-row-labels">{labels_html}</span>
                </div>
                <div class="issue-row-meta">
                  <span>#{num} {state_verb} on {html.escape(_format_short_date(iss['created_at']))} by {html.escape(iss.get('author', 'dev'))}</span>
                  {ms_meta}
                  {portal_pill}
                </div>
              </div>
              {cmt_html}
            </div>
            """
        )

    clear_filter = (
        ' <a class="small muted" href="/issues">× 絞込クリア</a>'
        if (label or milestone or q or norm_state == "all")
        else ""
    )

    body = f"""
    <div class="toolbar">
      <form method="get" action="/issues" class="filter-form">
        <input type="hidden" name="state" value="{html.escape(norm_state, quote=True)}"/>
        <div class="search-wrap">
          {ICON_SEARCH}
          <input type="search" name="q" value="{html.escape(q, quote=True)}" placeholder="Search issues by keyword or #number"/>
        </div>
        <select name="label" onchange="this.form.submit()">
          {''.join(label_options)}
        </select>
        <select name="milestone" onchange="this.form.submit()">
          {''.join(ms_options)}
        </select>
        <button type="submit" class="btn">Filter</button>
        {clear_filter}
      </form>
      <a href="/issues/new" class="btn btn-primary">New issue</a>
    </div>

    <div class="box">
      <div class="box-header">
        <div class="state-tabs">
          <a class="state-tab {'active' if norm_state == 'open' else ''}" href="{html.escape(build_url(state='open'), quote=True)}">
            {ICON_ISSUE_OPEN} {open_count} Open
          </a>
          <a class="state-tab {'active' if norm_state == 'closed' else ''}" href="{html.escape(build_url(state='closed'), quote=True)}">
            {ICON_ISSUE_CLOSED} {closed_count} Closed
          </a>
        </div>
        <div class="small muted">
          <code>customer-portal</code> ＋ <code>category:*</code> 両方付与で顧客ポータル公開
        </div>
      </div>
      {''.join(rows_html) if rows_html else '<div class="empty-state"><strong>条件に一致する Issue はありません</strong><p class="small">絞り込み条件を解除するか、New issue から新規作成してください。</p></div>'}
    </div>
    """
    return _page_shell(
        title="Issues",
        active_tab="issues",
        store=store,
        body_html=body,
        repo_owner=repo_owner,
        repo_name=repo_name,
    )


def render_new_issue_page(
    store: core.MockGheStore,
    *,
    repo_owner: str = "local-enterprise-org",
    repo_name: str = "core-system-repo",
) -> str:
    label_checks = []
    for name, info in core.LABELS_CATALOG.items():
        label_checks.append(
            f"""
            <label class="label-check-item">
              <input type="checkbox" name="labels" value="{html.escape(name, quote=True)}"/>
              <span class="label-dot" style="background:{info['dot']};margin-top:4px"></span>
              <span>
                <strong>{html.escape(name)}</strong><br/>
                <span class="muted">{html.escape(info['description'])}</span>
              </span>
            </label>
            """
        )

    ms_opts = ['<option value="">No milestone</option>']
    for m in store.milestones.values():
        ms_opts.append(
            f'<option value="{m["number"]}">{html.escape(m["title"])}</option>'
        )

    body = f"""
    <div style="margin-bottom:14px">
      <a href="/issues" class="small muted">← Issues 一覧に戻る</a>
      <h1 style="margin:6px 0 0;font-size:22px;font-weight:600">Create new issue</h1>
    </div>
    <form method="post" action="/sim/issues" class="two-col-layout">
      <div>
        <div class="box">
          <div style="padding:14px 16px;border-bottom:1px solid var(--border-muted)">
            <label class="small" style="font-weight:600;display:block;margin-bottom:6px">Add a title</label>
            <input type="text" name="title" required placeholder="Title" style="width:100%;font-size:15px"/>
          </div>
          <div class="composer-tabs">
            <div class="composer-tab-group">
              <button type="button" id="new-tab-write" class="composer-tab active" onclick="switchComposerTab('new', 'write')">Write</button>
              <button type="button" id="new-tab-preview" class="composer-tab" onclick="switchComposerTab('new', 'preview')">Preview</button>
            </div>
            <span class="small muted">Markdown 対応</span>
          </div>
          <div class="composer-body">
            <textarea id="new-textarea" name="body" rows="10" placeholder="Add your description here (Markdown supported)..."></textarea>
            <div id="new-preview" class="composer-preview md-body"></div>
            <div class="composer-footer">
              <span class="small muted">作成時に <code>issues.opened</code> Webhook（HMAC-SHA256署名付き）を送信します</span>
              <div style="display:flex;gap:8px">
                <a href="/issues" class="btn">Cancel</a>
                <button type="submit" class="btn btn-primary">Create</button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <aside>
        <div class="sidebar-section">
          <div class="sidebar-heading">Labels</div>
          <div class="label-checklist">
            {''.join(label_checks)}
          </div>
          <p class="small muted" style="margin:0">
            顧客ポータルへ代理起票するには <code>customer-portal</code> と <code>category:*</code> の両方を選択してください。
          </p>
        </div>
        <div class="sidebar-section">
          <div class="sidebar-heading">Milestone</div>
          <select name="milestone_num" style="width:100%">
            {''.join(ms_opts)}
          </select>
        </div>
      </aside>
    </form>
    """
    return _page_shell(
        title="New issue",
        active_tab="issues",
        store=store,
        body_html=body,
        repo_owner=repo_owner,
        repo_name=repo_name,
    )


def render_issue_detail_page(
    store: core.MockGheStore,
    issue_number: int,
    *,
    repo_owner: str = "local-enterprise-org",
    repo_name: str = "core-system-repo",
) -> str:
    iss = store.issues.get(issue_number)
    if iss is None:
        return _page_shell(
            title=f"Issue #{issue_number} not found",
            active_tab="issues",
            store=store,
            body_html=(
                '<div class="box empty-state">'
                f"<h2>Issue #{issue_number} が見つかりません</h2>"
                '<p><a class="btn" href="/issues">Issues 一覧へ戻る</a></p>'
                "</div>"
            ),
            repo_owner=repo_owner,
            repo_name=repo_name,
        )

    is_open = iss["state"] == "open"
    state_pill = (
        f'<span class="state-pill state-pill-open">{ICON_ISSUE_OPEN} Open</span>'
        if is_open
        else f'<span class="state-pill state-pill-closed">{ICON_ISSUE_CLOSED} Closed</span>'
    )
    portal_visible = core.is_issue_portal_visible(iss["labels"])
    portal_pill = _render_portal_visibility_pill(iss["labels"])

    author = iss.get("author", "dev-engineer")
    is_bot_issue = "bot" in author.lower()
    issue_avatar_cls = "avatar avatar-bot" if is_bot_issue else "avatar avatar-dev"
    issue_avatar_txt = "BOT" if is_bot_issue else "DEV"

    # Build comments timeline
    comment_cards: list[str] = []
    for c in iss["comments"]:
        cid = c["id"]
        c_body = c["body"]
        c_author = c["author"]
        is_cust_sync = "<!-- portal-comment-id:" in c_body
        is_pub = (not is_cust_sync) and c_body.lstrip().startswith(("/public", "[顧客共有]"))

        if is_cust_sync:
            card_cls = "comment-card comment-card-customer"
            tag_html = '<span class="tag-cust">顧客ポータル同期</span>'
            av_cls = "avatar avatar-bot"
            av_txt = "顧客"
        elif is_pub:
            card_cls = "comment-card comment-card-public"
            tag_html = '<span class="tag-pub">顧客公開 (/public)</span>'
            av_cls = "avatar avatar-dev"
            av_txt = "DEV"
        else:
            card_cls = "comment-card"
            tag_html = '<span class="tag-int">社内専用メモ（顧客非公開）</span>'
            av_cls = "avatar"
            av_txt = "DEV"

        edit_panel_id = f"edit-comment-{cid}"
        comment_cards.append(
            f"""
            <div class="timeline-item" id="comment-{cid}">
              <div class="{av_cls}">{av_txt}</div>
              <div class="{card_cls}">
                <div class="comment-card-header">
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    <strong>{html.escape(c_author)}</strong>
                    <span class="muted">commented on {html.escape(_format_short_date(c['created_at']))}</span>
                    {tag_html}
                  </div>
                  <div class="comment-actions">
                    <button type="button" class="btn-link" onclick="togglePanel('{edit_panel_id}')">Edit</button>
                    <form method="post" action="/sim/issues/{issue_number}/comments/{cid}/delete" style="margin:0">
                      <button type="submit" class="btn-link" style="color:var(--danger-fg)">Delete</button>
                    </form>
                  </div>
                </div>
                <div class="comment-card-body md-body">
                  {render_markdown(c_body)}
                </div>
                <div class="inline-edit-panel" id="{edit_panel_id}">
                  <form method="post" action="/sim/issues/{issue_number}/comments/{cid}/edit">
                    <label class="small muted" style="display:block;margin-bottom:6px">
                      先頭の <code>/public</code> や <code>[顧客共有]</code> を外して更新すると、顧客ポータルから即座に取り消されます。
                    </label>
                    <textarea name="body" rows="4" required>{html.escape(c_body)}</textarea>
                    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px">
                      <button type="button" class="btn btn-sm" onclick="togglePanel('{edit_panel_id}')">Cancel</button>
                      <button type="submit" class="btn btn-primary btn-sm">Update comment</button>
                    </div>
                  </form>
                </div>
              </div>
            </div>
            """
        )

    # Sidebar labels checklist
    cur_labels = set(iss["labels"])
    all_label_names = list(core.LABELS_CATALOG.keys())
    for lbl in iss["labels"]:
        if lbl not in all_label_names:
            all_label_names.append(lbl)

    label_checks: list[str] = []
    for name in all_label_names:
        st = core.get_label_style(name)
        chk = "checked" if name in cur_labels else ""
        desc = (
            f'<br/><span class="muted">{html.escape(st["description"])}</span>'
            if st["description"]
            else ""
        )
        label_checks.append(
            f"""
            <label class="label-check-item">
              <input type="checkbox" name="labels" value="{html.escape(name, quote=True)}" {chk}/>
              <span class="label-dot" style="background:{st['dot']};margin-top:4px"></span>
              <span><strong>{html.escape(name)}</strong>{desc}</span>
            </label>
            """
        )

    current_labels_html = (
        " ".join(render_label_badge(l, href=f"/issues?label={l}") for l in iss["labels"])
        if iss["labels"]
        else '<span class="small muted">None yet</span>'
    )

    cur_ms_num = iss["milestone"]["number"] if iss["milestone"] else None
    ms_opts = ['<option value="">No milestone</option>']
    for m in store.milestones.values():
        sel = "selected" if m["number"] == cur_ms_num else ""
        state_suffix = " (closed)" if m["state"] == "closed" else ""
        ms_opts.append(
            f'<option value="{m["number"]}" {sel}>{html.escape(m["title"])}{state_suffix}</option>'
        )

    cur_ms_html = (
        f'<div class="small" style="margin-bottom:8px;display:flex;align-items:center;gap:5px">'
        f"{ICON_MILESTONE} <a href='/milestones'><strong>{html.escape(iss['milestone']['title'])}</strong></a></div>"
        if iss["milestone"]
        else '<div class="small muted" style="margin-bottom:8px">No milestone</div>'
    )

    has_portal_lbl = core.PORTAL_LABEL in cur_labels
    has_cat_lbl = any(c in cur_labels for c in core.CATEGORY_LABELS)

    state_toggle_label = "Close issue" if is_open else "Reopen issue"
    state_toggle_next = "closed" if is_open else "open"
    state_toggle_icon = ICON_ISSUE_CLOSED if is_open else ICON_ISSUE_OPEN

    body = f"""
    <div class="detail-header">
      <div class="detail-title-row">
        <h1 class="detail-title">
          {html.escape(iss['title'])}<span class="issue-number">#{issue_number}</span>
        </h1>
        <div style="display:flex;gap:8px">
          <button type="button" class="btn btn-sm" onclick="togglePanel('edit-issue-panel')">Edit</button>
          <a href="/issues/new" class="btn btn-primary btn-sm">New issue</a>
        </div>
      </div>
      <div class="detail-meta-row">
        {state_pill}
        {portal_pill}
        <span><strong>{html.escape(author)}</strong> opened this issue on {html.escape(_format_short_date(iss['created_at']))} · {len(iss['comments'])} comments</span>
      </div>
      <div class="inline-edit-panel box" id="edit-issue-panel" style="margin-top:12px">
        <form method="post" action="/sim/issues/{issue_number}/edit">
          <div style="margin-bottom:8px">
            <label class="small" style="font-weight:600;display:block;margin-bottom:4px">Title</label>
            <input type="text" name="title" required value="{html.escape(iss['title'], quote=True)}" style="width:100%"/>
          </div>
          <div style="margin-bottom:8px">
            <label class="small" style="font-weight:600;display:block;margin-bottom:4px">Description (Markdown)</label>
            <textarea name="body" rows="8">{html.escape(iss['body'])}</textarea>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px">
            <button type="button" class="btn btn-sm" onclick="togglePanel('edit-issue-panel')">Cancel</button>
            <button type="submit" class="btn btn-primary btn-sm">Save changes</button>
          </div>
        </form>
      </div>
    </div>

    <div class="two-col-layout">
      <!-- Left column: Issue body + comments timeline + composer -->
      <div class="timeline">
        <div class="timeline-item">
          <div class="{issue_avatar_cls}">{issue_avatar_txt}</div>
          <div class="comment-card">
            <div class="comment-card-header">
              <div><strong>{html.escape(author)}</strong> <span class="muted">opened on {html.escape(_format_short_date(iss['created_at']))}</span></div>
              <div class="comment-actions">
                <button type="button" class="btn-link" onclick="togglePanel('raw-body-panel')">Raw</button>
                <button type="button" class="btn-link" onclick="togglePanel('edit-issue-panel')">Edit</button>
              </div>
            </div>
            <div class="comment-card-body md-body">
              {render_markdown(iss['body'])}
            </div>
            <div class="inline-edit-panel" id="raw-body-panel">
              <div class="small muted" style="margin-bottom:4px">Raw Markdown</div>
              <pre style="margin:0;white-space:pre-wrap;font-size:12px;background:#fff;border:1px solid var(--border-muted);border-radius:6px;padding:10px">{html.escape(iss['body'])}</pre>
            </div>
          </div>
        </div>

        {''.join(comment_cards)}

        <div class="timeline-divider"></div>

        <!-- New comment composer -->
        <div class="timeline-item">
          <div class="avatar avatar-dev">DEV</div>
          <div class="comment-card">
            <form method="post" action="/sim/issues/{issue_number}/comments">
              <div class="composer-tabs">
                <div class="composer-tab-group">
                  <button type="button" id="cmt-tab-write" class="composer-tab active" onclick="switchComposerTab('cmt', 'write')">Write</button>
                  <button type="button" id="cmt-tab-preview" class="composer-tab" onclick="switchComposerTab('cmt', 'preview')">Preview</button>
                </div>
                <button type="button" class="btn btn-sm" onclick="insertPublicPrefix('cmt-textarea')">/public を先頭に挿入</button>
              </div>
              <div class="composer-body">
                <textarea id="cmt-textarea" name="body" rows="4" required placeholder="コメントを入力（先頭に /public または [顧客共有] を付けたコメントのみ顧客ポータルへ同期されます）"></textarea>
                <div id="cmt-preview" class="composer-preview md-body"></div>
                <div class="composer-footer">
                  <label class="small" style="display:inline-flex;align-items:center;gap:6px;cursor:pointer">
                    <input type="checkbox" name="attach_sample_image" value="true"/>
                    サンプル非公開画像を添付
                    <img src="/sim/assets/dev-diagram.png" alt="sample" style="height:20px;border:1px solid var(--border-default);border-radius:3px"/>
                  </label>
                  <div style="display:flex;gap:8px;align-items:center">
                    <button type="submit" form="toggle-state-form" class="btn">{state_toggle_icon} {state_toggle_label}</button>
                    <button type="submit" class="btn btn-primary">Comment</button>
                  </div>
                </div>
              </div>
            </form>
            <form id="toggle-state-form" method="post" action="/sim/issues/{issue_number}/state" style="display:none">
              <input type="hidden" name="state" value="{state_toggle_next}"/>
            </form>
          </div>
        </div>
      </div>

      <!-- Right sidebar -->
      <aside>
        <form method="post" action="/sim/issues/{issue_number}/sidebar">
          <div class="sidebar-section">
            <div class="sidebar-heading">Labels</div>
            <div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:10px">
              {current_labels_html}
            </div>
            <div class="label-checklist">
              {''.join(label_checks)}
            </div>
          </div>

          <div class="sidebar-section">
            <div class="sidebar-heading">Milestone</div>
            {cur_ms_html}
            <select name="milestone_num" style="width:100%;margin-bottom:10px">
              {''.join(ms_opts)}
            </select>
            <button type="submit" class="btn btn-primary" style="width:100%;justify-content:center">
              Labels / Milestone を適用
            </button>
          </div>
        </form>

        <div class="sidebar-section">
          <div class="sidebar-heading">Customer Portal Sync</div>
          <div class="portal-status-box {'is-public' if portal_visible else ''}">
            <div style="font-weight:600;margin-bottom:4px">
              {'顧客ポータルに公開中' if portal_visible else '顧客ポータルには非公開'}
            </div>
            <div class="muted">
              {'✓' if has_portal_lbl else '✗'} <code>customer-portal</code><br/>
              {'✓' if has_cat_lbl else '✗'} <code>category:*</code>
            </div>
          </div>
        </div>

        <div class="sidebar-section">
          <form method="post" action="/sim/issues/{issue_number}/delete" onsubmit="return confirm('この Issue を削除し issues.deleted Webhook を送信しますか？')">
            <button type="submit" class="btn btn-danger" style="width:100%;justify-content:center">
              Delete issue
            </button>
          </form>
        </div>
      </aside>
    </div>
    """
    return _page_shell(
        title=f"{iss['title']} · Issue #{issue_number}",
        active_tab="issues",
        store=store,
        body_html=body,
        repo_owner=repo_owner,
        repo_name=repo_name,
    )


def render_milestones_page(
    store: core.MockGheStore,
    *,
    state: str = "open",
    repo_owner: str = "local-enterprise-org",
    repo_name: str = "core-system-repo",
) -> str:
    norm_state = state if state in ("open", "closed") else "open"
    open_ms = [m for m in store.milestones.values() if m["state"] == "open"]
    closed_ms = [m for m in store.milestones.values() if m["state"] == "closed"]
    shown = open_ms if norm_state == "open" else closed_ms

    rows: list[str] = []
    for m in shown:
        mnum = m["number"]
        stats = store.milestone_stats(mnum)
        due_str = _format_short_date(m.get("due_on"))
        due_html = f'{ICON_CALENDAR} Due by {html.escape(due_str)}' if due_str else "No due date"
        next_state = "closed" if m["state"] == "open" else "open"
        state_btn_label = "Close" if m["state"] == "open" else "Reopen"
        edit_id = f"edit-ms-{mnum}"
        rows.append(
            f"""
            <div class="ms-row" id="milestone-{mnum}">
              <div>
                <a class="ms-title" href="/issues?milestone={mnum}&state=all">{html.escape(m['title'])}</a>
                <div class="small muted" style="margin-top:4px;display:flex;align-items:center;gap:12px;flex-wrap:wrap">
                  <span>{due_html}</span>
                  <span>公開要望との紐づき: <strong>{stats['portal_visible']}件</strong></span>
                </div>
                {f'<p class="small" style="margin:8px 0 0;color:var(--fg-muted)">{html.escape(m["description"])}</p>' if m.get("description") else ''}
                <div class="inline-edit-panel box" id="{edit_id}" style="margin-top:12px">
                  <form method="post" action="/sim/milestones/{mnum}/edit" style="display:flex;flex-direction:column;gap:8px">
                    <div class="form-grid">
                      <input type="text" name="title" required value="{html.escape(m['title'], quote=True)}"/>
                      <input type="date" name="due_on" value="{html.escape(due_str, quote=True)}"/>
                    </div>
                    <input type="text" name="description" value="{html.escape(m.get('description', ''), quote=True)}" placeholder="Description"/>
                    <div style="display:flex;justify-content:flex-end;gap:8px">
                      <button type="button" class="btn btn-sm" onclick="togglePanel('{edit_id}')">Cancel</button>
                      <button type="submit" class="btn btn-primary btn-sm">Save changes</button>
                    </div>
                  </form>
                </div>
              </div>
              <div>
                <div class="progress-bar">
                  <div class="progress-fill" style="width:{stats['progress_pct']}%"></div>
                </div>
                <div class="small muted">
                  <strong>{stats['progress_pct']}%</strong> complete ·
                  <a href="/issues?milestone={mnum}&state=open">{stats['open']} open</a> ·
                  <a href="/issues?milestone={mnum}&state=closed">{stats['closed']} closed</a>
                </div>
                <div class="ms-actions">
                  <button type="button" class="btn btn-sm" onclick="togglePanel('{edit_id}')">Edit</button>
                  <form method="post" action="/sim/milestones/{mnum}/state" style="margin:0">
                    <input type="hidden" name="state" value="{next_state}"/>
                    <button type="submit" class="btn btn-sm">{state_btn_label}</button>
                  </form>
                  <form method="post" action="/sim/milestones/{mnum}/delete" style="margin:0" onsubmit="return confirm('このマイルストーンを削除しますか？')">
                    <button type="submit" class="btn btn-danger btn-sm">Delete</button>
                  </form>
                </div>
              </div>
            </div>
            """
        )

    body = f"""
    <div class="toolbar">
      <h1 style="margin:0;font-size:20px;font-weight:600">Milestones</h1>
      <button type="button" class="btn btn-primary" onclick="togglePanel('new-ms-panel')">New milestone</button>
    </div>

    <div class="box inline-edit-panel" id="new-ms-panel" style="margin-bottom:16px">
      <h3 style="margin:0 0 10px;font-size:14px">Create a new milestone</h3>
      <form method="post" action="/sim/milestones" style="display:flex;flex-direction:column;gap:10px">
        <div class="form-grid">
          <input type="text" name="title" required placeholder="例: v1.6.0（夏季リリース）"/>
          <input type="date" name="due_on"/>
        </div>
        <input type="text" name="description" placeholder="マイルストーンの説明（任意）"/>
        <div style="display:flex;justify-content:flex-end;gap:8px">
          <button type="button" class="btn btn-sm" onclick="togglePanel('new-ms-panel')">Cancel</button>
          <button type="submit" class="btn btn-primary btn-sm">Create milestone</button>
        </div>
      </form>
    </div>

    <div class="box">
      <div class="box-header">
        <div class="state-tabs">
          <a class="state-tab {'active' if norm_state == 'open' else ''}" href="/milestones?state=open">
            {ICON_MILESTONE} {len(open_ms)} Open
          </a>
          <a class="state-tab {'active' if norm_state == 'closed' else ''}" href="/milestones?state=closed">
            {ICON_CHECK} {len(closed_ms)} Closed
          </a>
        </div>
        <span class="small muted">作成・編集・クローズ・削除時に <code>milestone</code> Webhook を送信します</span>
      </div>
      {''.join(rows) if rows else '<div class="empty-state"><strong>該当するマイルストーンはありません</strong></div>'}
    </div>
    """
    return _page_shell(
        title="Milestones",
        active_tab="milestones",
        store=store,
        body_html=body,
        repo_owner=repo_owner,
        repo_name=repo_name,
    )


def render_webhooks_page(
    store: core.MockGheStore,
    *,
    webhook_target_url: str,
    repo_owner: str = "local-enterprise-org",
    repo_name: str = "core-system-repo",
) -> str:
    rows: list[str] = []
    for log in store.webhook_logs:
        is_ok = str(log["status"]).startswith("2")
        badge_cls = "wh-status wh-ok" if is_ok else "wh-status wh-err"
        payload_block = (
            f'<div style="margin-top:8px"><strong>Payload Summary</strong>'
            f'<pre>{html.escape(log["payload_summary"])}</pre></div>'
            if log.get("payload_summary")
            else ""
        )
        rows.append(
            f"""
            <details class="wh-row">
              <summary>
                <div style="display:flex;align-items:center;gap:8px">
                  <span class="{badge_cls}">{html.escape(str(log['status']))}</span>
                  <code>{html.escape(log['event'])}.{html.escape(log['action'])}</code>
                </div>
                <span class="small muted">{html.escape(log['time'])}</span>
              </summary>
              <div class="wh-detail">
                <div><strong>Response</strong><pre>{html.escape(log['response'] or '(empty)')}</pre></div>
                {payload_block}
              </div>
            </details>
            """
        )

    body = f"""
    <div class="toolbar">
      <div>
        <h1 style="margin:0;font-size:20px;font-weight:600">Webhooks — Recent Deliveries</h1>
        <p class="small muted" style="margin:4px 0 0">Target URL: <code>{html.escape(webhook_target_url)}</code>（HMAC-SHA256 署名付き）</p>
      </div>
      <a href="/webhooks" class="btn">↻ Refresh</a>
    </div>

    <div class="box">
      <div class="box-header">
        <span class="small"><strong>{len(store.webhook_logs)}</strong> recent deliveries</span>
        <span class="small muted">行をクリックするとレスポンス・ペイロード詳細を展開します</span>
      </div>
      {''.join(rows) if rows else '<div class="empty-state"><strong>まだ Webhook 送信履歴はありません</strong><p class="small">Issues や Milestones を操作するとここに配信ログが表示されます。</p></div>'}
    </div>
    """
    return _page_shell(
        title="Webhooks",
        active_tab="webhooks",
        store=store,
        body_html=body,
        repo_owner=repo_owner,
        repo_name=repo_name,
    )
