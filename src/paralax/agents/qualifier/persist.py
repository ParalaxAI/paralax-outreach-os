"""Write the Qualifier's result onto ``campaign_companies``, idempotently. Adds and flushes; the caller
commits.

``campaign_company.scores`` =
``{size|hard_intent|soft_intent: {value, evidence: [evidence ids], finding_ids: [...],
how_judged}, derived, flags, buying_unit, rank, version, evidence_not_counted, evidence_merged,
newest_hard_evidence_date, fit}``; ``priority`` = 1..3; ``status`` = ``qualified`` (or ``excluded``).

``fit`` (QL-039) = ``{criteria: [{text, kind, verdict, evidence_ids, finding_ids, why}], must_fail, must_met,
must_unknown, must_total, preferences_met, preferences_total, still_trading: {verdict, evidence_ids,
finding_ids, why}}``, re-keyed onto the campaign's stored ranking criteria. The first run of a campaign stores
its drafted criteria (first writer wins), and every run explains itself in the Qualifier's chat: the criteria
once, then one plain line per company scored or dropped.

The evidence findings are written by ``apply_result`` (live jobs). They are matched back by
``finding.extra.evidence_id`` + ``campaign_company_id`` (the newest wins), or taken from ``finding_ids`` (the
``apply_result`` output, aligned with ``result.findings``) when given. Ranks (QL-024, QL-025) are recomputed
for
every qualified company of the campaign, so they stay consistent as companies are scored one by one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import AgentResult
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.qualifier import fit as fit_mod
from paralax.agents.qualifier.scoring import ScoringConfig, sort_key
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Campaign, CampaignCompany, Company, Finding

AGENT = "qualifier"
SCORE_KEYS = ("size", "hard_intent", "soft_intent")
NEXT_BY_PRIORITY = {1: "buyer_mapper", 2: "buyer_mapper", 3: "hold"}


def _cfg(defaults: EffectiveDefaults | None) -> ScoringConfig:
    if defaults is None:
        kb = KnowledgeBase.load(AGENT)
        defaults = EffectiveDefaults(agent=AGENT, base=dict(kb.defaults))
    return ScoringConfig.from_defaults(defaults)


def _finding_map(
    session: Session,
    result: AgentResult | Mapping[str, Any],
    cc: CampaignCompany,
    finding_ids: Sequence[str] | None,
) -> dict[str, str]:
    if finding_ids is not None and isinstance(result, AgentResult):
        out = {}
        for f, fid in zip(result.findings, finding_ids, strict=False):
            eid = ((f.get("extra") if isinstance(f, Mapping) else getattr(f, "extra", {})) or {}).get(
                "evidence_id"
            )
            if eid:
                out[str(eid)] = str(fid)
        return out
    rows = session.scalars(
        select(Finding)
        .where(Finding.company_id == cc.company_id, Finding.captured_by == AGENT)
        .order_by(Finding.created_at, Finding.id)
    ).all()
    out = {}
    for f in rows:
        extra = f.extra or {}
        if extra.get("campaign_company_id") == cc.id and extra.get("evidence_id"):
            out[str(extra["evidence_id"])] = f.id  # later rows win
    return out


def _say(session: Session, campaign_id: str, body: str, clock: Clock) -> None:
    """Hana explains herself in her chat (once per distinct text: retries and re-runs stay quiet)."""
    from paralax.services.agent_chat import post_update

    post_update(session, agent=AGENT, campaign_id=campaign_id, body=body, clock=clock)


def _criteria(
    session: Session, campaign: Campaign | None, out: Mapping[str, Any], clock: Clock
) -> dict[str, Any] | None:
    """Store a fresh draft if the campaign has no criteria yet (first writer wins), then explain the criteria
    in force once in the chat. Returns the campaign's stored criteria (or what this run used)."""
    from paralax.services import ranking_criteria as rc

    if campaign is None:
        return out.get("ranking_criteria_used")
    draft = out.get("ranking_criteria_draft")
    if isinstance(draft, Mapping) and rc.current(campaign) is None:
        rc.store_drafted(session, campaign, draft, clock=clock)
    criteria = rc.current(campaign) or out.get("ranking_criteria_used")
    if "fit" in out or criteria is not None:
        _say(session, campaign.id, fit_mod.criteria_summary(criteria), clock)
    return criteria


def _fit(
    out: Mapping[str, Any], criteria: Mapping[str, Any] | None, fmap: Mapping[str, str]
) -> dict[str, Any] | None:
    """The company's fit on the campaign's criteria, with every cited evidence id resolved to its finding."""
    raw = out.get("fit")
    if not isinstance(raw, Mapping):
        return None
    fit = fit_mod.align(raw, criteria) or {}
    fit.pop("evidence", None)  # the cited items live in findings; only their ids are kept
    entries = []
    for e in fit.get("criteria") or []:
        ids = [str(x) for x in e.get("evidence_ids") or []]
        fids = [*(e.get("finding_ids") or []), *(fmap[i] for i in ids if i in fmap)]
        entries.append({**e, "finding_ids": list(dict.fromkeys(fids))})
    fit["criteria"] = entries
    st = dict(fit.get("still_trading") or {})
    if st:
        st["finding_ids"] = [fmap[i] for i in st.get("evidence_ids") or [] if i in fmap]
        fit["still_trading"] = st
    return fit


def rerank(
    session: Session, campaign_id: str, *, defaults: EffectiveDefaults | None = None
) -> dict[str, int]:
    cfg = _cfg(defaults)
    rows = session.scalars(
        select(CampaignCompany).where(
            CampaignCompany.campaign_id == campaign_id, CampaignCompany.status == "qualified"
        )
    ).all()
    view = []
    for cc in rows:
        sc = dict(cc.scores or {})
        view.append(
            (
                sort_key(
                    {
                        "priority": cc.priority,
                        "scores": sc,
                        "derived": sc.get("derived") or {},
                        "newest_hard_evidence_date": sc.get("newest_hard_evidence_date"),
                        "company_id": cc.company_id,
                    },
                    cfg,
                ),
                cc,
            )
        )
    view.sort(key=lambda x: x[0])
    ranks: dict[str, int] = {}
    counters: dict[int, int] = {}
    for _, cc in view:
        p = int(cc.priority or 0)
        counters[p] = counters.get(p, 0) + 1
        if (cc.scores or {}).get("rank") != counters[p]:
            cc.scores = {**(cc.scores or {}), "rank": counters[p]}
        ranks[cc.id] = counters[p]
    session.flush()
    return ranks


def persist(
    session: Session,
    result: AgentResult | Mapping[str, Any],
    *,
    campaign_id: str,
    clock: Clock,
    finding_ids: Sequence[str] | None = None,
    defaults: EffectiveDefaults | None = None,
) -> dict[str, Any]:
    """Returns
    ``{"campaign_company_id", "company_id", "status", "priority", "rank", "finding_ids": {evidence id:
    finding id}, "missing_findings": [evidence ids], "next": "buyer_mapper" | "hold" | "none"}``."""
    out = result.output if isinstance(result, AgentResult) else result
    cc_id = out.get("campaign_company_id")
    if not cc_id:
        raise ValueError("qualifier.persist needs a campaign-company result (input campaign_company_id)")
    cc = session.get_one(CampaignCompany, str(cc_id))
    if cc.campaign_id != campaign_id:
        raise ValueError("the campaign company belongs to another campaign")
    ret: dict[str, Any] = {
        "campaign_company_id": cc.id,
        "company_id": cc.company_id,
        "status": cc.status,
        "priority": cc.priority,
        "rank": (cc.scores or {}).get("rank"),
        "finding_ids": {},
        "missing_findings": [],
        "next": "none",
    }
    decision = out.get("decision")
    if decision not in ("scored", "excluded"):
        return ret  # waiting for a signal-map approval: nothing to write

    fmap = _finding_map(session, result, cc, finding_ids)
    campaign = session.get(Campaign, campaign_id)
    company = session.get(Company, cc.company_id)
    name = (company.name if company is not None else "") or "This company"
    criteria = _criteria(session, campaign, out, clock)
    fit = _fit(out, criteria, fmap)
    excluded = out.get("excluded")
    if isinstance(excluded, Mapping) and excluded.get("reason") == "not_a_fit" and fit is not None:
        failed = [
            {"text": e["text"], "why": e["why"]}
            for e in fit["criteria"]
            if e["kind"] == fit_mod.MUST and e["verdict"] == "fails"
        ]
        # judged against a draft that lost the race to the stored criteria: the stored ones decide
        excluded = {**excluded, "failed": failed} if failed or not out.get("scores") else None

    if excluded:
        cc.status = "excluded"
        cc.priority = None
        cc.scores = {"excluded": dict(excluded), "version": out.get("version")} | (
            {"fit": fit} if fit is not None else {}
        )
        session.flush()
        ret.update({"status": "excluded", "priority": None, "rank": None})
        record_event(
            session,
            entity_type="campaign_company",
            entity_id=cc.id,
            type="qualifier.excluded",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload=dict(excluded),
            clock=clock,
        )
        _say(session, campaign_id, fit_mod.dropped_line(name, excluded), clock)
        return ret

    scores: dict[str, Any] = {}
    missing: list[str] = []
    for k in SCORE_KEYS:
        s = dict((out.get("scores") or {}).get(k) or {})
        ev = [str(x) for x in s.get("evidence") or []]
        fids = [fmap[e] for e in ev if e in fmap]
        missing += [e for e in ev if e not in fmap]
        scores[k] = {
            "value": int(s.get("value") or 0),
            "evidence": ev,
            "finding_ids": fids,
            "how_judged": s.get("how_judged") or "",
        }
    scores.update(
        {
            "derived": out.get("derived") or {},
            "flags": list(out.get("flags") or []),
            "buying_unit": out.get("buying_unit"),
            "version": out.get("version"),
            "evidence_not_counted": list(out.get("evidence_not_counted") or []),
            "evidence_merged": list(out.get("evidence_merged") or []),
            "newest_hard_evidence_date": out.get("newest_hard_evidence_date"),
            "rank": (cc.scores or {}).get("rank"),
        }
    )
    if fit is not None:
        scores["fit"] = fit
    changed = cc.scores != scores or cc.priority != out.get("priority") or cc.status != "qualified"
    cc.scores = scores
    cc.priority = int(out["priority"])
    cc.status = "qualified"
    session.flush()
    ranks = rerank(session, campaign_id, defaults=defaults)
    if changed:
        record_event(
            session,
            entity_type="campaign_company",
            entity_id=cc.id,
            type="qualifier.scored",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={"priority": cc.priority, **{k: scores[k]["value"] for k in SCORE_KEYS}},
            clock=clock,
        )
    _say(
        session,
        campaign_id,
        fit_mod.company_line(name, {**out, "fit": fit}, priority=cc.priority, rank=ranks.get(cc.id)),
        clock,
    )
    ret.update(
        {
            "status": "qualified",
            "priority": cc.priority,
            "rank": ranks.get(cc.id),
            "finding_ids": fmap,
            "missing_findings": sorted(set(missing)),
            "next": NEXT_BY_PRIORITY.get(cc.priority, "none"),
        }
    )
    return ret
