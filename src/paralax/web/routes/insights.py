"""Workflow (how Paralax works), Analytics (leads discovered to conversion), Costs (spend per agent) and the
Outreach plan (per campaign: companies, people, channels and drafted first messages)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import BudgetReservation, User, WorkflowBudget
from paralax.services import analytics, costs, outreach_plan, workflow
from paralax.services.results_view import results_page
from paralax.web.approval_views import gate_reason_text
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()


@router.get("/workflow")
async def workflow_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    return render(request, db, "workflow.html", workflow.workflow(db, request.app.state.clock.now()))


@router.get("/analytics")
async def analytics_page(
    request: Request,
    campaign: str = "",
    kind: str = "",
    stage: str = "all",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    """Two kinds of campaign, shown apart (owner, 12 Dec 2026): full campaigns (the default) and "Sending
    messages" campaigns, whose view is requests sent, accepted, first messages, follow-ups and replies.
    A chosen campaign decides the kind; with none chosen, the kind's campaigns are counted together."""
    from paralax.services import linkedin_analytics

    now = request.app.state.clock.now()
    full, send = analytics.campaigns_by_kind(db)
    if campaign and any(c.id == campaign for c in send):
        kind = "send"
    elif campaign and any(c.id == campaign for c in full):
        kind = "full"
    kinds = {"full": len(full), "send": len(send)}
    if kind == "send":
        chosen = next((c for c in send if c.id == campaign), None)
        if chosen is not None:
            data = linkedin_analytics.view(db, chosen, now, stage=stage)
        else:
            data = linkedin_analytics.view_all(db, send, now, stage=stage)
        data.update(kind="send", kinds=kinds, campaigns=send, campaign=chosen, tz="Asia/Dubai")
        return render(request, db, "analytics.html", data)
    tz = request.app.state.settings.default_timezone
    data = analytics.page(db, now, campaign_id=campaign or None, tz=tz)
    # the Analyst's per-agent results sit on this page too (owner, 5 Dec 2026: Results folded into Analytics)
    # (with no campaign chosen it shows the latest active full campaign, never a "Sending messages" one)
    pick = campaign or next((c.id for c in full if c.status == "active"), full[0].id if full else None)
    data["results"] = results_page(db, pick, now=now) if pick else None
    data.update(kind="full", kinds=kinds)
    return render(request, db, "analytics.html", data)


@router.get("/analytics/{show}")
async def analytics_list_page(
    show: str,
    request: Request,
    campaign: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    """The list behind a headline tile: companies discovered, people reached out to, meetings booked."""
    data = analytics.drilldown(db, show, campaign or None)
    if data is None:
        raise HTTPException(status_code=404, detail="No such list.")
    return render(request, db, "analytics_list.html", data)


@router.get("/costs")
async def costs_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    settings = request.app.state.settings
    data = costs.page(db, request.app.state.clock.now(), tz=settings.default_timezone)
    data["workflow_budgets"] = list(
        db.scalars(select(WorkflowBudget).order_by(WorkflowBudget.scope).limit(100))
    )
    data["uncertain_calls"] = list(
        db.scalars(
            select(BudgetReservation)
            .where(BudgetReservation.status.in_(["in_flight", "needs_reconciliation"]))
            .order_by(BudgetReservation.created_at.desc())
            .limit(30)
        )
    )
    return render(request, db, "costs.html", data)


@router.get("/outreach")
async def outreach_page(
    request: Request,
    campaign: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    tz = request.app.state.settings.default_timezone
    data = outreach_plan.page(db, campaign_id=campaign or None, now=request.app.state.clock.now(), tz=tz)
    return render(request, db, "outreach.html", {**data, "gate_text": gate_reason_text})


@router.post("/outreach/today-sectors")
async def outreach_today_sectors(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Today's sectors: a view and focus only (nothing in drafting or sending reads it)."""
    form = await request.form()
    sectors = [str(x) for x in form.getlist("sector")]
    tz = request.app.state.settings.default_timezone
    chosen = outreach_plan.set_today_sectors(
        db, sectors, user_id=user.id, clock=request.app.state.clock, tz=tz
    )
    db.commit()
    flash(
        request,
        f"Today's sectors: {', '.join(chosen)}." if chosen else "No sectors picked for today.",
        "info",
    )
    return redirect(outreach_plan.back_link(db, str(form.get("campaign") or "")))
