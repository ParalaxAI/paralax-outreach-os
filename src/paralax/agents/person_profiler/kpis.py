"""Person Profiler KPIs over the database ([S1] §8, defaults ``kpi``).

- ``wave1_usable_hooks_share``: the share of wave-1 people (named, not erased) whose card has at least
  ``kpi.min_usable_hooks`` usable hooks (target 70%), with a Wilson 95% interval (small samples are honest)
  and the share of company-only cards next to it (conflict K4: they count, but are reported).
- ``handover_quality``: 1 - the share of cards the Copywriter rejected.
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.handover import quality_score, rejection_rate
from paralax.agents.person_profiler.rules import dget, kb_defaults
from paralax.db.models import Lead, Person

AGENT = "person_profiler"
Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def wave1_usable_hooks_share(session: Session, campaign_id: str) -> dict[str, Any]:
    d = kb_defaults()
    need = int(dget(d, "kpi.min_usable_hooks") or 2)
    target = float(dget(d, "kpi.target_share") or 0.70)
    leads = session.scalars(select(Lead).where(Lead.campaign_id == campaign_id, Lead.wave == 1)).all()
    total = hit = company_only = no_card = escalated = 0
    for lead in leads:
        person = session.get(Person, lead.person_id)
        if person is None or person.erased_at is not None or person.is_company_contact:
            continue
        card = person.card or {}
        total += 1
        if not card.get("card_version"):
            no_card += 1
            continue
        if card.get("decision") == "escalate":
            escalated += 1
        if int(card.get("usable_hook_count") or 0) >= need:
            hit += 1
            if "company_only_hooks" in (card.get("flags") or []):
                company_only += 1
    share = hit / total if total else None
    ci = wilson(hit, total)
    return {
        "kpi": "share_wave1_with_min_usable_hooks",
        "campaign_id": campaign_id,
        "people": total,
        "with_min_hooks": hit,
        "share": share,
        "wilson_95": list(ci) if ci else None,
        "company_only_share": (company_only / hit) if hit else None,
        "no_card_yet": no_card,
        "escalated": escalated,
        "target": target,
        "met": share is not None and share >= target,
    }


def handover_quality(session: Session) -> dict[str, Any]:
    return {
        "kpi": "handover_quality",
        "quality": quality_score(session, AGENT),
        "rejection_rate": rejection_rate(session, AGENT),
    }
