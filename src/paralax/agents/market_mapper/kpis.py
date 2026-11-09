"""Market Mapper KPIs over the database (SOP: companies listed per direction, and coverage; target 90%).

- ``companies_listed``: companies per industry for a campaign.
- ``coverage``: the share of an independent second-source sample already in the campaign's list, with a Wilson
  interval (MM-033). Matching uses the dedupe keys: own domain, E.164 phone, or a near-identical core name
  in the same emirate. Unmatched items come back with status ``needs_review`` (MM-036).
- ``handover_quality``: 1 - the share of the mapper's handovers the Qualifier rejected.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.handover import quality_score, rejection_rate
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.market_mapper.dedupe import DedupeConfig
from paralax.agents.market_mapper.names import basic, core_tokens, name_tokens, similarity
from paralax.agents.market_mapper.stats import coverage_from_counts
from paralax.db.models import CampaignCompany, Company, Industry
from paralax.domain.normalize import normalize_domain, normalize_phone

AGENT = "market_mapper"


def _defaults(defaults: EffectiveDefaults | None) -> EffectiveDefaults:
    if defaults is not None:
        return defaults
    kb = KnowledgeBase.load(AGENT)
    return EffectiveDefaults(agent=AGENT, base=dict(kb.defaults))


def companies_listed(session: Session, campaign_id: str) -> dict[str, Any]:
    rows = session.execute(
        select(Industry.name, func.count(CampaignCompany.id))
        .select_from(CampaignCompany)
        .join(Industry, Industry.id == CampaignCompany.industry_id, isouter=True)
        .where(CampaignCompany.campaign_id == campaign_id)
        .group_by(Industry.name)
    ).all()
    by = {str(name or "unassigned"): int(n) for name, n in rows}
    return {"total": sum(by.values()), "by_industry": by}


def coverage(
    session: Session,
    campaign_id: str,
    sample: Iterable[Mapping[str, Any]],
    *,
    source: Mapping[str, Any] | None = None,
    defaults: EffectiveDefaults | None = None,
) -> dict[str, Any]:
    d = _defaults(defaults)
    cfg = DedupeConfig.from_defaults(d)
    src = dict(source or {})
    items = [dict(x) for x in sample]
    base = {"kpi": "coverage", "sample_source": src.get("name"), "sample": len(items)}
    if not items:
        return {**base, "status": "not_measured", "reason": "empty sample"}
    if src.get("derived_from_google"):
        return {**base, "status": "not_measured", "reason": "second source derived from Google (MM-034)"}
    companies = session.scalars(
        select(Company)
        .join(CampaignCompany, CampaignCompany.company_id == Company.id)
        .where(CampaignCompany.campaign_id == campaign_id)
    ).all()
    doms = {c.normalized_domain for c in companies if c.normalized_domain}
    phones = {str(p) for c in companies for p in c.phones or []}
    cores = [
        (
            core_tokens(name_tokens(c.name, cfg.rules), ()),
            basic((c.size_signals or {}).get("emirate") or c.city),
        )
        for c in companies
    ]
    matched, unmatched = 0, []
    for it in items:
        dom = normalize_domain(it.get("website")) if it.get("website") else ""
        ph = normalize_phone(it.get("phone"), cfg.default_region) if it.get("phone") else None
        hit = (dom and dom in doms) or (ph and ph in phones)
        if not hit:
            core = core_tokens(name_tokens(it.get("name"), cfg.rules), ())
            em = basic(it.get("emirate") or "")
            hit = any(
                similarity(core, c) >= cfg.auto_merge_threshold and (not em or not e or em == e)
                for c, e in cores
            )
        if hit:
            matched += 1
        else:
            unmatched.append({"name": it.get("name"), "status": "needs_review"})
    cov = coverage_from_counts(
        matched,
        len(items),
        level=float(d.get("coverage.ci_level")),
        target=float(d.get("coverage.target")),
        min_sample=int(d.get("coverage.min_sample")),
    )
    return {**base, **cov, "status": "measured", "list_size": len(companies), "unmatched": unmatched}


def handover_quality(session: Session) -> dict[str, Any]:
    return {
        "kpi": "handover_quality",
        "quality": quality_score(session, AGENT),
        "rejection_rate": rejection_rate(session, AGENT),
    }
