"""Workflow (how Paralax works), Analytics (leads discovered to conversion), Costs (spend per agent) and the
Outreach plan (per campaign: companies, people, channels and drafted first messages)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from paralax.db.models import User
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
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    settings = request.app.state.settings
    data = analytics.page(
        db, request.app.state.clock.now(), campaign_id=campaign or None, tz=settings.default_timezone
    )
    # the Analyst's per-agent results sit on this page too (owner, 5 Dec 2026: Results folded into Analytics)
    data["results"] = results_page(db, campaign or None, now=request.app.state.clock.now())
    from paralax.domain.send_only import is_send_only

    chosen = data.get("campaign")
    data["campaign_send_only"] = chosen is not None and is_send_only(chosen)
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
