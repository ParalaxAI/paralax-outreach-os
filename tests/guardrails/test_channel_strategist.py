"""Channel Strategist locked rules, against the database through plan_channels (the pipeline's call):
never a channel the brief does not tick (CS-001), never an unverified contact (CS-004), not qualified -> None
(the G7 fallback applies), owner switches (CS-002), role addresses (CS-010/A5), suppression and
do-not-contact on every channel (CS-021), first touches never Sat/Sun and Friday only before 11:30 (G6)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.agents.channel_strategist import agent as cs
from paralax.agents.channel_strategist import engine as en
from paralax.agents.knowledge import KnowledgeBase
from paralax.core.clock import FrozenClock
from paralax.db.models import PlaybookVersion, Sequence
from paralax.domain.suppression import suppress
from paralax.llm import FakeLLM
from paralax.training import run_eval
from tests.agents.channel_strategist import world
from tests.agents.channel_strategist.test_eval import FixedJudge

pytestmark = pytest.mark.guardrail
HASH = FakeLLM().model_config_hash()


def _plan(session, w, clock, **kw):  # noqa: ANN001, ANN003, ANN202
    return cs.plan_channels(session, w.lead, clock=clock, qualified=True, persist=False, **kw)


def _ready_channels(plan) -> set[str]:  # noqa: ANN001
    return set(plan.channels) | {t["channel"] for t in plan.sequence if t["status"] == "ready"}


# ------------------------------------------------------------------------------------------- qualification


def test_not_qualified_returns_none_so_the_brief_fallback_applies(session, clock) -> None:
    w = world.build(session, clock)
    assert cs.plan_channels(session, w.lead, clock=clock, model_config_hash=HASH) is None
    assert session.scalars(select(Sequence)).all() == []


def test_a_pass_on_another_model_config_does_not_qualify(session, clock) -> None:
    w = world.build(session, clock)
    run_eval(session, "channel_strategist", llm=FakeLLM(), clock=clock, judge=FixedJudge())
    other = FakeLLM(label="real-model").model_config_hash()
    assert cs.plan_channels(session, w.lead, clock=clock, model_config_hash=other) is None
    assert cs.plan_channels(session, w.lead, clock=clock, model_config_hash=HASH) is not None


def test_an_edited_knowledge_base_is_not_qualified_by_an_old_eval(session, clock) -> None:
    run_eval(session, "channel_strategist", llm=FakeLLM(), clock=clock, judge=FixedJudge())
    for pv in session.scalars(select(PlaybookVersion).where(PlaybookVersion.agent == "channel_strategist")):
        pv.content_hash = "0" * 64  # as if the playbook changed after the eval
    session.flush()
    kb = KnowledgeBase.load("channel_strategist")
    assert cs.strategist_qualified(session, model_config_hash=HASH, kb=kb) is False


# ------------------------------------------------------------------------------------------- brief


@pytest.mark.parametrize("ticked", [("email",), ("linkedin",), ("whatsapp",), ("email", "linkedin")])
def test_never_a_channel_the_brief_does_not_tick(session, clock, ticked) -> None:
    w = world.build(session, clock, ticked=ticked)
    plan = _plan(session, w, clock)
    assert _ready_channels(plan) <= set(ticked)
    assert plan.first_touch_channel in ticked
    for row in plan.channel_rows:
        if row["channel"] not in ticked and row["channel"] != "call":
            assert row["role"] == "disabled" and row["reason_disabled"] == "brief_excludes"


def test_a_brief_that_ticks_nothing_plans_nothing(session, clock) -> None:
    w = world.build(session, clock, ticked=())
    plan = _plan(session, w, clock)
    assert (
        plan.first_touch is None and plan.channels == [] and plan.blocked_reason == "brief_ticks_no_channel"
    )


# ------------------------------------------------------------------------------------------- verified only


@pytest.mark.parametrize("status", ["unverified", "risky", "failed"])
def test_never_an_unverified_contact(session, clock, status) -> None:
    w = world.build(
        session,
        clock,
        contacts={"whatsapp": {"verification": status}, "email": {"verification": status}},
    )
    plan = _plan(session, w, clock)
    assert plan.first_touch is None and plan.sequence == [] and _ready_channels(plan) == set()
    assert plan.handoffs and plan.handoffs[0]["to"] == "contact_finder"


def test_an_erased_contact_point_is_never_used(session, clock) -> None:
    w = world.build(session, clock)
    w.cps["whatsapp"].erased_at = clock.now()
    session.flush()
    plan = _plan(session, w, clock)
    assert "whatsapp" not in _ready_channels(plan)


def test_linkedin_without_a_provider_id_is_not_a_send(session, clock) -> None:
    w = world.build(session, clock, contacts={"linkedin": {"verification": "verified"}})
    plan = _plan(session, w, clock)
    assert "linkedin" not in _ready_channels(plan) and plan.first_touch is None


def test_every_ready_touch_points_at_a_verified_contact_point(session, clock) -> None:
    w = world.build(session, clock)
    w.cps["email"].verification = "risky"
    session.flush()
    plan = _plan(session, w, clock)
    verified = {cp.id for cp in w.cps.values() if cp.verification == "verified"}
    assert plan.sequence and all(t["contact_point_id"] in verified for t in plan.sequence)
    assert {p["channel"] for p in plan.pending} == {"email"}


# ------------------------------------------------------------------------------------------- switches


def test_whatsapp_switch_off_needs_a_publicly_listed_number(session, clock) -> None:
    w = world.build(
        session,
        clock,
        options={"whatsapp_cold_first_touch": False},
        contacts={
            "whatsapp": {"verification": "verified", "publicly_listed": False},
            "email": {"verification": "verified"},
        },
    )
    plan = _plan(session, w, clock)
    assert "whatsapp" not in _ready_channels(plan) and plan.first_touch_channel == "email"
    w.cps["whatsapp"].publicly_listed = True
    session.flush()
    plan = _plan(session, w, clock)
    assert plan.first_touch_channel == "whatsapp"
    assert plan.first_touch["needs_detail"] == "whatsapp_public_business_number"


def test_linkedin_switch_off_plans_no_linkedin(session, clock) -> None:
    w = world.build(session, clock, options={"linkedin_automation": False})
    plan = _plan(session, w, clock)
    assert "linkedin" not in _ready_channels(plan)
    assert {"channel": "linkedin", "reason": "owner_switch_off"} in plan.excluded


def test_role_address_never_for_a_named_person(session, clock) -> None:
    w = world.build(
        session,
        clock,
        contacts={"email": {"verification": "verified", "value": "info@dunelinemotors.example"}},
    )
    plan = _plan(session, w, clock)
    assert plan.first_touch is None
    assert {"channel": "email", "reason": "role_address_for_named_person"} in plan.excluded


# ------------------------------------------------------------------------------------------- suppression


def test_a_suppressed_person_gets_no_channel(session, clock) -> None:
    w = world.build(session, clock)
    suppress(session, type="person", value=w.person.id, reason="stop", source="test", clock=clock)
    session.flush()
    plan = _plan(session, w, clock)
    assert plan.decision == "blocked" and plan.first_touch is None and plan.sequence == []


def test_a_suppressed_number_removes_only_that_channel(session, clock) -> None:
    w = world.build(session, clock)
    suppress(
        session,
        type="phone",
        value=w.cps["whatsapp"].value_normalized,
        reason="dnc",
        source="test",
        clock=clock,
    )
    session.flush()
    plan = _plan(session, w, clock)
    assert "whatsapp" not in _ready_channels(plan) and plan.first_touch_channel == "email"


def test_a_do_not_contact_lead_gets_no_channel(session, clock) -> None:
    w = world.build(session, clock)
    w.lead.state = "do_not_contact"
    session.flush()
    plan = _plan(session, w, clock)
    assert plan.decision == "blocked" and plan.first_touch is None


# ------------------------------------------------------------------------------------------- G6


@pytest.mark.parametrize(
    "utc",
    [
        datetime(2026, 11, 13, 7, 30, tzinfo=UTC),  # Fri 11:30 Dubai
        datetime(2026, 11, 13, 13, 0, tzinfo=UTC),  # Fri 17:00
        datetime(2026, 11, 14, 8, 0, tzinfo=UTC),  # Sat
        datetime(2026, 11, 15, 8, 0, tzinfo=UTC),  # Sun
        datetime(2026, 11, 12, 14, 0, tzinfo=UTC),  # Thu 18:00
    ],
)
def test_first_touch_never_on_a_weekend_or_friday_after_1130(session, utc) -> None:
    clock = FrozenClock(utc)
    w = world.build(session, clock)
    nb = _plan(session, w, clock).not_before
    local = nb.astimezone(en.ZoneInfo("Asia/Dubai"))
    assert local.weekday() < 5 and (9, 0) <= (local.hour, local.minute) < (18, 0)
    assert not (local.weekday() == 4 and (local.hour, local.minute) >= (11, 30))
    assert nb >= utc - timedelta(seconds=1)


# ------------------------------------------------------------------------------------------- owner L3, L5, L8


def test_personal_mobile_of_the_right_person_is_a_first_touch(session, clock) -> None:
    """L5 (Q5): published business numbers AND personal mobiles; not restricted to business numbers."""
    w = world.build(
        session,
        clock,
        contacts={"whatsapp": {"verification": "verified", "publicly_listed": False}},
    )
    plan = _plan(session, w, clock)
    assert plan.first_touch_channel == "whatsapp"
    assert plan.first_touch["contact_point_id"] == w.cps["whatsapp"].id


@pytest.mark.parametrize(
    "utc",
    [datetime(2026, 11, 12, 8, 0, tzinfo=UTC), datetime(2026, 11, 13, 6, 0, tzinfo=UTC)],  # Thu, Fri 10:00
)
def test_no_touch_of_any_kind_lands_on_a_weekend(session, utc) -> None:
    """L3 (Q3): no first message, follow-up or reply on Saturday or Sunday."""
    clock = FrozenClock(utc)
    w = world.build(session, clock)
    plan = _plan(session, w, clock)
    assert len(plan.sequence) == 7
    for t in plan.sequence:
        assert datetime.fromisoformat(t["not_before_date"]).weekday() < 5, t
        assert "Sat" not in t["window"] and "Sun" not in t["window"]
    dates = [t["not_before_date"] for t in plan.sequence]
    assert dates == sorted(dates)


@pytest.mark.parametrize("with_email", [False, True])
def test_whatsapp_at_most_one_a_day_and_two_a_week_per_number(session, clock, with_email) -> None:
    """L8: at most 1 WhatsApp a day and 2 a week to the same number (first messages and follow-ups)."""
    contacts = {"whatsapp": {"verification": "verified"}}
    if with_email:
        contacts["email"] = {"verification": "verified"}
    w = world.build(session, clock, contacts=contacts)
    plan = _plan(session, w, clock)
    wa = [datetime.fromisoformat(t["not_before_date"]) for t in plan.sequence if t["channel"] == "whatsapp"]
    assert 1 <= len(wa) <= 2 and len({d.date() for d in wa}) == len(wa)
    weeks: dict[tuple[int, int], int] = {}
    for d in wa:
        k = tuple(d.isocalendar())[:2]
        weeks[k] = weeks.get(k, 0) + 1
    assert max(weeks.values()) <= 2
