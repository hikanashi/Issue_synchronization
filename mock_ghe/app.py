from __future__ import annotations

import json
import os
from typing import Any

import httpx
from fastapi import FastAPI, Form, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import core
import ui

WEBHOOK_TARGET_URL = os.getenv(
    "WEBHOOK_TARGET_URL", "http://backend:8000/webhooks/github"
)
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "docker-local-webhook-secret")
SELF_BASE_URL = os.getenv("MOCK_GHE_INTERNAL_URL", "http://mock-ghe:8002")
REPO_OWNER = os.getenv("GITHUB_REPO_OWNER", "local-enterprise-org")
REPO_NAME = os.getenv("GITHUB_REPO_NAME", "core-system-repo")
STATE_FILE = os.getenv("MOCK_GHE_STATE_FILE", "").strip()

app = FastAPI(title="Mock GitHub Enterprise Cloud (Developer Side)")


def send_webhook(event_type: str, payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sig = core.compute_hmac_signature(raw, WEBHOOK_SECRET)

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
        resp_body = resp.text[:400]
    except Exception as exc:
        status_str = f"ERR: {exc}"
        resp_body = ""

    summary = json.dumps(payload, ensure_ascii=False, indent=2)
    STORE.record_webhook_log(
        event_type=event_type,
        action=str(payload.get("action", "")),
        status=status_str,
        response=resp_body,
        payload_summary=summary,
    )


STORE = core.MockGheStore(
    repo_owner=REPO_OWNER,
    repo_name=REPO_NAME,
    webhook_dispatcher=send_webhook,
    state_file=STATE_FILE or None,
)


def _parse_optional_int(raw: str) -> int | None:
    val = (raw or "").strip()
    if not val:
        return None
    try:
        return int(val)
    except ValueError:
        return None


class CreateIssueReq(BaseModel):
    title: str
    body: str = ""
    labels: list[str] = Field(default_factory=list)


class UpdateIssueReq(BaseModel):
    title: str | None = None
    body: str | None = None


class CreateCommentReq(BaseModel):
    body: str


@app.post("/repos/{owner}/{repo}/issues", status_code=201)
def ghe_api_create_issue(owner: str, repo: str, req: CreateIssueReq) -> dict[str, Any]:
    issue = STORE.api_create_issue(req.title, req.body, req.labels)
    return STORE.format_issue_payload(issue)


@app.patch("/repos/{owner}/{repo}/issues/{issue_number}")
def ghe_api_update_issue(
    owner: str, repo: str, issue_number: int, req: UpdateIssueReq
) -> dict[str, Any]:
    try:
        issue = STORE.api_update_issue(issue_number, title=req.title, body=req.body)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return STORE.format_issue_payload(issue)


@app.post("/repos/{owner}/{repo}/issues/{issue_number}/comments", status_code=201)
def ghe_api_create_comment(
    owner: str, repo: str, issue_number: int, req: CreateCommentReq
) -> dict[str, Any]:
    try:
        cmt = STORE.api_create_comment(issue_number, req.body)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return {
        "id": cmt["id"],
        "body": cmt["body"],
        "created_at": cmt["created_at"],
        "html_url": f"http://localhost:8002/issues/{issue_number}#comment-{cmt['id']}",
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
    return Response(content=core.SAMPLE_PNG_BYTES, media_type="image/png")


@app.get("/sim/assets/{filename}")
def sim_preview_asset(filename: str) -> Response:
    return Response(content=core.SAMPLE_PNG_BYTES, media_type="image/png")


@app.get("/", response_class=HTMLResponse)
@app.get("/issues", response_class=HTMLResponse)
def issues_list_page(
    state: str = "open",
    label: str = "",
    milestone: str = "",
    q: str = "",
) -> str:
    return ui.render_issues_list_page(
        STORE,
        state=state,
        label=label,
        milestone=milestone,
        q=q,
        repo_owner=REPO_OWNER,
        repo_name=REPO_NAME,
    )


@app.get("/issues/new", response_class=HTMLResponse)
def new_issue_page() -> str:
    return ui.render_new_issue_page(
        STORE,
        repo_owner=REPO_OWNER,
        repo_name=REPO_NAME,
    )


@app.get("/issues/{issue_number}", response_class=HTMLResponse)
def issue_detail_page(issue_number: int) -> HTMLResponse:
    status_code = 200 if issue_number in STORE.issues else 404
    html_body = ui.render_issue_detail_page(
        STORE,
        issue_number,
        repo_owner=REPO_OWNER,
        repo_name=REPO_NAME,
    )
    return HTMLResponse(content=html_body, status_code=status_code)


@app.get("/milestones", response_class=HTMLResponse)
def milestones_page(state: str = "open") -> str:
    return ui.render_milestones_page(
        STORE,
        state=state,
        repo_owner=REPO_OWNER,
        repo_name=REPO_NAME,
    )


@app.get("/webhooks", response_class=HTMLResponse)
def webhooks_page() -> str:
    return ui.render_webhooks_page(
        STORE,
        webhook_target_url=WEBHOOK_TARGET_URL,
        repo_owner=REPO_OWNER,
        repo_name=REPO_NAME,
    )


@app.post("/sim/issues")
async def sim_create_issue(request: Request) -> RedirectResponse:
    form = await request.form()
    title = str(form.get("title", "")).strip()
    body = str(form.get("body", ""))
    milestone_num = _parse_optional_int(str(form.get("milestone_num", "")))

    labels = [str(v) for v in form.getlist("labels") if str(v).strip()]
    if str(form.get("is_customer_portal", "")) == "true":
        labels.append(core.PORTAL_LABEL)
    cat_label = str(form.get("category_label", "")).strip()
    if cat_label:
        labels.append(cat_label)

    issue = await run_in_threadpool(
        STORE.sim_create_issue, title, body, labels, milestone_num
    )
    return RedirectResponse(url=f"/issues/{issue['number']}", status_code=303)


@app.post("/sim/issues/{issue_number}/edit")
def sim_edit_issue(
    issue_number: int,
    title: str = Form(...),
    body: str = Form(""),
) -> RedirectResponse:
    try:
        STORE.sim_edit_issue(issue_number, title=title, body=body)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return RedirectResponse(url=f"/issues/{issue_number}", status_code=303)


@app.post("/sim/issues/{issue_number}/sidebar")
async def sim_update_sidebar(issue_number: int, request: Request) -> RedirectResponse:
    form = await request.form()
    labels = [str(v) for v in form.getlist("labels") if str(v).strip()]
    milestone_num = _parse_optional_int(str(form.get("milestone_num", "")))
    try:
        await run_in_threadpool(
            STORE.sim_update_sidebar, issue_number, labels, milestone_num
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return RedirectResponse(url=f"/issues/{issue_number}", status_code=303)


@app.post("/sim/issues/{issue_number}/state")
def sim_set_issue_state(
    issue_number: int,
    state: str = Form("open"),
    state_reason: str = Form("completed"),
) -> RedirectResponse:
    try:
        STORE.sim_set_issue_state(
            issue_number, state=state, state_reason=state_reason
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return RedirectResponse(url=f"/issues/{issue_number}", status_code=303)


@app.post("/sim/issues/{issue_number}/delete")
def sim_delete_issue(issue_number: int) -> RedirectResponse:
    try:
        STORE.sim_delete_issue(issue_number)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return RedirectResponse(url="/issues", status_code=303)


@app.post("/sim/issues/{issue_number}/update")
def sim_update_issue_legacy(
    issue_number: int,
    state: str = Form("open"),
    status_label: str = Form(""),
    milestone_num: str = Form(""),
    portal_visible: str = Form(""),
) -> RedirectResponse:
    try:
        STORE.sim_legacy_update_issue(
            issue_number,
            state=state,
            status_label=status_label,
            milestone_num=_parse_optional_int(milestone_num),
            portal_visible=(portal_visible == "true"),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return RedirectResponse(url=f"/issues/{issue_number}", status_code=303)


@app.post("/sim/issues/{issue_number}/comments")
def sim_post_developer_comment(
    issue_number: int,
    body: str = Form(...),
    attach_sample_image: str = Form(""),
) -> RedirectResponse:
    try:
        cmt = STORE.sim_create_comment(
            issue_number,
            body=body,
            attach_sample_image=(attach_sample_image == "true"),
            self_base_url=SELF_BASE_URL,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return RedirectResponse(
        url=f"/issues/{issue_number}#comment-{cmt['id']}", status_code=303
    )


@app.post("/sim/issues/{issue_number}/comments/{comment_id}/edit")
def sim_edit_comment(
    issue_number: int,
    comment_id: int,
    body: str = Form(...),
) -> RedirectResponse:
    try:
        STORE.sim_edit_comment(issue_number, comment_id, body=body)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue or comment not found") from exc
    return RedirectResponse(
        url=f"/issues/{issue_number}#comment-{comment_id}", status_code=303
    )


@app.post("/sim/issues/{issue_number}/comments/{comment_id}/delete")
def sim_delete_comment(issue_number: int, comment_id: int) -> RedirectResponse:
    try:
        STORE.sim_delete_comment(issue_number, comment_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Issue not found") from exc
    return RedirectResponse(url=f"/issues/{issue_number}", status_code=303)


@app.post("/sim/milestones")
def sim_create_milestone(
    title: str = Form(...),
    due_on: str = Form(""),
    description: str = Form(""),
) -> RedirectResponse:
    STORE.sim_create_milestone(title=title, due_on=due_on, description=description)
    return RedirectResponse(url="/milestones", status_code=303)


@app.post("/sim/milestones/{milestone_num}/edit")
def sim_edit_milestone(
    milestone_num: int,
    title: str = Form(...),
    due_on: str = Form(""),
    description: str = Form(""),
) -> RedirectResponse:
    try:
        STORE.sim_edit_milestone(
            milestone_num, title=title, due_on=due_on, description=description
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Milestone not found") from exc
    return RedirectResponse(url="/milestones", status_code=303)


@app.post("/sim/milestones/{milestone_num}/state")
def sim_set_milestone_state(
    milestone_num: int,
    state: str = Form("open"),
) -> RedirectResponse:
    try:
        STORE.sim_set_milestone_state(milestone_num, state=state)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Milestone not found") from exc
    target_tab = "closed" if state == "closed" else "open"
    return RedirectResponse(url=f"/milestones?state={target_tab}", status_code=303)


@app.post("/sim/milestones/{milestone_num}/delete")
def sim_delete_milestone(milestone_num: int) -> RedirectResponse:
    try:
        STORE.sim_delete_milestone(milestone_num)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Milestone not found") from exc
    return RedirectResponse(url="/milestones", status_code=303)
