"""Read-only, evidence-first view of people worth reviewing before outreach."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Finding, Lead, Person

PRIORITY_LABELS = {1: "P1 · highest priority", 2: "P2 · good fit", 3: "P3 · watch list"}
SCORE_LABELS = {
    "size": "Company size fits the brief",
    "hard_intent": "A concrete need was observed",
    "soft_intent": "There are supporting fit signals",
}


def _as_strings(values: Iterable[Any]) -> set[str]:
    return {str(value) for value in values if value}


def _company_reasons(scores: dict[str, Any], findings: dict[str, Finding]) -> list[dict[str, Any]]:
    reasons: list[dict[str, Any]] = []
    for key in ("hard_intent", "size", "soft_intent"):
        score = scores.get(key) or {}
        if not isinstance(score, dict) or not score:
            continue
        evidence = [findings[fid] for fid in _as_strings(score.get("finding_ids") or []) if fid in findings]
        reasons.append(
            {
                "label": SCORE_LABELS[key],
                "detail": str(score.get("how_judged") or "Scored by the qualification agent."),
                "score": str(score.get("value") if score.get("value") is not None else "—"),
                "evidence": evidence,
            }
        )
    flags = [str(flag).replace("_", " ") for flag in scores.get("flags") or []]
    if flags:
        reasons.append({"label": "Review notes", "detail": ", ".join(flags), "score": "", "evidence": []})
    return reasons


def potential_leads(
    session: Session, *, campaign_id: str = "", priority: int | None = None
) -> list[dict[str, Any]]:
    """Return qualified people with the stored evidence that makes them worth a human review."""
    stmt = (
        select(Lead, Person, CampaignCompany, Company, Campaign)
        .join(Person, Person.id == Lead.person_id)
        .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
        .join(Company, Company.id == CampaignCompany.company_id)
        .join(Campaign, Campaign.id == Lead.campaign_id)
        .where(CampaignCompany.status == "qualified", Person.erased_at.is_(None))
    )
    if campaign_id:
        stmt = stmt.where(Lead.campaign_id == campaign_id)
    if priority != 0:
        if priority in PRIORITY_LABELS:
            stmt = stmt.where(CampaignCompany.priority == priority)
        else:
            stmt = stmt.where(CampaignCompany.priority.in_((1, 2)))
    rows = list(
        session.execute(
            stmt.order_by(CampaignCompany.priority, Lead.relevance.desc(), Lead.updated_at.desc()).limit(250)
        )
    )

    person_ids = [person.id for _, person, _, _, _ in rows]
    contacts_by_person: dict[str, ContactPoint] = {}
    if person_ids:
        for contact in session.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id.in_(person_ids), ContactPoint.channel == "linkedin"
            )
        ):
            contacts_by_person.setdefault(contact.person_id or "", contact)

    finding_ids = set()
    for _, _, cc, _, _ in rows:
        for key in SCORE_LABELS:
            finding_ids.update(_as_strings(((cc.scores or {}).get(key) or {}).get("finding_ids") or []))
    findings = {
        finding.id: finding
        for finding in session.scalars(select(Finding).where(Finding.id.in_(finding_ids)))
    }

    items: list[dict[str, Any]] = []
    for lead, person, cc, company, campaign in rows:
        card = person.card or {}
        buyer_map = card.get("buyer_map") or {}
        contact = contacts_by_person.get(person.id)
        profile_url = person.profile_url or (contact.value_normalized if contact else "")
        items.append(
            {
                "lead": lead,
                "person": person,
                "company": company,
                "campaign": campaign,
                "priority": cc.priority,
                "priority_label": PRIORITY_LABELS.get(cc.priority, "Unscored"),
                "company_reasons": _company_reasons(cc.scores or {}, findings),
                "person_reason": str(buyer_map.get("relevance") or ""),
                "their_angle": str(card.get("their_angle") or ""),
                "profile_url": profile_url,
                "linkedin_verification": contact.verification if contact else "not found",
            }
        )
    return items
