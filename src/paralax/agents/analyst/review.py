"""Result-triggered reviews (playbook section D) and the ``analyst.review`` job.

The job is cheap and frequent (the scheduler queues it once an hour); a REVIEW happens only when a result
trigger fires (AN-037, AN-038), never because of the day or the hour:
- a KPI's status changes to ``fail`` (read from the ``analyst.kpi_status_changed`` events);
- each further 200 first touches on a channel, 25 positive replies or 10 meetings since the last review;
- a guardrail breach (ban, block, report, complaint): a report only, never a change proposal;
- the owner asks (``payload.owner_request``).

Each run: compute every KPI from events, store changed snapshots, record status changes, check the triggers.
On a trigger: name the weakest link only if a KPI is established below target (AN-039) and propose ONE change
of one agent's default through ``services.decisions.propose`` (Gate 4, AN-040/AN-041), with a frozen
pre-registration (``experiment.preregistered``, AN-044). Locked rules, guardrails and owner switches are never
proposed (AN-042). Until the Analyst is qualified (a passing eval of the current playbook for the model in
use)
the review is still written but no proposal is made (``proposal_withheld``).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.analyst import engine as en
from paralax.agents.analyst import kpis as live
from paralax.agents.analyst import persist as ps
from paralax.agents.base import ProposedDecision
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Campaign, Decision, Event
from paralax.orchestrator.handlers import JobContext, handler

AGENT = "analyst"
ACTIVE = ("active", "running", "launched")


def analyst_defaults(session: Session | None = None, campaign_id: str | None = None) -> EffectiveDefaults:
    kb = KnowledgeBase.load(AGENT)
    if session is None:
        return EffectiveDefaults(agent=AGENT, base=dict(kb.defaults))
    from paralax.agents.defaults import effective_defaults

    return effective_defaults(session, AGENT, campaign_id=campaign_id, scope={}, kb=kb)


def _triggers(
    session: Session,
    campaign_id: str,
    *,
    changes: list[dict[str, str]],
    cnt: Mapping[str, Any],
    prev: Event | None,
    owner_request: bool,
    d: Any,
) -> list[dict[str, str]]:
    trig: list[dict[str, str]] = []
    for ch in changes:
        if ch["to"] == "fail" and ch.get("from") != "fail" and ch["key"] not in en.GUARDRAIL_KPIS:
            trig.append({"kind": "kpi_fail", "ref": ch["key"]})
    before = ((prev.payload or {}).get("counters") if prev is not None else None) or {}
    ft_before = before.get("first_touches") or {}
    fired, _ = en.outcome_triggers(
        first_touches={
            ch: {"before": int(ft_before.get(ch) or 0), "after": int(n)}
            for ch, n in (cnt.get("first_touches") or {}).items()
        },
        positives=(int(before.get("positive_replies") or 0), int(cnt.get("positive_replies") or 0)),
        meetings=(int(before.get("meetings") or 0), int(cnt.get("meetings") or 0)),
        d=d,
    )
    trig += fired
    since = prev.occurred_at if prev is not None else None
    stmt = select(Event).where(Event.type == "account.signal")
    if since is not None:
        stmt = stmt.where(Event.occurred_at > since)
    for ev in session.scalars(stmt.order_by(Event.occurred_at)):
        if str((ev.payload or {}).get("kind")) in en.SIGNAL_BREACH_KINDS:
            trig.append({"kind": "guardrail_breach", "ref": ev.id})
            break
    if owner_request:
        trig.append({"kind": "owner_request", "ref": "owner"})
    return trig


def _pending_same_key(session: Session, campaign_id: str, key: str) -> bool:
    return (
        session.scalars(
            select(Decision.id).where(
                Decision.agent == AGENT,
                Decision.campaign_id == campaign_id,
                Decision.default_key == key,
                Decision.status == "pending",
            )
        ).first()
        is not None
    )


def build_review(
    measured: Mapping[str, Any], triggers: list[dict[str, str]], *, snapshot_ids: Mapping[str, str], d: Any
) -> dict[str, Any]:
    """The one-page review (AN-043) as data. Pure."""
    cards = list(measured["cards"])
    prim = en.primary_trigger(triggers)
    wl = None
    proposal = None
    if prim and prim["kind"] != "guardrail_breach":
        wl = en.weakest_link(cards, handover_rejects=measured.get("handover_shares") or {}, d=d)
        if wl is not None:
            card = next((c for c in cards if c.get("key") == wl.get("kpi")), {"key": wl.get("kpi")})
            ev = {**card, "snapshot_ids": [snapshot_ids[k] for k in [wl.get("kpi")] if k in snapshot_ids]}
            proposal = en._lever_proposal(str(wl["agent"]), wl.get("kpi"), ev, d)  # noqa: SLF001
    lines = [f"Review triggered by {prim['kind'].replace('_', ' ')} ({prim['ref']})." if prim else ""]
    touched = {t["ref"] for t in triggers}
    for c in cards:
        if c.get("status") in ("fail", "pass") or c.get("key") in touched:
            lines.append(en.card_sentence(c))
    if prim and prim["kind"] == "guardrail_breach":
        lines.append(
            "Guardrail breach: reported at once; the Channel Operator acts on its own locked rules. "
            "No change is proposed in this review."
        )
    elif wl is None:
        lines.append("No weakest link established: no KPI is established below target.")
    else:
        lines.append(f"Weakest link: {wl['agent']}, {wl['why']}.")
    nm = measured.get("not_measurable") or []
    if nm:
        lines.append(f"Not measurable yet (no events recorded): {', '.join(nm)}.")
    return {
        "playbook_version": str(d.get("playbook_version") or "1.0"),
        "trigger": prim,
        "triggers": triggers,
        "kpis": [
            {
                k: c.get(k)
                for k in (
                    "key",
                    "agent",
                    "value",
                    "numerator",
                    "denominator",
                    "interval",
                    "method",
                    "target",
                    "status",
                    "n_needed",
                    "event_ids_sample",
                    "missing_events",
                )
            }
            for c in cards
        ],
        "weakest_link": wl,
        "not_established": [
            c["key"] for c in cards if c.get("status") in ("inconclusive", "insufficient_data")
        ],
        "not_measurable": nm,
        "proposal": proposal,
        "caveats": ["last_touch_attribution", "immature_cohorts_excluded"],
        "counters": measured.get("counters"),
        "text": "\n".join(x for x in lines if x),
    }


def review_campaign(
    session: Session,
    campaign_id: str,
    *,
    clock: Clock,
    qualified: bool,
    owner_request: bool = False,
    job_id: str | None = None,
    d: Any = None,
) -> dict[str, Any]:
    d = d or analyst_defaults(session, campaign_id)
    ps.seed_kpi_definitions(session, d)
    measured = live.campaign_kpis(session, campaign_id, now=clock.now(), d=d)
    snaps = ps.write_snapshots(
        session, campaign_id, measured["cards"], clock=clock, funnel=measured["funnel"]
    )
    changes = ps.record_status_changes(session, campaign_id, measured["cards"], clock=clock)
    prev = ps.last_review(session, campaign_id)
    triggers = _triggers(
        session,
        campaign_id,
        changes=changes,
        cnt=measured["counters"],
        prev=prev,
        owner_request=owner_request,
        d=d,
    )
    result: dict[str, Any] = {"campaign_id": campaign_id, "snapshots": len(snaps), "status_changes": changes}
    if not triggers:
        result["review"] = None
        return result
    review = build_review(measured, triggers, snapshot_ids=snaps, d=d)
    prop = review.get("proposal")
    decision_id = None
    if prop and not qualified:
        review["proposal_withheld"] = (
            "the Analyst is not qualified yet (no passing eval for this model config)"
        )
        review["proposal"] = None
    elif prop and _pending_same_key(session, campaign_id, prop["default_key"]):
        review["proposal_withheld"] = f"a proposal for {prop['default_key']} is already waiting for approval"
        review["proposal"] = None
    elif prop:
        decision_id = propose_change(session, campaign_id, prop, clock=clock, job_id=job_id)
        review["proposal"] = {**prop, "decision_id": decision_id}
    from paralax.agents.analyst.acceptance import check_review_handover

    pv = _pv_id(session)
    ev = ps.record_review(session, campaign_id, review, clock=clock, playbook_version_id=pv, job_id=job_id)
    check_review_handover(session, review, review_event_id=ev.id, clock=clock)
    result.update({"review": ev.id, "trigger": review["trigger"], "decision_id": decision_id})
    return result


def _pv_id(session: Session) -> str | None:
    from paralax.agents.knowledge import active_playbook_version

    pv = active_playbook_version(session, AGENT)
    return pv.id if pv else None


def propose_change(
    session: Session, campaign_id: str, prop: Mapping[str, Any], *, clock: Clock, job_id: str | None = None
) -> str:
    """Gate 4: one default of one agent (AN-041). The target agent's defaults give the current value and its
    locked keys; a locked key is auto-rejected by ``propose`` (and never reaches here: ``make_proposal``
    refuses it first)."""
    from paralax.services.decisions import propose

    target = str(prop["agent"])
    try:
        kb = KnowledgeBase.load(target)
        base, locked = {target: dict(kb.defaults)}, {f"{target}.{k}" for k in kb.locked_keys}
    except Exception:  # noqa: BLE001
        base, locked = {}, set()
    plan = prop.get("test_plan") or {}
    decision = propose(
        session,
        agent=AGENT,
        proposal=ProposedDecision(
            default_key=str(prop["default_key"]),
            proposed_value=prop.get("to"),
            scope_type="campaign",
            scope_ref={},
            reasoning=f"{prop.get('reasoning')}. Test plan: {plan.get('n_per_arm')} companies per arm, "
            f"randomised by {plan.get('randomisation_unit')}, {plan.get('looks')} look(s); rollback: "
            f"{prop.get('rollback')}",
            evidence_finding_ids=[f"kpi_snapshot:{i}" for i in prop.get("evidence_snapshot_ids") or []]
            + [f"event:{i}" for i in (prop.get("evidence_event_ids") or [])[:10]],
            expected_effect=str(prop.get("expected_effect")),
            cost_estimate=str(prop.get("cost") or ""),
            risk=str(prop.get("risk") or ""),
            confidence=0.5,
        ),
        campaign_id=campaign_id,
        job_id=job_id,
        clock=clock,
        defaults=EffectiveDefaults(agent=AGENT, base=base),
        locked_keys=locked,
    )
    record_event(
        session,
        entity_type="decision",
        entity_id=decision.id,
        type="experiment.preregistered",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=campaign_id,
        payload={"default_key": decision.default_key, "plan": plan, "status": "proposed_not_started"},
        job_id=job_id,
        clock=clock,
    )
    session.flush()
    return decision.id


# =============================================================================================== the job


def _campaigns(session: Session, payload: Mapping[str, Any]) -> list[str]:
    if payload.get("campaign_id"):
        return [str(payload["campaign_id"])]
    return list(session.scalars(select(Campaign.id).where(Campaign.status.in_(ACTIVE))))


def analyst_qualified(jctx: Any, job: Any) -> bool:
    from paralax.agents.analyst import agent as _agent  # noqa: F401  (registers the agent)
    from paralax.agents.registry import agent_qualified

    try:
        return bool(agent_qualified(jctx, AGENT, job))
    except Exception:  # noqa: BLE001 - no model configured: not qualified
        return False


@handler("analyst.review")
def analyst_review_job(jctx: JobContext, job: Any) -> dict[str, Any]:
    payload = job.payload or {}
    qualified = analyst_qualified(jctx, job)
    out = []
    for cid in _campaigns(jctx.session, payload):
        out.append(
            review_campaign(
                jctx.session,
                cid,
                clock=jctx.clock,
                qualified=qualified,
                owner_request=bool(payload.get("owner_request")),
                job_id=job.id,
            )
        )
    return {"qualified": qualified, "campaigns": out}


def schedule_review(session: Session, clock: Clock, now: datetime | None = None) -> bool:
    """Queue one ``analyst.review`` check per hour (idempotent per hour). The check reviews only on a result
    trigger; the hour is when it LOOKS, never a reason to review (AN-037)."""
    from paralax.orchestrator import queue

    now = now or clock.now()
    key = f"analyst.review:{now.strftime('%Y%m%dT%H')}"
    job = queue.enqueue(session, kind="analyst.review", idempotency_key=key, priority=60, clock=clock)
    return job.idempotency_key == key
