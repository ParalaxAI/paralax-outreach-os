"""Replies: one place to see and answer every inbound reply (email, WhatsApp, LinkedIn)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from paralax.db.models import ClientProject, HumanTask, User
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.inbox import (
    CHANNELS,
    CannotAnswer,
    channel_label,
    close_task,
    load_conversation,
    load_conversations,
    queue_answer,
    suggested_draft,
    task_reasons,
    thread_lines,
)
from paralax.web.render import flash, redirect, render

router = APIRouter()

SHOW = {"needs_me": "Needs me", "all": "All", "opted_out": "Opted out"}


@router.get("/inbox")
async def inbox_page(
    request: Request,
    show: str = "needs_me",
    channel: str = "",
    project_id: str = "",
    campaign_id: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    if show not in SHOW:
        show = "needs_me"
    if channel not in CHANNELS:
        channel = ""
    every = load_conversations(db)
    if project_id:
        project = db.get(ClientProject, project_id)
        if project is None or (project.owner_user_id != user.id and user.role != "admin"):
            raise HTTPException(404, "Business not found.")
        every = [c for c in every if c.campaign and c.campaign.project_id == project_id]
    if campaign_id:
        every = [c for c in every if c.campaign and c.campaign.id == campaign_id]
    if channel:
        every = [c for c in every if channel in c.channels]
    counts = {
        "needs_me": sum(1 for c in every if c.needs_me),
        "all": len(every),
        "opted_out": sum(1 for c in every if c.opted_out),
    }
    if show == "needs_me":
        rows = [c for c in every if c.needs_me]
    elif show == "opted_out":
        rows = [c for c in every if c.opted_out]
    else:
        rows = every
    return render(
        request,
        db,
        "inbox.html",
        {
            "rows": rows,
            "project_id": project_id,
            "campaign_id": campaign_id,
            "show": show,
            "shows": SHOW,
            "counts": counts,
            "channel": channel,
            "channels": CHANNELS,
            "channel_label": channel_label,
        },
    )


@router.get("/inbox/{lead_id}")
async def inbox_conversation(
    lead_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    conv = load_conversation(db, lead_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="No replies from this person.")
    tasks = [{"task": t, "reasons": task_reasons(t)} for t in conv.open_tasks]
    draft = next((d for d in (suggested_draft(t) for t in conv.open_tasks) if d), "")
    return render(
        request,
        db,
        "inbox_conversation.html",
        {
            "c": conv,
            "lines": thread_lines(db, conv.lead.id),
            "tasks": tasks,
            "draft": draft,
            "channel_label": channel_label,
            "tz": conv.campaign.timezone if conv.campaign is not None else None,
        },
    )


@router.post("/inbox/{lead_id}/reply")
async def inbox_reply(
    lead_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    form = await request.form()
    body = str(form.get("body", ""))
    back = f"/inbox/{lead_id}"
    try:
        msg = queue_answer(db, lead_id=lead_id, body=body, user=user, clock=request.app.state.clock)
    except CannotAnswer as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(back)
    except ImportError as exc:  # a collaborator module (queue) is not deployed yet
        db.rollback()
        flash(request, f"Not sent: a required component is missing ({exc.name}).", "error")
        return redirect(back)
    db.commit()
    flash(
        request,
        f"Your answer is queued on {channel_label(msg.channel)}. The usual safety checks run before it "
        "goes out.",
        "info",
    )
    return redirect(back)


@router.post("/inbox/tasks/{task_id}")
async def inbox_task(
    task_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    form = await request.form()
    status = str(form.get("status", ""))
    task = db.get(HumanTask, task_id)
    if task is None:
        flash(request, "That task no longer exists.", "error")
        return redirect("/inbox")
    back = f"/inbox/{task.lead_id}" if task.lead_id else "/inbox"
    if task.status != "open":
        flash(request, "That task was already closed.", "info")
        return redirect(back)
    try:
        close_task(db, task, status=status, user=user, clock=request.app.state.clock)
    except CannotAnswer as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(back)
    db.commit()
    flash(request, "Task marked done." if status == "done" else "Task dismissed.", "info")
    return redirect(back)
