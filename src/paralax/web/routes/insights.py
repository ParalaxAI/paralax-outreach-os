"""Workflow (how Paralax works), Analytics (leads discovered to conversion) and Costs (spend per agent)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from paralax.db.models import User
from paralax.services import analytics, costs, workflow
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
