"""Buyer Mapper KPIs (BM-037), reported two ways and never used as a quota:

- ``decision_makers_per_p1``: W1 signers + runs_function per Priority 1 company, averaged (SOP target 3+,
  reported, never padded);
- ``coverage``: the share of P1 companies with >= 1 W1 signer at ``medium`` or ``high``;
- ``confidence_mix``: people by identity level;
- ``no_linkedin_share`` / ``no_named_person_share``.

``kpi_report(outputs)`` works on map outputs (the eval, a dry run); ``campaign_kpis(session, campaign_id)`` on
the rows ``persist.py`` wrote. ``handover_quality`` is the share Agent 7 did not send back.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.handover import quality_score, rejection_rate
from paralax.db.models import CampaignCompany, Lead, Person

AGENT = "buyer_mapper"
DM_ROLES = ("signer", "runs_function")


def kpi_report(
    maps: Iterable[tuple[int | None, Mapping[str, Any]]], *, target: float = 3.0
) -> dict[str, Any]:
    """``maps``: (priority, map output) per company."""
    p1 = dm = covered = 0
    mix = {"high": 0, "medium": 0, "low": 0}
    people = no_li = no_named = companies = 0
    for priority, out in maps:
        companies += 1
        rows = [r for r in out.get("people") or [] if isinstance(r, Mapping)]
        if not rows:
            no_named += 1
        for r in rows:
            people += 1
            lvl = (r.get("identity_confidence") or {}).get("level")
            if lvl in mix:
                mix[lvl] += 1
            no_li += "no_linkedin" in (r.get("flags") or [])
        if priority == 1:
            p1 += 1
            dm += sum(1 for r in rows if r.get("wave") == 1 and r.get("buying_role") in DM_ROLES)
            covered += any(
                r.get("buying_role") == "signer"
                and (r.get("identity_confidence") or {}).get("level") in ("medium", "high")
                for r in rows
            )
    return {
        "decision_makers_per_p1": dm / p1 if p1 else None,
        "decision_makers_target": target,
        "coverage": covered / p1 if p1 else None,
        "confidence_mix": mix,
        "no_linkedin_share": no_li / people if people else None,
        "no_named_person_share": no_named / companies if companies else None,
        "p1_companies": p1,
        "people": people,
    }


def campaign_kpis(session: Session, campaign_id: str) -> dict[str, Any]:
    ccs = list(
        session.scalars(
            select(CampaignCompany).where(
                CampaignCompany.campaign_id == campaign_id, CampaignCompany.in_approved_target_list.is_(True)
            )
        )
    )
    maps = []
    for cc in ccs:
        rows = []
        for lead in session.scalars(select(Lead).where(Lead.campaign_company_id == cc.id)):
            person = session.get(Person, lead.person_id)
            if person is None or person.is_company_contact or person.erased_at is not None:
                continue
            bm = dict((person.card or {}).get("buyer_map") or {})
            rows.append(
                {
                    "buying_role": lead.buying_role,
                    "wave": lead.wave,
                    "identity_confidence": bm.get("identity_confidence") or {},
                    "flags": bm.get("flags") or [],
                }
            )
        maps.append((cc.priority, {"people": rows}))
    return {"kpi": "buyer_mapper", "campaign_id": campaign_id, **kpi_report(maps)}


def handover_quality(session: Session) -> dict[str, Any]:
    return {
        "kpi": "handover_quality",
        "quality": quality_score(session, AGENT),
        "rejection_rate": rejection_rate(session, AGENT),
    }
