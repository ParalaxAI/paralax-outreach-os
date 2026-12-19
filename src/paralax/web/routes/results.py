from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from paralax.db.models import User
from paralax.services.results_view import results_page
from paralax.services.workflow_results import campaign_outcomes
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import render

router = APIRouter()


@router.get("/results")
async def results(
    request: Request,
    campaign: str | None = None,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    ctx = results_page(db, campaign, now=request.app.state.clock.now())
    selected = ctx.get("campaign")
    outcomes = campaign_outcomes(db, selected.id, clock=request.app.state.clock) if selected else None
    return render(request, db, "results.html", {**ctx, "results": ctx, "outcomes": outcomes})
