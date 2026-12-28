"""Local GitHub Enterprise Cloud (GHEC) Simulator for Docker Compose testing.

Provides:
1. GHEC-compatible REST API endpoints for Issue & Comment creation and private asset download.
2. Interactive Web UI (http://localhost:8002) representing the private GHEC repository,
   allowing developers to view Markdown issues, assign Milestones, update status labels,
   post internal or `/public` comments (with private PNG attachment simulation),
   create internal/agency issues, and dispatch real HMAC-SHA256 signed Webhooks to backend.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import struct
import zlib
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import FastAPI, Form, Header, HTTPException, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

WEBHOOK_TARGET_URL = os.getenv(
    "WEBHOOK_TARGET_URL", "http://backend:8000/webhooks/github"
)
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "docker-local-webhook-secret")
SELF_BASE_URL = os.getenv("MOCK_GHE_INTERNAL_URL", "http://mock-ghe:8002")
REPO_OWNER = os.getenv("GITHUB_REPO_OWNER", "local-enterprise-org")
REPO_NAME = os.getenv("GITHUB_REPO_NAME", "core-system-repo")

app = FastAPI(title="Mock GitHub Enterprise Cloud (Developer Side)")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _make_sample_png() -> bytes:
    """Generate a valid 160x80 blue/teal diagram PNG using pure stdlib."""
    width, height = 160, 80
    raw_rows: list[bytes] = []
    for y in range(height):
        row = bytearray([0])  # filter type 0
        for x in range(width):
            border = x < 3 or x >= width - 3 or y < 3 or y >= height - 3
            grid = (x % 20 == 0) or (y % 20 == 0)
            if border:
                row.extend((30, 64, 175))  # deep blue border
            elif 30 <= x <= 130 and 25 <= y <= 55:
                row.extend((16, 185, 129))  # emerald box
            elif grid:
                row.extend((203, 213, 225))
            else:
                row.extend((241, 245, 249))
        raw_rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(raw_rows))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


SAMPLE_PNG_BYTES = _make_sample_png()

# --- In-Memory Simulated GHEC Repository State ---

MILESTONES: dict[int, dict[str, Any]] = {
    1: {
        "number": 1,
        "title": "v1.4.0（2027年2月リリース）",
        "description": "操作性向上・CSV機能強化リリース",
        "state": "open",
        "due_on": "2027-02-28T00:00:00Z",
    },
    2: {
        "number": 2,
        "title": "v1.5.0（2027年4月リリース）",
        "description": "春季定期機能アップデート",
        "state": "open",
        "due_on": "2027-04-30T00:00:00Z",
    },
}

ISSUES: dict[int, dict[str, Any]] = {
    1: {
        "number": 1,
        "title": "[社内極秘] RDS PostgreSQL バージョンアップ・脆弱性パッチ計画",
        "body": "社内開発タスクです。`customer-portal` ラベルが付いていないため、顧客ポータルには一切公開されません。",
        "state": "open",
        "labels": ["internal", "infra"],
        "milestone": None,
        "created_at": now_iso(),
        "comments": [],
    }
}

NEXT_IDS = {"issue": 2, "comment": 1001, "milestone": 3}
WEBHOOK_LOGS: list[dict[str, Any]] = []


def send_webhook(event_type: str, payload: dict[str, Any]) -> None:
    enriched_payload = dict(payload)
    enriched_payload.setdefault(
        "repository", {"full_name": f"{REPO_OWNER}/{REPO_NAME}"}
    )
    raw = json.dumps(enriched_payload, ensure_ascii=False).encode("utf-8")
    sig = "sha256=" + hmac.new(WEBHOOK_SECRET.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    status_str = "pending"
    resp_body = ""
    try:
        resp = httpx.post(
            WEBHOOK_TARGET_URL,
            content=raw,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": event_type,
                "X-Hub-Signature-256": sig,
            },
            timeout=10.0,
        )
        status_str = f"{resp.status_code}"
        resp_body = resp.text[:300]
    except Exception as exc:
        status_str = f"ERR: {exc}"

    WEBHOOK_LOGS.insert(
        0,
        {
            "time": now_iso(),
            "event": event_type,
            "action": payload.get("action", ""),
            "status": status_str,
            "response": resp_body,
        },
    )
    del WEBHOOK_LOGS[20:]


def _format_issue_payload(issue: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": issue["number"],
        "title": issue["title"],
        "body": issue["body"],
        "state": issue["state"],
        "labels": [{"name": name} for name in issue["labels"]],
        "milestone": issue["milestone"],
        "created_at": issue["created_at"],
        "html_url": f"http://localhost:8002/#issue-{issue['number']}",
    }


# --- GHEC Compatible REST API (called by backend) ---


class CreateIssueReq(BaseModel):
    title: str
    body: str = ""
    labels: list[str] = Field(default_factory=list)


class CreateCommentReq(BaseModel):
    body: str


@app.post("/repos/{owner}/{repo}/issues", status_code=201)
def ghe_api_create_issue(owner: str, repo: str, req: CreateIssueReq) -> dict[str, Any]:
    num = NEXT_IDS["issue"]
    NEXT_IDS["issue"] += 1
    issue = {
        "number": num,
        "title": req.title,
        "body": req.body,
        "state": "open",
        "labels": list(req.labels),
        "milestone": None,
        "created_at": now_iso(),
        "comments": [],
    }
    ISSUES[num] = issue
    return _format_issue_payload(issue)


@app.post("/repos/{owner}/{repo}/issues/{issue_number}/comments", status_code=201)
def ghe_api_create_comment(
    owner: str, repo: str, issue_number: int, req: CreateCommentReq
) -> dict[str, Any]:
    issue = ISSUES.get(issue_number)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    cid = NEXT_IDS["comment"]
    NEXT_IDS["comment"] += 1
    cmt = {
        "id": cid,
        "body": req.body,
        "author": "github-app[bot] (Portal Sync)",
        "created_at": now_iso(),
    }
    issue["comments"].append(cmt)
    return {
        "id": cid,
        "body": cmt["body"],
        "created_at": cmt["created_at"],
        "html_url": f"http://localhost:8002/#comment-{cid}",
    }


@app.get("/private-assets/{filename}")
def ghe_private_asset(
    filename: str, authorization: str | None = Header(default=None)
) -> Response:
    """Simulates a private GHEC user-attachment image requiring GitHub App Bearer token."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Private GHEC asset requires GitHub App Bearer token",
        )
    return Response(content=SAMPLE_PNG_BYTES, media_type="image/png")


# --- Interactive Developer Simulator Actions (triggers signed Webhooks) ---


@app.post("/sim/issues")
def sim_create_issue(
    title: str = Form(...),
    body: str = Form(""),
    category_label: str = Form(""),
    is_customer_portal: str = Form(""),
) -> RedirectResponse:
    num = NEXT_IDS["issue"]
    NEXT_IDS["issue"] += 1
    labels: list[str] = []
    if is_customer_portal == "true":
        labels.append("customer-portal")
    if category_label:
        labels.append(category_label)

    issue = {
        "number": num,
        "title": title.strip(),
        "body": body,
        "state": "open",
        "labels": labels,
        "milestone": None,
        "created_at": now_iso(),
        "comments": [],
    }
    ISSUES[num] = issue
    send_webhook("issues", {"action": "opened", "issue": _format_issue_payload(issue)})
    return RedirectResponse(url=f"/#issue-{num}", status_code=303)


@app.post("/sim/issues/{issue_number}/update")
def sim_update_issue(
    issue_number: int,
    state: str = Form("open"),
    status_label: str = Form(""),
    milestone_num: str = Form(""),
    portal_visible: str = Form(""),
) -> RedirectResponse:
    issue = ISSUES.get(issue_number)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    was_portal = "customer-portal" in issue["labels"]
    now_portal = portal_visible == "true"

    # Preserve category & custom labels, replace status:* and customer-portal
    kept_labels = [
        l
        for l in issue["labels"]
        if not l.startswith("status:") and l != "customer-portal"
    ]
    if now_portal:
        kept_labels.insert(0, "customer-portal")
    if status_label:
        kept_labels.append(status_label)

    issue["labels"] = kept_labels
    issue["state"] = state

    if milestone_num and int(milestone_num) in MILESTONES:
        issue["milestone"] = MILESTONES[int(milestone_num)]
        action = "milestoned"
    else:
        issue["milestone"] = None
        action = "edited"

    if was_portal and not now_portal:
        action = "unlabeled"
    elif not was_portal and now_portal:
        action = "labeled"

    send_webhook("issues", {"action": action, "issue": _format_issue_payload(issue)})
    return RedirectResponse(url=f"/#issue-{issue_number}", status_code=303)


@app.post("/sim/issues/{issue_number}/comments")
def sim_post_developer_comment(
    issue_number: int,
    body: str = Form(...),
    attach_sample_image: str = Form(""),
) -> RedirectResponse:
    issue = ISSUES.get(issue_number)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    full_body = body.strip()
    if attach_sample_image == "true":
        img_url = f"{SELF_BASE_URL}/private-assets/dev-diagram.png"
        full_body = f"{full_body}\n\n![開発チーム添付図]({img_url})"

    cid = NEXT_IDS["comment"]
    NEXT_IDS["comment"] += 1
    cmt = {
        "id": cid,
        "body": full_body,
        "author": "dev-engineer (GHEC Developer)",
        "created_at": now_iso(),
    }
    issue["comments"].append(cmt)

    send_webhook(
        "issue_comment",
        {
            "action": "created",
            "issue": _format_issue_payload(issue),
            "comment": {
                "id": cid,
                "body": full_body,
                "created_at": cmt["created_at"],
            },
        },
    )
    return RedirectResponse(url=f"/#issue-{issue_number}", status_code=303)


@app.post("/sim/issues/{issue_number}/comments/{comment_id}/delete")
def sim_delete_comment(issue_number: int, comment_id: int) -> RedirectResponse:
    issue = ISSUES.get(issue_number)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    target = next((c for c in issue["comments"] if c["id"] == comment_id), None)
    if target:
        issue["comments"] = [c for c in issue["comments"] if c["id"] != comment_id]
        send_webhook(
            "issue_comment",
            {
                "action": "deleted",
                "issue": _format_issue_payload(issue),
                "comment": {"id": comment_id, "body": target["body"]},
            },
        )
    return RedirectResponse(url=f"/#issue-{issue_number}", status_code=303)


@app.post("/sim/milestones")
def sim_create_milestone(
    title: str = Form(...),
    due_on: str = Form(""),
    description: str = Form(""),
) -> RedirectResponse:
    num = NEXT_IDS["milestone"]
    NEXT_IDS["milestone"] += 1
    ms = {
        "number": num,
        "title": title.strip(),
        "description": description.strip(),
        "state": "open",
        "due_on": f"{due_on}T00:00:00Z" if due_on else None,
    }
    MILESTONES[num] = ms
    send_webhook("milestone", {"action": "created", "milestone": ms})
    return RedirectResponse(url="/", status_code=303)


# --- Developer Console HTML UI ---


@app.get("/", response_class=HTMLResponse)
def developer_console() -> str:
    png_b64 = base64.b64encode(SAMPLE_PNG_BYTES).decode("ascii")
    ms_options_all = ['<option value="">（未割当）</option>'] + [
        f'<option value="{m["number"]}">{html.escape(m["title"])}</option>'
        for m in MILESTONES.values()
    ]

    issue_cards: list[str] = []
    for num in sorted(ISSUES.keys(), reverse=True):
        iss = ISSUES[num]
        labels_html = " ".join(
            f'<span class="badge {"badge-portal" if l == "customer-portal" else ""}">{html.escape(l)}</span>'
            for l in iss["labels"]
        )
        cur_status = next((l for l in iss["labels"] if l.startswith("status:")), "")
        cur_ms = iss["milestone"]["number"] if iss["milestone"] else ""
        has_portal = "customer-portal" in iss["labels"]

        ms_opts = ['<option value="">（未割当）</option>']
        for m in MILESTONES.values():
            sel = "selected" if m["number"] == cur_ms else ""
            ms_opts.append(
                f'<option value="{m["number"]}" {sel}>{html.escape(m["title"])}</option>'
            )

        status_choices = [
            ("", "ステータスラベルなし（受付済/完了）"),
            ("status:in-review", "status:in-review（検討中）"),
            ("status:planned", "status:planned（対応予定）"),
            ("status:in-progress", "status:in-progress（開発中）"),
            ("status:released", "status:released（リリース済）"),
        ]
        st_opts = [
            f'<option value="{val}" {"selected" if val == cur_status else ""}>{label}</option>'
            for val, label in status_choices
        ]

        cmts_html: list[str] = []
        for c in iss["comments"]:
            is_pub = c["body"].lstrip().startswith(("/public", "[顧客共有]"))
            is_bot = "<!-- portal-comment-id:" in c["body"]
            tag = (
                '<span class="tag-cust">顧客ポータルから同期</span>'
                if is_bot
                else (
                    '<span class="tag-pub">顧客公開 (/public)</span>'
                    if is_pub
                    else '<span class="tag-int">社内専用メモ（顧客非公開）</span>'
                )
            )
            cmts_html.append(
                f"""
                <div class="comment" id="comment-{c['id']}">
                  <div class="comment-hdr">
                    <div><strong>{html.escape(c['author'])}</strong> {tag} <small>{html.escape(c['created_at'])}</small></div>
                    <form method="post" action="/sim/issues/{num}/comments/{c['id']}/delete" style="margin:0">
                      <button type="submit" class="btn-del">削除</button>
                    </form>
                  </div>
                  <pre>{html.escape(c['body'])}</pre>
                </div>
                """
            )

        issue_cards.append(
            f"""
            <div class="card" id="issue-{num}">
              <div class="issue-hdr">
                <div>
                  <span class="issue-num">#{num}</span>
                  <span class="state-{iss['state']}">{iss['state'].upper()}</span>
                  <strong>{html.escape(iss['title'])}</strong>
                </div>
                <div>{labels_html}</div>
              </div>
              <details open>
                <summary>変換されたIssue Markdown本文を表示</summary>
                <pre class="md-box">{html.escape(iss['body'])}</pre>
              </details>

              <form method="post" action="/sim/issues/{num}/update" class="ctrl-grid">
                <label>Issue状態:
                  <select name="state">
                    <option value="open" {"selected" if iss["state"] == "open" else ""}>open</option>
                    <option value="closed" {"selected" if iss["state"] == "closed" else ""}>closed</option>
                  </select>
                </label>
                <label>進行ラベル:
                  <select name="status_label">{''.join(st_opts)}</select>
                </label>
                <label>マイルストーン:
                  <select name="milestone_num">{''.join(ms_opts)}</select>
                </label>
                <label class="chk">
                  <input type="checkbox" name="portal_visible" value="true" {"checked" if has_portal else ""}/>
                  <code>customer-portal</code> ラベル（顧客公開）
                </label>
                <button type="submit" class="btn-primary">更新してWebhook送信</button>
              </form>

              <div class="comments-sec">
                <h4>Issueコメント ({len(iss['comments'])}件)</h4>
                {''.join(cmts_html) if cmts_html else '<p class="muted">コメントはまだありません</p>'}
                <form method="post" action="/sim/issues/{num}/comments" class="cmt-form">
                  <textarea name="body" rows="3" required placeholder="例: /public ご要望ありがとうございます。v1.4.0で対応いたします。&#10;（※先頭に /public または [顧客共有] を付けない場合は社内メモとなり顧客側には表示されません）"></textarea>
                  <div class="cmt-actions">
                    <label class="chk">
                      <input type="checkbox" name="attach_sample_image" value="true"/>
                      サンプル非公開GHEC画像を添付 <img src="data:image/png;base64,{png_b64}" style="height:20px;vertical-align:middle;border-radius:3px"/>（S3自動複製テスト）
                    </label>
                    <button type="submit" class="btn-primary">GHECコメント投稿</button>
                  </div>
                </form>
              </div>
            </div>
            """
        )

    logs_html = "".join(
        f"<tr><td>{html.escape(l['time'])}</td><td><code>{html.escape(l['event'])}.{html.escape(l['action'])}</code></td><td>{html.escape(l['status'])}</td><td><code>{html.escape(l['response'])}</code></td></tr>"
        for l in WEBHOOK_LOGS
    )

    return f"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8"/>
  <title>Mock GitHub Enterprise Cloud — 開発チーム側コンソール</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0d1117; color:#c9d1d9; margin:0; padding:20px; }}
    .wrap {{ max-width: 1100px; margin: 0 auto; }}
    a {{ color:#58a6ff; }}
    .top-bar {{ display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #30363d; padding-bottom:12px; margin-bottom:20px; }}
    .card {{ background:#161b22; border:1px solid #30363d; border-radius:10px; padding:16px; margin-bottom:16px; }}
    .issue-hdr {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px; }}
    .issue-num {{ color:#8b949e; font-weight:bold; margin-right:6px; }}
    .state-open {{ background:#238636; color:#fff; padding:2px 8px; border-radius:12px; font-size:11px; margin-right:8px; }}
    .state-closed {{ background:#8957e5; color:#fff; padding:2px 8px; border-radius:12px; font-size:11px; margin-right:8px; }}
    .badge {{ background:#21262d; border:1px solid #30363d; padding:2px 8px; border-radius:12px; font-size:11px; }}
    .badge-portal {{ background:#1f6feb33; border-color:#58a6ff; color:#58a6ff; }}
    .md-box, pre {{ background:#0d1117; border:1px solid #30363d; border-radius:6px; padding:10px; overflow-x:auto; white-space:pre-wrap; font-size:12px; color:#e6edf3; }}
    .ctrl-grid {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; background:#0d1117; padding:10px; border-radius:8px; margin-top:10px; font-size:12px; }}
    select, input[type=text], input[type=date], textarea {{ background:#161b22; color:#c9d1d9; border:1px solid #30363d; border-radius:6px; padding:6px 8px; font-size:12px; }}
    textarea {{ width:100%; box-sizing:border-box; }}
    .btn-primary {{ background:#238636; color:#fff; border:none; padding:7px 14px; border-radius:6px; cursor:pointer; font-size:12px; font-weight:600; }}
    .btn-primary:hover {{ background:#2ea043; }}
    .btn-del {{ background:#da3633; color:#fff; border:none; padding:3px 8px; border-radius:4px; cursor:pointer; font-size:11px; }}
    .comment {{ border:1px solid #30363d; border-radius:8px; padding:10px; margin-bottom:8px; background:#0d1117; }}
    .comment-hdr {{ display:flex; justify-content:space-between; align-items:center; font-size:12px; margin-bottom:6px; }}
    .tag-pub {{ background:#23863644; color:#3fb950; padding:2px 6px; border-radius:4px; font-size:11px; }}
    .tag-int {{ background:#9e6a0344; color:#d29922; padding:2px 6px; border-radius:4px; font-size:11px; }}
    .tag-cust {{ background:#1f6feb44; color:#58a6ff; padding:2px 6px; border-radius:4px; font-size:11px; }}
    .cmt-actions {{ display:flex; justify-content:space-between; align-items:center; margin-top:8px; flex-wrap:wrap; gap:8px; font-size:12px; }}
    .two-col {{ display:grid; grid-template-columns: 1fr 1fr; gap:16px; margin-bottom:20px; }}
    @media (max-width: 768px) {{ .two-col {{ grid-template-columns: 1fr; }} }}
    table {{ width:100%; border-collapse:collapse; font-size:12px; }}
    th, td {{ border-bottom:1px solid #30363d; padding:6px; text-align:left; }}
    .muted {{ color:#8b949e; font-size:12px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top-bar">
      <div>
        <h2 style="margin:0">🐙 Mock GitHub Enterprise Cloud（非公開リポジトリ開発者画面）</h2>
        <div class="muted">顧客ポータル (<a href="http://localhost:3000" target="_blank">http://localhost:3000</a>) と双方向Webhook同期テストを行えます</div>
      </div>
      <a href="/" class="btn-primary" style="text-decoration:none">↻ 画面更新</a>
    </div>

    <div class="two-col">
      <div class="card">
        <h3 style="margin-top:0;font-size:14px">＋ GHEC側でIssueを新規作成（社内タスク / 代理起票テスト）</h3>
        <form method="post" action="/sim/issues" style="display:flex;flex-direction:column;gap:8px">
          <input type="text" name="title" required placeholder="Issueタイトル"/>
          <textarea name="body" rows="2" placeholder="Issue本文（Markdown）"></textarea>
          <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;font-size:12px">
            <select name="category_label">
              <option value="">カテゴリラベルなし（社内Issue）</option>
              <option value="category:feature">category:feature（機能要望）</option>
              <option value="category:bug">category:bug（不具合報告）</option>
              <option value="category:question">category:question（質問・相談）</option>
            </select>
            <label><input type="checkbox" name="is_customer_portal" value="true"/> <code>customer-portal</code> ラベルを付与</label>
            <button type="submit" class="btn-primary">GHEC Issue作成</button>
          </div>
        </form>
      </div>

      <div class="card">
        <h3 style="margin-top:0;font-size:14px">🎯 GHECマイルストーン追加</h3>
        <form method="post" action="/sim/milestones" style="display:flex;flex-direction:column;gap:8px">
          <div style="display:flex;gap:8px">
            <input type="text" name="title" required placeholder="例: v1.6.0（夏季リリース）" style="flex:1"/>
            <input type="date" name="due_on"/>
          </div>
          <input type="text" name="description" placeholder="マイルストーンの説明"/>
          <div><button type="submit" class="btn-primary">マイルストーン作成 & Webhook送信</button></div>
        </form>
      </div>
    </div>

    <h3>リポジトリ内のIssue一覧 ({len(ISSUES)}件)</h3>
    {''.join(issue_cards)}

    <div class="card">
      <h4 style="margin-top:0">最近のWebhook送信ログ → <code>{html.escape(WEBHOOK_TARGET_URL)}</code></h4>
      <table>
        <thead><tr><th>時刻</th><th>イベント</th><th>HTTP応答</th><th>レスポンス</th></tr></thead>
        <tbody>{logs_html or '<tr><td colspan="4" class="muted">まだWebhook送信履歴はありません</td></tr>'}</tbody>
      </table>
    </div>
  </div>
</body>
</html>"""
