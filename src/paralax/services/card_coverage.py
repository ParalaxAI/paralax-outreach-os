"""Read-only: how many named people have a card with usable hooks, and why the others do not.

The SOP target is two usable hooks for 70% of wave-1 people (PP-021). Nothing summarised that for a campaign:
the Copywriter simply wrote a generic line when a card was thin. This counts, per named person on an approved
company, the hooks on the card (0, 1, 2 or more, and whether any is about the person, PP-022) and, for the
others, the reason: the talking-points search found nothing dated, the card was escalated, or there is no
card yet. It changes nothing."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import CampaignCompany, Company, Event, Lead, Person

MIN_HOOKS = 2
TARGET_SHARE = 0.70


def _why_none(session: Session, person: Person) -> str:
    card = dict(person.card or {})
    if not card.get("card_version") and not card.get("hooks"):
        note = session.scalars(
            select(Event)
            .where(Event.type == "talking_points.none_found", Event.entity_id == person.id)
            .order_by(Event.occurred_at.desc())
        ).first()
        if note is not None:
            return str((note.payload or {}).get("summary") or "no dated point was found")
        return "no card has been built yet"
    if card.get("decision") == "escalate":
        return f"held for a person: {str(card.get('escalate_reason') or 'needs review').replace('_', ' ')}"
    note = session.scalars(
        select(Event)
        .where(Event.type == "talking_points.none_found", Event.entity_id == person.id)
        .order_by(Event.occurred_at.desc())
    ).first()
    if note is not None:
        return str((note.payload or {}).get("summary") or "no dated point was found")
    return "the sources held no dated point about this person"


def card_coverage(session: Session, campaign_id: str, *, wave: int = 1) -> dict[str, Any]:
    ccs = list(
        session.scalars(
            select(CampaignCompany).where(
                CampaignCompany.campaign_id == campaign_id,
                CampaignCompany.in_approved_target_list.is_(True),
            )
        )
    )
    names = {
        c.id: c.name
        for c in session.scalars(select(Company).where(Company.id.in_([cc.company_id for cc in ccs])))
    }
    buckets = {"two_or_more": 0, "one": 0, "none": 0}
    with_person_hook = 0
    reasons: dict[str, int] = {}
    people: list[dict[str, Any]] = []
    for cc in ccs:
        rows = session.execute(
            select(Lead, Person)
            .join(Person, Person.id == Lead.person_id)
            .where(Lead.campaign_company_id == cc.id, Lead.wave == wave, Person.is_company_contact.is_(False))
        ).all()
        for _lead, person in rows:
            if person.erased_at is not None:
                continue
            hooks = [h for h in (person.card or {}).get("hooks") or [] if isinstance(h, dict)]
            n = len(hooks)
            key = "two_or_more" if n >= MIN_HOOKS else "one" if n == 1 else "none"
            buckets[key] += 1
            about_person = any(h.get("level") == "person" for h in hooks)
            with_person_hook += bool(about_person)
            why = "" if n >= MIN_HOOKS else _why_none(session, person)
            if why:
                reasons[why] = reasons.get(why, 0) + 1
            people.append(
                {
                    "company": names.get(cc.company_id, cc.company_id),
                    "person": person.full_name,
                    "hooks": n,
                    "about_the_person": about_person,
                    "why_short": why,
                }
            )
    total = sum(buckets.values())
    share = round(buckets["two_or_more"] / total, 3) if total else None
    return {
        "wave": wave,
        "named_people": total,
        "hooks": buckets,
        "with_a_hook_about_the_person": with_person_hook,
        "share_with_two_or_more": share,
        "target_share": TARGET_SHARE,
        "meets_target": bool(total) and share is not None and share >= TARGET_SHARE,
        "reasons": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
        "people": people,
    }
