"""SOP acceptance rules around the Market Mapper.

- ``check_mapper_handover``: what Agent 2 (Qualifier) checks before using Agent 1's list. "No duplicates,
every
  row has a website or a phone, and every company sits under one industry" (PLAYBOOK acceptance rule; MM-028,
  MM-031). Recorded as a ``HandoverCheck`` (market_mapper -> qualifier) through ``agents.handover``.
- ``check_brief_handover``: what Agent 1 checks before mapping: the approved brief passes ``validate_brief``
  (MM-001 to MM-004). Recorded as founder -> market_mapper.

``*_failures`` return the reasons without writing anything (an empty list = accepted).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.handover import check_handover
from paralax.agents.market_mapper.brief_validation import validate_brief
from paralax.agents.market_mapper.names import basic
from paralax.core.clock import Clock
from paralax.db.models import Brief, Campaign, CampaignCompany, Company

FROM_AGENT = "market_mapper"
TO_AGENT = "qualifier"


def mapper_handover_failures(session: Session, campaign_id: str) -> list[str]:
    """Agent 2's acceptance rule over the campaign's mapped companies (status ``mapped``)."""
    rows = session.execute(
        select(CampaignCompany, Company)
        .join(Company, Company.id == CampaignCompany.company_id)
        .where(CampaignCompany.campaign_id == campaign_id)
    ).all()
    fails: list[str] = []
    if not rows:
        return ["no companies were handed over"]
    seen_domain: dict[str, str] = {}
    seen_place: dict[str, str] = {}
    seen_name_city: dict[tuple[str, str], str] = {}
    for cc, c in rows:
        label = f"{c.name} ({c.id[:8]})"
        if not (c.website or "").strip() and not list(c.phones or []):
            fails.append(f"{label}: no website and no phone")
        if not cc.industry_id:
            fails.append(f"{label}: no industry")
        if c.normalized_domain:
            if c.normalized_domain in seen_domain:
                fails.append(
                    f"duplicate: {label} and {seen_domain[c.normalized_domain]} share {c.normalized_domain}"
                )
            seen_domain.setdefault(c.normalized_domain, label)
        for pid in (c.external_ids or {}).get("google_place_ids") or []:
            if pid in seen_place and seen_place[pid] != label:
                fails.append(f"duplicate: {label} and {seen_place[pid]} share place {pid}")
            seen_place.setdefault(pid, label)
        key = (basic(c.name), basic(c.city))
        if key[0] and key in seen_name_city:
            fails.append(f"duplicate: {label} and {seen_name_city[key]} have the same name in {c.city}")
        seen_name_city.setdefault(key, label)
    return fails


def output_handover_failures(output: Mapping[str, Any]) -> list[str]:
    """The same rule applied to an agent output before it is persisted (e.g. after a dry run)."""
    fails: list[str] = []
    rows = [r for r in output.get("companies") or [] if isinstance(r, Mapping)]
    doms: dict[str, str] = {}
    places: dict[str, str] = {}
    owner: dict[str, str] = {}
    for r in rows:
        label = str(r.get("ref") or r.get("name"))
        if not r.get("website") and not r.get("phones"):
            fails.append(f"{label}: no website and no phone")
        if not r.get("industry_id"):
            fails.append(f"{label}: no industry")
        d = r.get("website_domain")
        if d:
            if d in doms:
                fails.append(f"duplicate: {label} and {doms[d]} share {d}")
            doms.setdefault(d, label)
        for pid in (r.get("external_ids") or {}).get("google_place_ids") or []:
            if pid in places:
                fails.append(f"duplicate: {label} and {places[pid]} share place {pid}")
            places.setdefault(pid, label)
    for ind, refs in (output.get("segments") or {}).items():
        for ref in refs:
            if ref in owner and owner[ref] != ind:
                fails.append(f"{ref} sits under {owner[ref]} and {ind}")
            owner.setdefault(ref, ind)
    return fails


def check_mapper_handover(session: Session, campaign_id: str, *, clock: Clock) -> bool:
    return check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent=TO_AGENT,
        subject_type="campaign",
        subject_id=campaign_id,
        check_fn=lambda: mapper_handover_failures(session, campaign_id),
        clock=clock,
    )


def brief_failures(session: Session, campaign_id: str, *, clock: Clock) -> list[str]:
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        return ["unknown campaign"]
    if not campaign.approved_brief_id:
        return ["the campaign has no approved brief"]
    b = session.get(Brief, campaign.approved_brief_id)
    if b is None:
        return ["the approved brief is missing"]
    v = validate_brief(
        b.direction,
        b.offer,
        b.geography,
        b.goal_number,
        b.goal_metric,
        b.goal_date,
        dict(b.limits or {}),
        today=clock.now().date(),
    )
    return list(v.reasons)


def check_brief_handover(session: Session, campaign_id: str, *, clock: Clock) -> bool:
    return check_handover(
        session,
        from_agent="founder",
        to_agent=FROM_AGENT,
        subject_type="campaign",
        subject_id=campaign_id,
        check_fn=lambda: brief_failures(session, campaign_id, clock=clock),
        clock=clock,
    )
