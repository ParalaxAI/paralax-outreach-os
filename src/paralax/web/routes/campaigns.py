from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.market_mapper.brief_validation import ALLOWED_CHANNELS, ALLOWED_LANGUAGES
from paralax.db.models import Approval, Brief, Campaign, User
from paralax.services.campaign_options import DEFAULT_OPTIONS, LABELS, campaign_options, set_options
from paralax.services.campaigns import create_campaign, latest_brief, submit_brief
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render

router = APIRouter()

TIMEZONES = ("Asia/Dubai", "Asia/Riyadh", "Asia/Qatar", "Asia/Kuwait", "Asia/Bahrain", "Asia/Muscat", "UTC")


@router.get("/campaigns")
async def list_campaigns(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    campaigns = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    return render(request, db, "campaigns.html", {"campaigns": campaigns, "timezones": TIMEZONES})


@router.post("/campaigns")
async def new_campaign(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    form = await request.form()
    countries = [c for c in str(form.get("target_countries", "AE")).replace(";", ",").split(",") if c.strip()]
    tz = str(form.get("timezone", "Asia/Dubai"))
    if tz not in TIMEZONES:
        tz = "Asia/Dubai"
    try:
        campaign = create_campaign(
            db,
            name=str(form.get("name", "")),
            timezone=tz,
            target_countries=countries or ["AE"],
            owner_user_id=user.id,
            clock=request.app.state.clock,
        )
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect("/campaigns")
    db.commit()
    flash(request, f"Campaign '{campaign.name}' created. Now fill in the Direction Brief.", "info")
    return redirect(f"/campaigns/{campaign.id}")


def _get_campaign(db: Session, campaign_id: str) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return campaign


@router.get("/campaigns/{campaign_id}")
async def campaign_detail(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    campaign = _get_campaign(db, campaign_id)
    brief = latest_brief(db, campaign.id)
    briefs = db.scalars(
        select(Brief).where(Brief.campaign_id == campaign.id).order_by(Brief.version.desc())
    ).all()
    pending = None
    if brief is not None:
        pending = db.scalars(
            select(Approval).where(
                Approval.subject_type == "brief",
                Approval.subject_id == brief.id,
                Approval.status == "pending",
            )
        ).first()
    approved_brief = db.get(Brief, campaign.approved_brief_id) if campaign.approved_brief_id else None
    raw = (brief.validation or {}).get("raw", {}) if brief else {}
    return render(
        request,
        db,
        "campaign_detail.html",
        {
            "campaign": campaign,
            "brief": brief,
            "briefs": briefs,
            "pending": pending,
            "approved_brief": approved_brief,
            "raw": raw,
            "channels_all": ALLOWED_CHANNELS,
            "languages_all": ALLOWED_LANGUAGES,
            "options": campaign_options(campaign),
            "option_labels": LABELS,
        },
    )


@router.post("/campaigns/{campaign_id}/options")
async def campaign_options_update(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Owner switches for accepted risks. Admin only; every change is an event."""
    campaign = _get_campaign(db, campaign_id)
    form = await request.form()
    changes = {key: form.get(key) == "on" for key in DEFAULT_OPTIONS}
    set_options(db, campaign, changes, user_id=user.id, clock=request.app.state.clock)
    db.commit()
    flash(request, "Campaign switches saved.", "info")
    return redirect(f"/campaigns/{campaign.id}")


@router.post("/campaigns/{campaign_id}/brief")
async def campaign_brief(
    campaign_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    campaign = _get_campaign(db, campaign_id)
    form = await request.form()

    def field(name: str) -> str:
        return str(form.get(name, "")).strip()

    try:
        brief = submit_brief(
            db,
            campaign,
            direction=field("direction"),
            offer=field("offer"),
            offer_price_hint=field("offer_price_hint"),
            sender_name=field("sender_name"),
            sender_company=field("sender_company") or "Paralax",
            sender_signature=str(form.get("sender_signature", "")).strip(),
            geography=field("geography"),
            goal_number=field("goal_number"),
            goal_metric=field("goal_metric"),
            goal_date=field("goal_date"),
            limits={
                "budget": field("budget"),
                "channels_allowed": [str(c) for c in form.getlist("channels")],
                "languages": [str(x) for x in form.getlist("languages")],
                "do_not_target": str(form.get("do_not_target", "")),
            },
            user_id=user.id,
            clock=request.app.state.clock,
        )
    except ValueError as exc:
        db.rollback()
        flash(request, str(exc), "error")
        return redirect(f"/campaigns/{campaign.id}")
    db.commit()
    if brief.validation.get("ok"):
        flash(request, f"Brief v{brief.version} accepted by Agent 1 and sent for approval.", "info")
    else:
        flash(request, f"Brief v{brief.version} was sent back. See the reasons below.", "error")
    return redirect(f"/campaigns/{campaign.id}")
