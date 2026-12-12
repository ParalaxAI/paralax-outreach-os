"""Agent 6: Channel Strategist. Per lead, which channels and in what order (WhatsApp / email / LinkedIn), from
evidence, stored as data (a channel plan per lead).

Inputs:
- live job ``agent.channel_strategist``: ``{"lead_id": ...}`` or ``{"campaign_id": ...}`` (every new wave-1
  lead
  on the approved target list). The output's ``plans`` are written by the after-run hook (``persist.py``).
- the pipeline: ``plan_channels(session, lead, clock=...)`` (below). It returns ``None`` while the agent is
  not qualified (no passing eval of the CURRENT knowledge base for the current model config), so the brief's
  ticked channels stay the fallback (``orchestrator/pipeline.py`` ``FIRST_TOUCH_ORDER``, owner decision G7).
- the test-set shapes (``cases.py``).

Locked, whatever the evidence says: never a channel the brief does not tick (CS-001), owner switches are
inputs (CS-002), only verified contact points become sends (CS-004), a role address is never a named
person's (CS-010), calls only with the full UAE pack (CS-011), suppression / do-not-contact removes every
channel (CS-021), first touches never Saturday/Sunday and on Friday only before 11:30 (owner decision G6,
on top of A2 Mon-Fri 09:00-18:00). The LLM is not needed: every rule here is deterministic; the LLM judge
grades the test set, and the qualification gate still applies.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import AgentContext, AgentResult, LoggedDecision
from paralax.agents.channel_strategist import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.channel_strategist import engine as en
from paralax.agents.channel_strategist.cases import run_case
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.registry import register_after_hook, register_agent
from paralax.core.clock import Clock, SystemClock
from paralax.orchestrator.errors import Permanent

AGENT = "channel_strategist"


# =============================================================================================== the plan


@dataclass
class ChannelPlan:
    """One lead's channel plan. ``first_touch_channel`` is what the pipeline drafts on (None = draft nothing
    for this lead: blocked, nothing verified on a ticked channel, or the brief ticks nothing)."""

    lead_id: str
    person_id: str
    company_id: str | None
    campaign_id: str
    decision: str  # plan | blocked | no_channel
    first_touch: dict[str, Any] | None
    channels: list[str]
    channel_rows: list[dict[str, Any]]
    sequence: list[dict[str, Any]]
    pending: list[dict[str, Any]] = field(default_factory=list)
    excluded: list[dict[str, Any]] = field(default_factory=list)
    single_channel_flag: bool = False
    handoffs: list[dict[str, Any]] = field(default_factory=list)
    reasons: list[dict[str, str]] = field(default_factory=list)
    blocked_reason: str | None = None
    evidence_level: int = 4
    evidence_ids: list[str] = field(default_factory=list)
    brief_channels: list[str] = field(default_factory=list)
    owner_switches_read: dict[str, bool] = field(default_factory=dict)
    owner_user_id: str | None = None
    pause_on_any_reply_at_company: bool = True
    must_not: list[str] = field(default_factory=lambda: list(en.MUST_NOT))
    playbook: str = ""
    defaults_sha256: str = ""
    planned_at: str = ""
    sequence_id: str | None = None

    @property
    def first_touch_channel(self) -> str | None:
        return (self.first_touch or {}).get("channel")

    @property
    def not_before(self) -> datetime | None:
        v = (self.first_touch or {}).get("not_before")
        return datetime.fromisoformat(v) if v else None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def defaults_sha256(d: EffectiveDefaults) -> str:
    blob = json.dumps({"base": d.base, "policies": d.policies}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _defaults(session: Session | None, kb: KnowledgeBase, campaign_id: str | None) -> EffectiveDefaults:
    if session is None:
        return EffectiveDefaults(agent=AGENT, base=dict(kb.defaults))
    from paralax.agents.defaults import effective_defaults

    return effective_defaults(session, AGENT, campaign_id=campaign_id, scope={}, kb=kb)


def _campaign_hours(session: Session, lead: Any) -> dict[str, Any]:
    """The lead's campaign's own days and hours per channel, only for the channels it sets (campaign limits,
    owner 12 Dec 2026); the rest keep A2 + G6. The eval hard checks stay on those defaults."""
    from paralax.db.models import Campaign
    from paralax.services.campaign_limits import CHANNELS, hours_if_set

    campaign = session.get(Campaign, lead.campaign_id)
    out = {ch: hours_if_set(campaign, ch) for ch in CHANNELS}
    return {ch: h for ch, h in out.items() if h is not None}


def build_plan(
    session: Session, lead: Any, *, now: datetime, d: EffectiveDefaults, kb: KnowledgeBase | None = None
) -> ChannelPlan:
    """Compute (never write) one lead's plan from the database."""
    from paralax.agents.channel_strategist.live import plan_inputs

    pf, pi, meta = plan_inputs(session, lead, now, d)
    planned = en.plan_person(pf, pi, d)
    ft = planned["first_touch"]
    decision, blocked = "plan", None
    reasons = list(planned["reasons"])
    if pf.dnc:
        decision, blocked = "blocked", "suppressed_or_do_not_contact:" + ",".join(pf.dnc_reasons)
    elif meta["company_paused"]:
        decision, blocked = "blocked", "company_paused_on_reply"
        reasons.append(
            {"rule_id": "CS-020", "text": "someone at the company replied: every touch there is paused"}
        )
    elif not pi.brief_channels:
        decision, blocked = "no_channel", "brief_ticks_no_channel"
        reasons.append(
            {"rule_id": "CS-001", "text": "the approved brief ticks no channel: nothing is planned"}
        )
    elif ft is None:
        decision, blocked = "no_channel", "no_verified_detail_on_a_ticked_channel"
    if decision != "plan":
        ft = None
    if ft is not None:
        own = _campaign_hours(session, lead)
        first_hours = own.get(ft["channel"])
        nb = en.first_touch_not_before(now, tz=meta["timezone"], d=d, hours=first_hours)
        ft = {
            **ft,
            "not_before": nb.isoformat(),
            "rule": (
                "A2 Mon-Fri 09:00-18:00; G6 no Sat/Sun, Fri < 11:30"
                if first_hours is None
                else "the campaign's own days and hours: " + en.window_text(first_hours)
            ),
        }
        planned["sequence"] = en.touch_dates(planned["sequence"], nb, hours=own)
        for t in planned["sequence"]:
            if t.get("channel") in own and t.get("window"):
                t["window"] = en.window_text(own[t["channel"]])
        cap = (pi.capacity or {}).get(ft["channel"])
        if cap is not None and cap.room_today <= 0:
            planned["handoffs"].append(
                {
                    "to": "channel_operator",
                    "ask": "capacity_review",
                    "channel": ft["channel"],
                    "rule_id": "CS-023",
                }
            )
            reasons.append(
                {"rule_id": "CS-023", "text": f"{ft['channel']}: no room today; the schedule stretches"}
            )
    if pi.evidence_ids or pi.evidence_level < 4:
        reasons.append(
            {
                "rule_id": "CS-006",
                "text": f"evidence level {pi.evidence_level}: {pi.evidence_text}".strip(": "),
            }
        )
    reasons.append(
        {"rule_id": "CS-039", "text": "plan stored with its reasons, the switches read and the must_not list"}
    )
    return ChannelPlan(
        lead_id=lead.id,
        person_id=pf.id,
        company_id=meta["company"].id if meta["company"] is not None else None,
        campaign_id=lead.campaign_id,
        decision=decision,
        first_touch=ft,
        channels=list(planned["channels"]) if decision == "plan" else [],
        channel_rows=planned["channel_rows"],
        sequence=planned["sequence"] if decision == "plan" else [],
        pending=planned["pending"],
        excluded=planned["excluded"],
        single_channel_flag=planned["single_channel_flag"] if decision == "plan" else False,
        handoffs=planned["handoffs"] if not pf.dnc else [],
        reasons=_dedupe(reasons),
        blocked_reason=blocked,
        evidence_level=pi.evidence_level,
        evidence_ids=list(pi.evidence_ids),
        brief_channels=list(pi.brief_channels or []),
        owner_switches_read=dict(pi.switches),
        owner_user_id=meta["owner_user_id"],
        playbook=(kb.version.lstrip("v") if kb else str(d.get("playbook_version"))),
        defaults_sha256=defaults_sha256(d),
        planned_at=now.isoformat(),
    )


def _dedupe(reasons: list[dict[str, str]]) -> list[dict[str, str]]:
    seen, out = set(), []
    for r in reasons:
        key = (r.get("rule_id"), r.get("text"))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


# ======================================================================================= qualification


def strategist_qualified(
    session: Session, *, model_config_hash: str | None = None, kb: KnowledgeBase | None = None
) -> bool:
    """True only when the CURRENT knowledge base (by content hash) has a passing, full EvalRun for the model
    config. A knowledge base edited after its eval is not qualified until it is evaluated again."""
    from paralax.db.models import EvalRun, PlaybookVersion

    kb = kb or KnowledgeBase.load(AGENT)
    if model_config_hash is None:
        from paralax.llm import LLMClient

        model_config_hash = LLMClient(session=session).model_config_hash()
    pv_ids = list(
        session.scalars(
            select(PlaybookVersion.id).where(
                PlaybookVersion.agent == AGENT, PlaybookVersion.content_hash == kb.content_hash
            )
        )
    )
    if not pv_ids:
        return False
    runs = session.scalars(
        select(EvalRun).where(
            EvalRun.agent == AGENT,
            EvalRun.playbook_version_id.in_(pv_ids),
            EvalRun.model_config_hash == model_config_hash,
            EvalRun.passed.is_(True),
        )
    ).all()
    return any(not (r.results or {}).get("partial") for r in runs)


def plan_channels(
    session: Session,
    lead: Any,
    *,
    clock: Clock | None = None,
    model_config_hash: str | None = None,
    qualified: bool | None = None,
    persist: bool = True,
    kb: KnowledgeBase | None = None,
) -> ChannelPlan | None:
    """The pipeline's entry point (``draft_first_touches``). ``None`` = the agent is not qualified: use the
    brief's ticked channels (G7 fallback). Otherwise the lead's plan, stored as a ``sequences`` row unless
    ``persist=False``. Pass ``qualified`` (from ``strategist_qualified``, once per job) to skip the lookup."""
    kb = kb or KnowledgeBase.load(AGENT)
    if qualified is None:
        qualified = strategist_qualified(session, model_config_hash=model_config_hash, kb=kb)
    if not qualified:
        return None
    clock = clock or SystemClock()
    d = _defaults(session, kb, lead.campaign_id)
    plan = build_plan(session, lead, now=clock.now(), d=d, kb=kb)
    if persist:
        from paralax.agents.channel_strategist.persist import persist_plan
        from paralax.agents.knowledge import active_playbook_version

        pv = active_playbook_version(session, AGENT)
        row = persist_plan(session, plan.as_dict(), clock=clock, playbook_version_id=pv.id if pv else None)
        plan.sequence_id = row.id
    return plan


# =============================================================================================== the agent


def _leads(session: Session, inp: Mapping[str, Any]) -> list[Any]:
    from paralax.db.models import CampaignCompany, Lead

    if inp.get("lead_id"):
        lead = session.get(Lead, str(inp["lead_id"]))
        if lead is None:
            raise Permanent(f"channel_strategist: unknown lead {inp['lead_id']}")
        return [lead]
    return list(
        session.scalars(
            select(Lead)
            .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
            .where(
                Lead.campaign_id == str(inp["campaign_id"]),
                CampaignCompany.in_approved_target_list.is_(True),
                Lead.state == "new",
                Lead.wave == 1,
            )
        )
    )


@register_agent(AGENT)
class ChannelStrategist:
    name = AGENT
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("lead_id") or inp.get("campaign_id"):
            return self._run_live(ctx, inp)
        out = run_case(inp, ctx.defaults)
        out["version"] = {
            "playbook": ctx.knowledge.version.lstrip("v") if ctx.knowledge else "",
            "defaults_sha256": defaults_sha256(ctx.defaults),
        }
        rule_ids = sorted({str(r["rule_id"]) for r in out["reasons"] if r.get("rule_id")})
        logged = [
            LoggedDecision(
                choice=f"{out['decision']}: "
                + ", ".join(f"{r['channel']}={r['role']}" for r in out.get("channels") or [])[:1500],
                options_considered=list(en.ALL_CHANNELS),
                reasoning="; ".join(r["text"] for r in out["reasons"])[:4000],
                confidence=0.8,
                rule_ids=rule_ids,
            )
        ]
        return AgentResult(output=out, logged_decisions=logged)

    def _run_live(self, ctx: AgentContext, inp: Mapping[str, Any]) -> AgentResult:
        if ctx.session is None:
            raise Permanent("channel_strategist: a live run needs a database session")
        now = ctx.clock.now()
        plans = [
            build_plan(ctx.session, lead, now=now, d=ctx.defaults, kb=ctx.knowledge).as_dict()
            for lead in _leads(ctx.session, inp)
        ]
        logged = [
            LoggedDecision(
                choice=f"{p['lead_id']}: first touch {(p['first_touch'] or {}).get('channel')}; "
                f"order {p['channels']}",
                options_considered=[r["channel"] for r in p["channel_rows"]],
                reasoning="; ".join(r["text"] for r in p["reasons"])[:4000],
                confidence=0.9,
                lead_id=p["lead_id"],
                company_id=p["company_id"],
                rule_ids=sorted({r["rule_id"] for r in p["reasons"]}),
            )
            for p in plans
        ]
        from paralax.services import trail

        for p in plans:
            ctx.trail.output(
                "sequence",
                f"ref:{p['lead_id']}",
                intent="choose this person's channels and their order",
                based_on=[trail.rule(r) for r in sorted({r["rule_id"] for r in p["reasons"]})],
                company_id=p.get("company_id"),
                lead_id=p["lead_id"],
            )
        return AgentResult(output={"mode": "live", "plans": plans}, logged_decisions=logged)


def _after(jctx: Any, job: Any, result: AgentResult, applied: dict[str, Any]) -> dict[str, Any]:
    from paralax.agents.channel_strategist.persist import persist

    res = persist(jctx.session, result.output, clock=jctx.clock)
    plans = (result.output or {}).get("plans") or []
    res["trail_refs"] = {
        str(p["lead_id"]): sid for p, sid in zip(plans, res.get("sequence_ids") or [], strict=False)
    }
    return res


register_after_hook(AGENT, _after)
