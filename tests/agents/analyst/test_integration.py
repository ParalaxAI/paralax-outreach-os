"""The Analyst on a database: KPIs traced to events, snapshots, the catalogue, a result-triggered review with
one Gate 4 proposal, no calendar review, no locked proposals, and the Results page."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from paralax.agents.analyst import engine as en
from paralax.agents.analyst import kpis as live
from paralax.agents.analyst.review import analyst_defaults, review_campaign, schedule_review
from paralax.db.events import record_event
from paralax.db.models import Approval, Decision, Event, KpiDefinition, KpiSnapshot
from tests.agents.analyst import world

ALL_AGENTS = set(en.AGENTS)


def test_cards_cover_all_12_agents_and_trace_to_events(session, clock) -> None:
    w = world.build(session, clock, people=60, replies=1)
    m = live.campaign_kpis(session, w.campaign.id, now=clock.now(), d=analyst_defaults())
    cards = live.card_by_key(m["cards"])
    assert {c["agent"] for c in m["cards"]} >= ALL_AGENTS
    cw = cards["copywriter__first_message_reply_rate"]
    assert (cw["numerator"], cw["denominator"], cw["status"]) == (1, 60, "fail")
    ids = set(session.scalars(select(Event.id)))
    assert cw["event_ids_sample"] and set(cw["event_ids_sample"]) <= ids
    assert cards["proxy_researcher__p1_p2_with_finding_before_outreach"]["status"] == "pass"
    for key, missing in (
        ("channel_operator__inbox_placement", "seed_test.placement"),
        ("market_mapper__coverage", "market_mapper.coverage_sample_checked"),
    ):
        assert cards[key]["status"] == "not_measurable" and cards[key]["value"] is None
        assert missing in cards[key]["missing_events"]
    assert cards["conversation_manager__attendance"]["status"] == "insufficient_data"
    assert cards["north_star__client_conversion"]["status"] == "insufficient_data"
    assert not m["funnel"]["not_measurable"]
    assert m["funnel"]["overall"]["reply"]["numerator"] == 1


def test_immature_cohort_shows_no_rate(session, clock) -> None:
    w = world.build(session, clock, people=40, replies=5, days_ago=5)
    m = live.campaign_kpis(session, w.campaign.id, now=clock.now(), d=analyst_defaults())
    cw = live.card_by_key(m["cards"])["copywriter__first_message_reply_rate"]
    assert cw["denominator"] == 0 and cw["status"] == "insufficient_data" and m["funnel"]["in_progress"] == 40


def test_owner_recorded_commercial_outcomes_feed_the_funnel_and_north_star(session, clock) -> None:
    w = world.build(session, clock, people=60, replies=1, days_ago=40)
    lead = w.leads[0]
    for event_type in ("meeting.booked", "meeting.attended", "proposal.sent", "deal.won"):
        record_event(
            session,
            entity_type="lead",
            entity_id=lead.id,
            type=event_type,
            actor_type="user",
            actor_id="owner-test",
            campaign_id=w.campaign.id,
            clock=clock,
        )
    session.flush()

    metrics = live.campaign_kpis(session, w.campaign.id, now=clock.now(), d=analyst_defaults())
    overall = metrics["funnel"]["overall"]
    assert [overall[key]["numerator"] for key in ("meeting", "attended", "proposal", "won")] == [1, 1, 1, 1]
    assert metrics["counters"]["proposals"] == 1 and metrics["counters"]["won"] == 1
    north = live.card_by_key(metrics["cards"])["north_star__client_conversion"]
    assert (north["numerator"], north["denominator"]) == (1, 60)


def test_kpi_fail_triggers_one_gate4_proposal_and_snapshots(session, clock) -> None:
    w = world.build(session, clock, people=60, replies=1)
    res = review_campaign(session, w.campaign.id, clock=clock, qualified=True)
    assert res["review"] and res["trigger"]["kind"] in ("kpi_fail", "outcomes_reached")
    decisions = session.scalars(select(Decision).where(Decision.agent == "analyst")).all()
    assert len(decisions) == 1
    d = decisions[0]
    assert d.default_key == "copywriter.content.question_style_jab1" and d.status == "pending"
    assert d.default_value == "interest" and d.proposed_value == "yes_no"
    assert session.get(Approval, d.approval_id).kind == "decision"
    assert (
        session.scalar(
            select(func.count()).select_from(Event).where(Event.type == "experiment.preregistered")
        )
        == 1
    )
    review = session.get(Event, res["review"]).payload
    assert review["weakest_link"]["agent"] == "copywriter" and review["proposal"]["decision_id"] == d.id
    snaps = session.scalars(select(KpiSnapshot).where(KpiSnapshot.campaign_id == w.campaign.id)).all()
    cw = next(s for s in snaps if s.kpi_key == "copywriter__first_message_reply_rate")
    assert (cw.numerator, cw.denominator) == (1.0, 60.0) and cw.event_ids_sample
    assert session.scalar(select(func.count()).select_from(KpiDefinition)) >= 19

    # nothing new: no review, no second proposal, no new snapshot (the hour is not a reason to review)
    clock.advance(hours=1)
    again = review_campaign(session, w.campaign.id, clock=clock, qualified=True)
    assert again["review"] is None
    assert session.scalar(select(func.count()).select_from(Decision)) == 1
    # (the review's own hand-over check moves only the hand-over KPI)
    others = (
        select(func.count())
        .select_from(KpiSnapshot)
        .where(KpiSnapshot.kpi_key != "handover__sent_back_share")
    )
    assert session.scalar(others) == len([x for x in snaps if x.kpi_key != "handover__sent_back_share"])

    # owner asks: a review, but the same proposal is not sent twice
    asked = review_campaign(session, w.campaign.id, clock=clock, qualified=True, owner_request=True)
    assert asked["review"] and asked["decision_id"] is None
    assert session.scalar(select(func.count()).select_from(Decision)) == 1


def test_not_qualified_reviews_but_withholds_the_proposal(session, clock) -> None:
    w = world.build(session, clock, people=60, replies=1)
    res = review_campaign(session, w.campaign.id, clock=clock, qualified=False)
    payload = session.get(Event, res["review"]).payload
    assert payload["proposal"] is None and "not qualified" in payload["proposal_withheld"]
    assert session.scalar(select(func.count()).select_from(Decision)) == 0


def test_a_locked_lever_is_never_proposed(session, clock, monkeypatch) -> None:
    monkeypatch.setitem(en.LEVERS, "copywriter", {"key": "content.opt_out_line", "to": "none", "why": "x"})
    w = world.build(session, clock, people=60, replies=1)
    review_campaign(session, w.campaign.id, clock=clock, qualified=True)
    assert session.scalar(select(func.count()).select_from(Decision)) == 0


def test_guardrail_breach_is_a_report_without_a_proposal(session, clock) -> None:
    w = world.build(session, clock, people=60, replies=1)
    world.ev(
        session,
        clock,
        clock.now() - timedelta(hours=1),
        entity_type="sending_account",
        entity_id="acc-1",
        type="account.signal",
        payload={"kind": "banned"},
    )
    res = review_campaign(session, w.campaign.id, clock=clock, qualified=True)
    assert res["trigger"]["kind"] == "guardrail_breach"
    assert session.scalar(select(func.count()).select_from(Decision)) == 0


def test_review_job_is_queued_hourly_not_per_day(session, clock) -> None:
    from paralax.db.models import Job

    def jobs() -> int:
        return session.scalar(select(func.count()).select_from(Job).where(Job.kind == "analyst.review"))

    schedule_review(session, clock)
    schedule_review(session, clock)
    assert jobs() == 1
    clock.advance(hours=1)
    schedule_review(session, clock)
    assert jobs() == 2


def test_review_job_runs_every_active_campaign_unqualified_without_proposals(session, clock) -> None:
    from paralax.agents.analyst.review import analyst_review_job
    from paralax.orchestrator.handlers import JobContext, get_handler
    from paralax.orchestrator.queue import enqueue

    assert get_handler("analyst.review") is analyst_review_job
    w = world.build(session, clock, people=60, replies=1)
    job = enqueue(session, kind="analyst.review", idempotency_key="an-job", clock=clock)
    jctx = JobContext(session=session, clock=clock, settings=None, worker_id="t")  # type: ignore[arg-type]
    out = analyst_review_job(jctx, job)
    assert out["qualified"] is False
    assert out["campaigns"][0]["campaign_id"] == w.campaign.id and out["campaigns"][0]["review"]
    assert session.scalar(select(func.count()).select_from(Decision)) == 0
