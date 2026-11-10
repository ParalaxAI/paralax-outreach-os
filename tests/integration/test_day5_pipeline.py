"""Day-5 pipeline wiring, step by step: who the draft step writes to (named person vs company inbox), people
whose card is still being built wait, an uncertain identity goes company-level, the LinkedIn-cap deferral is
re-queued for tomorrow and drafts the waiting lead when it arrives, the pre-first-touch card re-check
(PP-035), and the Buyer Mapper's after-run hook queueing the Contact Finder."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import select

from paralax.agents.base import AgentResult
from paralax.core.config import Settings
from paralax.db.models import ContactPoint, Job, Lead, Person
from paralax.orchestrator import pipeline
from paralax.orchestrator.handlers import JobContext
from paralax.orchestrator.queue import enqueue
from tests.guardrails.builders import build_world


def _ctx(session, clock) -> JobContext:
    return JobContext(session=session, clock=clock, settings=Settings(), worker_id="t")


def _job(campaign_id: str, **payload) -> Job:
    return Job(
        kind="pipeline.draft_first_touches",
        payload={"campaign_id": campaign_id, **payload},
        idempotency_key="t",
        campaign_id=campaign_id,
    )


def _company_contact(w):
    """Acme's company inbox: a company-level person, lead and verified email (Market Mapper)."""
    s = w.session
    p = Person(company_id=w.company.id, full_name="", is_company_contact=True)
    s.add(p)
    s.flush()
    lead = Lead(campaign_id=w.campaign.id, person_id=p.id, campaign_company_id=w.cc.id, state="new")
    s.add(lead)
    s.add(
        ContactPoint(
            person_id=p.id,
            company_id=w.company.id,
            channel="email",
            value_normalized="info@acmemotors.ae",
            source="https://acmemotors.ae/contact",
            verification="verified",
        )
    )
    s.flush()
    return lead


def _not_yet_messaged(w) -> None:
    """The builder's world already holds a sent first message for ``w.lead``; move it to the other lead."""
    w.message.lead_id = w.other_lead.id
    w.session.flush()


def _drafted(session) -> set[str]:
    return {
        j.payload["input"]["lead_id"]
        for j in session.scalars(select(Job).where(Job.kind == "agent.copywriter"))
    }


def test_named_person_with_verified_contact_wins_over_company_inbox(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    inbox = _company_contact(w)
    out = pipeline.draft_first_touches(_ctx(session, clock), _job(w.campaign.id))
    assert w.lead.id in _drafted(session) and inbox.id not in _drafted(session)
    assert {"lead_id": inbox.id, "reason": "named_person_reached"} in out["not_drafted"]
    assert out["channel_strategist"] is False  # not qualified: the brief's ticked channels decide (G7)


def test_uncertain_identity_goes_company_level(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    inbox = _company_contact(w)
    w.person.card = {
        "card_version": "pp-1.0",
        "identity_uncertain": True,
        "decision": "escalate",
        "hooks": [],
    }
    session.flush()
    out = pipeline.draft_first_touches(_ctx(session, clock), _job(w.campaign.id))
    assert inbox.id in _drafted(session) and w.lead.id not in _drafted(session)
    assert {"lead_id": w.lead.id, "reason": "identity_uncertain_with_a_human"} in out["not_drafted"]


def test_named_person_without_verified_contact_leaves_it_to_the_inbox(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    inbox = _company_contact(w)
    w.cp.verification = "unverified"
    session.flush()
    pipeline.draft_first_touches(_ctx(session, clock), _job(w.campaign.id))
    assert inbox.id in _drafted(session) and w.lead.id not in _drafted(session)


def test_deferred_card_waits_then_is_drafted_when_it_arrives(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    _not_yet_messaged(w)
    inbox = _company_contact(w)
    ctx = _ctx(session, clock)
    first = Job(
        kind="agent.person_profiler",
        payload={"input": {"campaign_company_id": w.cc.id}},
        idempotency_key="pp-1",
        run_after=clock.now(),
        campaign_id=w.campaign.id,
        company_id=w.company.id,
    )
    session.add(first)
    session.flush()
    result = AgentResult(
        output={
            "mode": "campaign",
            "campaign_id": w.campaign.id,
            "company_id": w.company.id,
            "cards": {},
            "deferred": [{"person_id": w.person.id, "reason": "daily_read_cap_reached"}],
        }
    )
    res = pipeline._after_person_profiler(ctx, first, result, {})
    assert res["follow_up"] == ["deferred_to_tomorrow"]
    retry = session.scalars(
        select(Job).where(Job.kind == "agent.person_profiler", Job.idempotency_key != "pp-1")
    ).one()
    assert retry.payload["input"]["deferred_retry"] == 1
    assert retry.payload["input"]["deferred_person_ids"] == [w.person.id]
    assert pipeline._aware(retry.run_after) >= clock.now() + timedelta(hours=23)

    # today's draft run: the whole company waits for the card (inbox included)
    out = pipeline.draft_first_touches(ctx, _job(w.campaign.id))
    assert out["waiting_for_card"] == [w.lead.id] and _drafted(session) & {w.lead.id, inbox.id} == set()

    # tomorrow: the card arrives, the waiting lead is drafted by a late run
    retry.status = "succeeded"
    session.flush()
    result.output = {**result.output, "deferred": []}
    res = pipeline._after_person_profiler(ctx, retry, result, {})
    assert res["follow_up"] == ["draft_waiting_leads"]
    late = session.scalars(
        select(Job).where(Job.idempotency_key.like("pipeline.draft_first_touches:late:%"))
    ).one()
    out = pipeline.draft_first_touches(ctx, late)
    assert w.lead.id in _drafted(session) and inbox.id not in _drafted(session)


def test_old_card_is_rechecked_before_first_touch_once(session, clock, monkeypatch) -> None:
    w = build_world(session, clock, channel="email")
    _not_yet_messaged(w)
    monkeypatch.setattr(pipeline, "_qualified", lambda ctx, agent, job: (True, ""))
    built = (clock.now() - timedelta(days=20)).isoformat()
    w.person.card = {"card_version": "pp-1.0", "built_at": built, "hooks": [], "writes": "formal"}
    session.flush()
    ctx = _ctx(session, clock)
    out = pipeline.draft_first_touches(ctx, _job(w.campaign.id))
    assert w.lead.id in out["waiting_for_card"] and w.lead.id not in _drafted(session)
    recheck = session.scalars(select(Job).where(Job.kind == "agent.person_profiler")).one()
    assert recheck.payload["input"] == {
        "lead_id": w.lead.id,
        "first_touch_due": clock.now().date().isoformat(),
        "recheck": True,
    }
    # the re-check ran but the card stayed old (e.g. nothing new found): draft with what we have, no loop
    recheck.status = "succeeded"
    session.flush()
    pipeline.draft_first_touches(ctx, _job(w.campaign.id, late=True))
    assert w.lead.id in _drafted(session)


def test_buyer_mapper_hook_queues_the_contact_finder(session, clock, monkeypatch) -> None:
    w = build_world(session, clock, channel="email")
    monkeypatch.setattr(
        "paralax.agents.buyer_mapper.persist.after_hook", lambda *a, **k: {"persisted": {}, "follow_up": []}
    )
    ctx = _ctx(session, clock)
    bm_job = enqueue(
        session,
        kind="agent.buyer_mapper",
        payload={"input": {"campaign_company_id": w.cc.id}},
        idempotency_key="bm-1",
        campaign_id=w.campaign.id,
        clock=clock,
    )
    mapped = SimpleNamespace(output={"campaign_company_id": w.cc.id, "decision": "map", "mode": "campaign"})
    res = pipeline._after_buyer_mapper(ctx, bm_job, mapped, {})
    cf = session.get(Job, res["contact_finder"])
    assert cf.kind == "agent.contact_finder" and cf.payload["input"] == {"campaign_company_id": w.cc.id}
    refused = SimpleNamespace(output={"campaign_company_id": w.cc.id, "decision": "company_suppressed"})
    assert pipeline._after_buyer_mapper(ctx, bm_job, refused, {})["contact_finder"] is None


def test_profiles_skipped_when_profiler_not_qualified(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    job = Job(
        kind="pipeline.contacts_check",
        payload={"campaign_id": w.campaign.id, "approval_id": "ap1"},
        idempotency_key="cc-1",
    )
    for cc in (w.cc, w.other_cc):  # contacts already searched for both companies
        enqueue(
            session,
            kind="agent.contact_finder",
            payload={},
            idempotency_key=f"cf-{cc.id}",
            campaign_id=w.campaign.id,
            company_id=cc.company_id,
            clock=clock,
        ).status = "succeeded"
    session.flush()
    assert pipeline.contacts_check(_ctx(session, clock), job) == {"next": "pipeline.draft_first_touches"}
    from paralax.db.models import Event

    ev = session.scalars(select(Event).where(Event.type == "pipeline.agent_skipped")).one()
    assert ev.payload["agent"] == "person_profiler" and "not qualified" in ev.payload["why"]
