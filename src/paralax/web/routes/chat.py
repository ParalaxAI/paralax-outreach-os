"""Agent chats and the live activity feed (owner, 21 Nov 2026).

GET  /chat?agent=&campaign=                the thread (HTML fragment, polled every few seconds)
POST /chat                                 the owner writes (agent, campaign, body)
POST /chat/action                          the owner presses an action's button
POST /chat/note/<id>/withdraw              withdraw a standing note
POST /chat/decide/<approval_id>            approve / reject an agent decision from its chat
GET  /activity?agent=&campaign=            the live activity lines (HTML fragment, polled)

Posts from the page's script carry ``X-Requested-With: fetch`` and get the new thread back; a plain form post
(no script) is redirected back to where it came from.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup
from sqlalchemy.orm import Session

from paralax.db.models import Approval, User
from paralax.services import agent_chat, owner_notes
from paralax.web.auth import csrf_token, require_user
from paralax.web.chat_views import activity_view, thread_view
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect

router = APIRouter()

NO_STORE = {"Cache-Control": "no-store"}


def _fragment(request: Request, name: str, ctx: dict[str, Any]) -> HTMLResponse:
    token = csrf_token(request)
    full = {
        "csrf_token": token,
        "csrf_field": Markup('<input type="hidden" name="csrf_token" value="%s">') % token,
        "user": getattr(request.state, "user", None),
        **ctx,
    }
    resp = request.app.state.templates.TemplateResponse(request, name, full)
    resp.headers.update(NO_STORE)
    return resp


def _scope(agent: str, campaign: str) -> tuple[str, str | None]:
    agent = (agent or "").strip()
    if agent and agent not in agent_chat.agents():
        agent = ""
    return agent, (campaign or "").strip() or None


def _back(agent: str, campaign_id: str | None) -> str:
    if agent:
        return f"/?agent={agent}&tab=chat" + (f"&campaign={campaign_id}" if campaign_id else "")
    return "/" + (f"?campaign={campaign_id}" if campaign_id else "") + "#team-chat"


def _is_fetch(request: Request) -> bool:
    return request.headers.get("x-requested-with", "").lower() == "fetch"


def _thread(
    request: Request, db: Session, agent: str, campaign_id: str | None, error: str = ""
) -> HTMLResponse:
    view = thread_view(db, agent, campaign_id, request.app.state.clock.now())
    return _fragment(request, "chat_thread.html", {"t": view, "error": error})


@router.get("/chat")
async def chat_thread(
    request: Request,
    agent: str = "",
    campaign: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    a, cid = _scope(agent, campaign)
    return _thread(request, db, a, cid)


async def _done(
    request: Request, db: Session, agent: str, cid: str | None, error: str = "", ok: str = ""
) -> Any:
    if error:
        db.rollback()
    else:
        db.commit()
    if _is_fetch(request):
        return _thread(request, db, agent, cid, error)
    if error:
        flash(request, error, "error")
    elif ok:
        flash(request, ok, "info")
    return redirect(_back(agent, cid))


@router.post("/chat")
async def chat_send(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    form = await request.form()
    agent, cid = _scope(str(form.get("agent", "")), str(form.get("campaign", "")))
    try:
        agent_chat.post_owner_message(
            db,
            agent=agent,
            campaign_id=cid,
            body=str(form.get("body", "")),
            user_id=user.id,
            clock=request.app.state.clock,
            about_company_id=str(form.get("about_company", "")).strip() or None,
        )
    except agent_chat.ChatError as exc:
        return await _done(request, db, agent, cid, error=str(exc))
    return await _done(request, db, agent, cid, ok="Sent. The reply appears in a few seconds.")


@router.post("/chat/action")
async def chat_action(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    form = await request.form()
    agent, cid = _scope(str(form.get("agent", "")), str(form.get("campaign", "")))
    try:
        result = agent_chat.run_action(
            db,
            message_id=str(form.get("message_id", "")),
            action_id=str(form.get("action_id", "")),
            decision=str(form.get("decision", "")),
            user_id=user.id,
            clock=request.app.state.clock,
        )
    except agent_chat.ChatError as exc:
        return await _done(request, db, agent, cid, error=str(exc))
    return await _done(request, db, agent, cid, ok=result)


@router.post("/chat/note/{note_id}/withdraw")
async def chat_withdraw_note(
    note_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    form = await request.form()
    agent, cid = _scope(str(form.get("agent", "")), str(form.get("campaign", "")))
    note = owner_notes.withdraw_note(db, note_id, user_id=user.id, clock=request.app.state.clock)
    if note is None:
        return await _done(request, db, agent, cid, error="That note is gone.")
    return await _done(request, db, agent, cid, ok="Note withdrawn: agents stop following it from now on.")


@router.post("/chat/decide/{approval_id}")
async def chat_decide(
    approval_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    """Approve or reject an agent's proposal from its chat. Only "decision" approvals; the brief, target list
    and message samples are decided on the Approvals page, where the whole item can be read."""
    from paralax.services.campaigns import ApprovalError, decide_approval

    form = await request.form()
    agent, cid = _scope(str(form.get("agent", "")), str(form.get("campaign", "")))
    decision = str(form.get("decision", ""))
    approval = db.get(Approval, approval_id)
    if approval is None or approval.kind != "decision" or decision not in ("approved", "rejected"):
        return await _done(request, db, agent, cid, error="That cannot be decided here.")
    try:
        decide_approval(
            db,
            approval_id,
            user=user,
            decision=decision,
            notes="decided from the agent's chat",
            clock=request.app.state.clock,
        )
    except (ApprovalError, ImportError) as exc:
        return await _done(request, db, agent, cid, error=f"Not recorded: {exc}")
    return await _done(request, db, agent, cid, ok=f"Proposal {decision}.")


@router.get("/activity")
async def activity_feed(
    request: Request,
    agent: str = "",
    campaign: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    a, cid = _scope(agent, campaign)
    return _fragment(
        request, "activity_lines.html", {"feed": activity_view(db, agent=a, campaign_id=cid or "")}
    )
