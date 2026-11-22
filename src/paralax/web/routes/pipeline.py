"""Campaign pipeline: how many companies, messages and leads reached each step, from the database."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, User
from paralax.db.models.campaigns import listed_campaigns
from paralax.services import research_views as rv
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import render

router = APIRouter()


@router.get("/pipeline")
async def pipeline_all(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    campaigns = db.scalars(listed_campaigns().order_by(Campaign.created_at.desc())).all()
    rows = [(c, rv.pipeline(db, c)) for c in campaigns]
    headers = [s.label for s in rows[0][1]] if rows else []
    return render(request, db, "pipeline_all.html", {"rows": rows, "headers": headers})


@router.get("/campaigns/{campaign_id}/pipeline")
async def pipeline_page(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return render(
        request,
        db,
        "pipeline.html",
        {
            "campaign": campaign,
            "steps": rv.pipeline(db, campaign),
            "approvals": rv.campaign_approvals(db, campaign.id),
        },
    )
