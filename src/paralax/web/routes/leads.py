from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Lead, Message, Person, User
from paralax.db.models.campaigns import listed_campaigns
from paralax.domain.lead_states import LeadState
from paralax.services.campaigns import lead_timeline
from paralax.services.lead_review import potential_leads
from paralax.web.auth import require_admin, require_user
from paralax.web.deps import get_db
from paralax.web.render import flash, redirect, render
from paralax.web.timeline import humanize_timeline

router = APIRouter()


@router.get("/lead-review")
async def lead_review_page(
    request: Request,
    campaign_id: str = "",
    priority: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    selected_priority = int(priority) if priority in {"1", "2", "3"} else (0 if priority == "all" else None)
    return render(
        request,
        db,
        "lead_review.html",
        {
            "items": potential_leads(
                db, campaign_id=campaign_id, priority=selected_priority
            ),
            "campaigns": db.scalars(listed_campaigns().order_by(Campaign.name)).all(),
            "campaign_id": campaign_id,
            "priority": selected_priority,
        },
    )


@router.get("/leads")
async def leads_page(
    request: Request,
    campaign_id: str = "",
    state: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    stmt = (
        select(Lead, Person, Company, Campaign)
        .join(Person, Person.id == Lead.person_id)
        .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
        .join(Company, Company.id == CampaignCompany.company_id)
        .join(Campaign, Campaign.id == Lead.campaign_id)
    )
    if campaign_id:
        stmt = stmt.where(Lead.campaign_id == campaign_id)
    states = [s.value for s in LeadState]
    if state in states:
        stmt = stmt.where(Lead.state == state)
    rows = db.execute(stmt.order_by(Lead.updated_at.desc()).limit(500)).all()
    campaigns = db.scalars(listed_campaigns().order_by(Campaign.name)).all()
    return render(
        request,
        db,
        "leads.html",
        {
            "rows": rows,
            "campaigns": campaigns,
            "states": states,
            "campaign_id": campaign_id,
            "state": state if state in states else "",
        },
    )


@router.get("/leads/{lead_id}")
async def lead_detail(
    lead_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    from paralax.compliance.lawful_basis import get_record as get_lawful_basis
    from paralax.services.lead_outcomes import available_outcomes

    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    person = db.get(Person, lead.person_id)
    cc = db.get(CampaignCompany, lead.campaign_company_id)
    company = db.get(Company, cc.company_id) if cc else None
    campaign = db.get(Campaign, lead.campaign_id)
    contacts = db.scalars(select(ContactPoint).where(ContactPoint.person_id == lead.person_id)).all()
    messages = db.scalars(
        select(Message).where(Message.lead_id == lead.id).order_by(Message.created_at)
    ).all()
    return render(
        request,
        db,
        "lead_detail.html",
        {
            "lead": lead,
            "person": person,
            "cc": cc,
            "company": company,
            "campaign": campaign,
            "tz": campaign.timezone if campaign else None,
            "contacts": contacts,
            "messages": messages,
            "timeline": humanize_timeline(db, lead_timeline(db, lead.id)),
            "lawful_basis": get_lawful_basis(db, lead.id),
            "outcome_choices": available_outcomes(db, lead),
        },
    )


@router.post("/leads/{lead_id}/outcome")
async def lead_outcome(
    lead_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_admin),  # noqa: B008
):
    """Record an owner-observed meeting or commercial outcome for the Analyst funnel."""
    from paralax.services.lead_outcomes import record_outcome

    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found.")
    form = await request.form()
    try:
        label = record_outcome(
            db,
            lead,
            str(form.get("outcome") or ""),
            user_id=user.id,
            note=str(form.get("note") or ""),
            clock=request.app.state.clock,
        )
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect(f"/leads/{lead.id}")
    db.commit()
    flash(request, f"{label} recorded.", "info")
    return redirect(f"/leads/{lead.id}")
