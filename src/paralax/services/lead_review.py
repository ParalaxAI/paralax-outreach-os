"""Read-only, evidence-first view of people worth reviewing before outreach."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import (
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    DecisionLog,
    Finding,
    Lead,
    Message,
    MessageClaim,
    Person,
)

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


def _drafts(session: Session, lead_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """The latest outbound messages per lead, with what the Copywriter recorded about how it wrote each one:
    the angle, why it is (not) personal, the hook, the rules it applied, every claim and its finding,
    the send-gate result and the agent's own reasoning. Read-only: nothing here can send anything."""
    if not lead_ids:
        return {}
    msgs = list(
        session.scalars(
            select(Message)
            .where(Message.lead_id.in_(lead_ids), Message.direction == "out")
            .order_by(Message.created_at.desc())
        )
    )
    per_lead: dict[str, list[Message]] = {}
    for m in msgs:
        if len(per_lead.setdefault(m.lead_id, [])) < 2:
            per_lead[m.lead_id].append(m)
    chosen = [m for ms in per_lead.values() for m in ms]
    claims = list(
        session.scalars(select(MessageClaim).where(MessageClaim.message_id.in_([m.id for m in chosen])))
    )
    fids = {c.finding_id for c in claims if c.finding_id}
    found = {f.id: f for f in session.scalars(select(Finding).where(Finding.id.in_(fids)))} if fids else {}
    decisions: dict[str, DecisionLog] = {}
    for d in session.scalars(
        select(DecisionLog)
        .where(DecisionLog.agent == "copywriter", DecisionLog.lead_id.in_(lead_ids))
        .order_by(DecisionLog.created_at.desc())
    ):
        decisions.setdefault(d.lead_id or "", d)
    out: dict[str, list[dict[str, Any]]] = {}
    for lead_id, ms in per_lead.items():
        for m in ms:
            meta = (m.gate_results or {}).get("copywriter") or {}
            blocks = [
                str(b.get("reason") if isinstance(b, dict) else b)
                for b in (m.gate_results or {}).get("blocks") or []
            ]
            their = [c for c in claims if c.message_id == m.id]
            out.setdefault(lead_id, []).append(
                {
                    "message": m,
                    "meta": meta,
                    "personalisation": meta.get("personalisation") or {},
                    "rules": [str(r) for r in meta.get("rule_ids") or []],
                    "blocks": blocks,
                    "claims": [
                        {
                            "text": c.claim_text,
                            "about": c.about,
                            "finding": found.get(c.finding_id) if c.finding_id else None,
                        }
                        for c in their
                    ],
                    "reasoning": decisions.get(lead_id),
                }
            )
    return out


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
        finding.id: finding for finding in session.scalars(select(Finding).where(Finding.id.in_(finding_ids)))
    }

    drafts = _drafts(session, [lead.id for lead, *_ in rows])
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
                "talking_points": [
                    h for h in (card.get("talking_points") or card.get("hooks") or []) if isinstance(h, dict)
                ][:4],
                "drafts": drafts.get(lead.id, []),
                "profile_url": profile_url,
                "linkedin_verification": contact.verification if contact else "not found",
            }
        )
    return items
