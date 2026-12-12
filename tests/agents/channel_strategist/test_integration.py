"""Channel Strategist against the database: plan_channels (the pipeline's call), the live agent job and its
after-run hook, plans stored as data, evidence from findings, capacity and health, the G6 first-touch time,
and the documented integration into draft_first_touches."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.agents.channel_strategist import agent as cs
from paralax.agents.channel_strategist.acceptance import check_plan_handover, plan_acceptance_problems
from paralax.agents.channel_strategist.kpis import plan_coverage
from paralax.core.clock import FrozenClock
from paralax.db.models import DecisionLog, Finding, HandoverCheck, Sequence
from paralax.llm import FakeLLM
from paralax.training import run_eval
from tests.agents.channel_strategist import world
from tests.agents.channel_strategist.test_eval import FixedJudge

HASH = FakeLLM().model_config_hash()


@pytest.fixture
def qualified(session, clock) -> str:
    run = run_eval(session, "channel_strategist", llm=FakeLLM(), clock=clock, judge=FixedJudge())
    assert run.passed
    return HASH


def test_not_qualified_returns_none_and_writes_nothing(session, clock) -> None:
    w = world.build(session, clock)
    assert cs.plan_channels(session, w.lead, clock=clock, model_config_hash=HASH) is None
    assert session.scalars(select(Sequence)).all() == []


def test_qualified_plan_is_stored_once_per_lead(session, clock, qualified) -> None:
    w = world.build(session, clock)
    plan = cs.plan_channels(session, w.lead, clock=clock, model_config_hash=qualified)
    assert plan is not None and plan.decision == "plan"
    assert plan.first_touch_channel == "whatsapp"  # SOP table (level 4): WhatsApp first in the UAE
    assert plan.channels == ["whatsapp", "email", "linkedin"]
    assert plan.first_touch["contact_point_id"] == w.cps["whatsapp"].id
    assert plan.not_before.isoformat().startswith("2026-11-09T12:00")  # Mon 12:00 Dubai: now
    row = session.get(Sequence, plan.sequence_id)
    assert row.plan["kind"] == "channel_plan" and row.plan["version"] == 1 and row.status == "active"
    assert session.scalars(select(DecisionLog).where(DecisionLog.agent == "channel_strategist")).all()
    again = cs.plan_channels(session, w.lead, clock=clock, model_config_hash=qualified)
    assert again.sequence_id == plan.sequence_id  # same content: same row
    w.cps["whatsapp"].verification = "failed"
    session.flush()
    third = cs.plan_channels(session, w.lead, clock=clock, model_config_hash=qualified)
    assert third.first_touch_channel == "email" and third.sequence_id != plan.sequence_id
    assert session.get(Sequence, plan.sequence_id).status == "cancelled"
    assert session.get(Sequence, third.sequence_id).plan["version"] == 2
    assert plan_acceptance_problems(third.as_dict(), session) == []
    assert check_plan_handover(session, third.as_dict(), clock=clock) is True
    assert session.scalars(select(HandoverCheck)).first().passed
    assert plan_coverage(session, w.campaign.id)["first_touch_mix"] == {"email": 1}


def test_proxy_evidence_is_level_two(session, clock, qualified) -> None:
    w = world.build(session, clock)
    session.add(
        Finding(
            campaign_id=w.campaign.id,
            company_id=w.company.id,
            kind="measured",
            method="email_enquiry",
            metric_key="first_human_reply_working_minutes",
            observed_at=clock.now() - timedelta(days=2),
        )
    )
    session.flush()
    plan = cs.plan_channels(session, w.lead, clock=clock, qualified=True, persist=False)
    assert plan.evidence_level == 2 and plan.first_touch_channel == "email" and plan.evidence_ids


def test_friday_afternoon_first_touch_waits_for_monday(session, qualified) -> None:
    fri = FrozenClock(datetime(2026, 11, 13, 9, 0, tzinfo=UTC))  # Fri 13:00 Dubai
    w = world.build(session, fri)
    plan = cs.plan_channels(session, w.lead, clock=fri, qualified=True, persist=False)
    assert plan.not_before.isoformat().startswith("2026-11-16T09:00")


def test_the_campaigns_whatsapp_hours_set_the_first_touch_time(session, qualified) -> None:
    """Campaign limits (owner, 12 Dec 2026): WhatsApp all week with no Friday cut -> Friday 13:00 is fine."""
    fri = FrozenClock(datetime(2026, 11, 13, 9, 0, tzinfo=UTC))  # Fri 13:00 Dubai
    w = world.build(session, fri)
    w.campaign.options = {
        **(w.campaign.options or {}),
        "limits": {"hours": {"whatsapp": {"days": [0, 1, 2, 3, 4, 5, 6], "friday_end": "none"}}},
    }
    session.flush()
    plan = cs.plan_channels(session, w.lead, clock=fri, qualified=True, persist=False)
    assert plan.first_touch_channel == "whatsapp"
    assert plan.not_before.isoformat().startswith("2026-11-13T13:00")


def test_paused_pool_holds_the_channel(session, clock, qualified) -> None:
    w = world.build(session, clock)
    w.pools["whatsapp"].status = "paused_for_review"
    session.flush()
    plan = cs.plan_channels(session, w.lead, clock=clock, qualified=True, persist=False)
    assert plan.first_touch_channel == "email"
    assert {"channel": "whatsapp", "reason": "pool_paused_for_review"} in plan.excluded


def test_company_reply_pauses_the_plan(session, clock, qualified) -> None:
    w = world.build(session, clock)
    w.cc.company_lock_at = clock.now()
    session.flush()
    plan = cs.plan_channels(session, w.lead, clock=clock, qualified=True)
    assert plan.decision == "blocked" and plan.first_touch is None
    assert session.get(Sequence, plan.sequence_id).status == "paused"


def test_live_job_writes_plans_through_the_after_hook(session, clock, qualified) -> None:
    from paralax.agents.registry import agent_job_handler
    from paralax.orchestrator.queue import enqueue

    w = world.build(session, clock)
    handler = agent_job_handler("channel_strategist", llm_factory=lambda jctx, job: FakeLLM())
    try:
        job = enqueue(
            session,
            kind="agent.channel_strategist",
            payload={"input": {"campaign_id": w.campaign.id}},
            idempotency_key="cs-live",
            campaign_id=w.campaign.id,
            clock=clock,
        )

        class J:
            pass

        jctx = J()
        jctx.session, jctx.clock, jctx.settings = session, clock, None
        out = handler(jctx, job)
    finally:
        agent_job_handler("channel_strategist")
    assert out["mode"] == "live" and len(out["output"]["plans"]) == 1
    seq_ids = out["pipeline"]["sequence_ids"]
    assert session.get(Sequence, seq_ids[0]).plan["first_touch"]["channel"] == "whatsapp"


def _draft_like_the_pipeline(session, clock, campaign_id: str, leads, *, model_config_hash: str):
    """The integration documented for orchestrator/pipeline.py draft_first_touches, run here without editing
    the pipeline: plan when qualified, else the brief's ticked channels (G7)."""
    from paralax.orchestrator.pipeline import CHAT_CHANNELS, _brief_channels, _has_verified_contact

    channels = _brief_channels(session, campaign_id)
    ok = cs.strategist_qualified(session, model_config_hash=model_config_hash)
    by_channel: dict[str, list] = {c: [] for c in channels}
    for lead in leads:
        plan = cs.plan_channels(session, lead, clock=clock, qualified=ok) if ok else None
        if plan is not None:
            ch = plan.first_touch_channel
            if ch in by_channel:
                by_channel[ch].append(lead)
            continue
        for ch in channels:  # unchanged G7 fallback
            if ch in CHAT_CHANNELS and not _has_verified_contact(session, lead, ch):
                continue
            by_channel[ch].append(lead)
            break
    return {c: [lead.id for lead in v] for c, v in by_channel.items()}


def test_documented_pipeline_integration(session, clock) -> None:
    w = world.build(session, clock, ticked=("email", "linkedin"))
    # not qualified: the G7 fallback (FIRST_TOUCH_ORDER over the ticked channels) -> email
    got = _draft_like_the_pipeline(session, clock, w.campaign.id, [w.lead], model_config_hash=HASH)
    assert got["email"] == [w.lead.id]
    run_eval(session, "channel_strategist", llm=FakeLLM(), clock=clock, judge=FixedJudge())
    w.person.title = "Owner"  # CS-015: LinkedIn (active, verified) before cold email for an owner
    session.flush()
    got = _draft_like_the_pipeline(session, clock, w.campaign.id, [w.lead], model_config_hash=HASH)
    assert got == {"email": [], "linkedin": [w.lead.id]}
