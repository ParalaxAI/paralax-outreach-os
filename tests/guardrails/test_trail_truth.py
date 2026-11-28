"""Agent trail: only causes the system can prove are kept (owner, 29 Nov 2026: "true facts only").

Every cause type is checked with a true and a false case. A false cause is dropped when written and an event
``trail.invalid_cause`` records it; nothing invented ever reaches the page."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.agents import conditions
from paralax.db.models import (
    Campaign,
    Company,
    Decision,
    Event,
    Finding,
    OwnerNote,
    ResearchPlan,
    TrailStep,
)
from paralax.services import trail
from paralax.services.trail import Scope, TrailRecorder, validate

pytestmark = pytest.mark.guardrail


@pytest.fixture
def world(session, clock):  # type: ignore[no-untyped-def]
    camp = Campaign(name="c")
    other_camp = Campaign(name="other")
    co, other_co = Company(name="A"), Company(name="B")
    session.add_all([camp, other_camp, co, other_co])
    session.flush()
    f_ours = Finding(
        campaign_id=camp.id, company_id=co.id, kind="public_fact", method="website", observed_at=clock.now()
    )
    f_other = Finding(
        campaign_id=camp.id,
        company_id=other_co.id,
        kind="public_fact",
        method="website",
        observed_at=clock.now(),
    )
    session.add_all([f_ours, f_other])
    session.flush()
    return {"camp": camp, "co": co, "f_ours": f_ours, "f_other": f_other}


def _scope(w, clock, agent="proxy_researcher", **kw):  # type: ignore[no-untyped-def]
    return Scope(agent=agent, at=clock.now(), campaign_id=w["camp"].id, company_id=w["co"].id, **kw)


def test_rule_must_exist_in_the_agents_playbook(session, clock, world) -> None:
    s = _scope(world, clock)
    assert validate(session, trail.rule("PR-014"), s)
    assert not validate(session, trail.rule("PR-999"), s)
    assert not validate(session, trail.rule("CW-011"), s)  # another agent's rule


def test_plan_entry_must_be_approved_before_the_step_and_contain_the_method(session, clock, world) -> None:
    p = ResearchPlan(
        campaign_id=world["camp"].id,
        status="approved",
        methods=["google_reviews"],
        decided_at=clock.now() - timedelta(hours=1),
    )
    late = ResearchPlan(
        campaign_id=world["camp"].id,
        version=2,
        status="approved",
        methods=["google_reviews"],
        decided_at=clock.now() + timedelta(hours=1),
    )
    pending = ResearchPlan(
        campaign_id=world["camp"].id, version=3, status="pending", methods=["google_reviews"]
    )
    session.add_all([p, late, pending])
    session.flush()
    s = _scope(world, clock)
    assert validate(session, trail.plan(p.id, "google_reviews"), s)
    assert not validate(session, trail.plan(p.id, "website_audit"), s)
    assert not validate(session, trail.plan(late.id, "google_reviews"), s)
    assert not validate(session, trail.plan(pending.id, "google_reviews"), s)
    assert not validate(session, trail.plan("no-such-plan", "google_reviews"), s)


def test_note_must_be_for_this_agent_and_active_at_the_time(session, clock, world) -> None:
    mine = OwnerNote(agent="proxy_researcher", campaign_id=world["camp"].id, text="skip tripadvisor")
    everyone = OwnerNote(agent="", campaign_id=None, text="be brief")
    others = OwnerNote(agent="copywriter", campaign_id=world["camp"].id, text="x")
    gone = OwnerNote(
        agent="proxy_researcher",
        text="old",
        status="withdrawn",
        withdrawn_at=clock.now() - timedelta(minutes=1),
    )
    for n in (mine, everyone, others, gone):
        n.created_at = clock.now() - timedelta(hours=2)  # the frozen clock is earlier than the row default
    session.add_all([mine, everyone, others, gone])
    session.flush()
    s = _scope(world, clock)
    assert validate(session, trail.note(mine.id), s)
    assert validate(session, trail.note(everyone.id), s)
    assert not validate(session, trail.note(others.id), s)
    assert not validate(session, trail.note(gone.id), s)


def test_finding_must_belong_to_this_company(session, clock, world) -> None:
    s = _scope(world, clock)
    assert validate(session, trail.finding(world["f_ours"].id), s)
    assert not validate(session, trail.finding(world["f_other"].id), s)
    assert not validate(session, trail.finding("nope"), s)


def test_setting_must_exist_in_the_agents_defaults(session, clock, world) -> None:
    s = _scope(world, clock)
    assert validate(session, trail.setting("reviews.window_months", 12), s)
    assert not validate(session, trail.setting("reviews.no_such_key", 1), s)


def test_campaign_option_must_match_its_value(session, clock, world) -> None:
    s = _scope(world, clock)
    assert validate(session, trail.option("review_scraping", True), s)
    assert not validate(session, trail.option("review_scraping", False), s)
    assert not validate(session, trail.option("made_up_switch", True), s)


def test_decision_must_have_the_stated_status(session, clock, world) -> None:
    d = Decision(
        agent="proxy_researcher",
        scope_type="campaign",
        default_key="methods.x",
        status="rejected",
        default_value=False,
        proposed_value=True,
    )
    session.add(d)
    session.flush()
    s = _scope(world, clock)
    assert validate(session, trail.decision(d.id, "rejected"), s)
    assert not validate(session, trail.decision(d.id, "approved"), s)


def test_condition_must_be_registered(session, clock, world) -> None:
    s = _scope(world, clock)
    assert validate(session, trail.condition(conditions.ALREADY_DONE), s)
    assert not validate(session, trail.condition("made.up"), s)


def test_ai_reason_must_be_in_the_ai_reply(session, clock, world) -> None:
    s = _scope(world, clock)
    reply = "guest reviews mention slow replies\nother text"
    assert validate(session, trail.ai("guest reviews mention slow replies"), s, ai_reply=reply)
    assert not validate(session, trail.ai("reviews are bad"), s, ai_reply=reply)
    assert not validate(session, trail.ai(""), s, ai_reply=reply)


def test_invalid_causes_are_dropped_on_write_and_recorded(session, clock, world) -> None:
    rec = TrailRecorder(
        agent="proxy_researcher",
        clock=clock,
        campaign_id=world["camp"].id,
        company_id=world["co"].id,
        job_id="job-1",
    )
    with rec.because(trail.rule("PR-014"), trail.rule("PR-999")):
        rec.step("read", "https://example.ae/")
    rec.step("read", "https://example.ae/about")
    trail.write(session, rec)
    steps = session.scalars(select(TrailStep).order_by(TrailStep.seq)).all()
    assert [c["ref"] for c in steps[0].causes] == ["PR-014"]
    assert steps[1].causes == []  # no reason recorded: stored as none, never filled in
    ev = session.scalars(select(Event).where(Event.type == "trail.invalid_cause")).all()
    assert [e.payload["ref"] for e in ev] == ["PR-999"]
