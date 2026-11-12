"""Workflow (how Paralax works), Analytics (leads discovered to conversion), Costs (spend per agent) and the
Outreach plan (per campaign: companies, people, channels and drafted first messages)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from paralax.db.models import User
from paralax.services import analytics, costs, outreach_plan, workflow
from paralax.web.approval_views import gate_reason_text
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import render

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
    return render(request, db, "analytics.html", data)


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
    data = outreach_plan.page(db, campaign_id=campaign or None)
    return render(request, db, "outreach.html", {**data, "gate_text": gate_reason_text})
