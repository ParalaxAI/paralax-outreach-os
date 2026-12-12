"""Conversation Manager improvements (16 Nov 2026): a number given in a reply is kept for the Contact Finder,
replies carry no opt-out line, and two read-only reports show who has gone quiet and how replies are going."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.agents.conversation_manager import signals as sig
from paralax.core.clock import FrozenClock
from paralax.db.models import ContactPoint, Event, Job, Lead, Message
from paralax.services.conversation_status import conversation_status
from paralax.services.silent_leads import silent_leads, working_days_between
from tests.agents.conversation_manager.world import cm_jobs, llm_with, make_world, qualify, receive, run_job

NEW = "+971529998888"  # a number the test world does not already hold (it holds +971501234567)
REPLY = "Not me, please try our sales team on 052 999 8888"


def _classify(label: str = "wrong_person") -> dict:
    return {"label": label, "confidence": 0.95}


def _run_reply(session, clock, w, text: str, label: str = "wrong_person") -> Message:
    msg, _ = receive(w, text)
    llm = llm_with({text: _classify(label)})
    qualify(session, clock, llm)
    (job,) = cm_jobs(session, msg.id)
    run_job(session, clock, job, llm)
    return msg


def _held(session, value: str = NEW) -> list[ContactPoint]:
    return list(session.scalars(select(ContactPoint).where(ContactPoint.value_normalized == value)))


# ---------------------------------------------------------------------------- numbers in a reply


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("try 050 123 4567", ["+971501234567"]),
        ("call +971 4 223 4567 or 0501234567", ["+97142234567", "+971501234567"]),
        ("اتصل على ٠٥٠١٢٣٤٥٦٧", ["+971501234567"]),
        ("050 123 4567 / 050-123-4567", ["+971501234567"]),
        ("sent on 2026-11-16, ref 12345", []),
        ("no numbers here", []),
    ],
)
def test_phone_numbers_in_a_reply_are_found_as_e164(text: str, expected: list[str]) -> None:
    assert sig.phones_in(text) == expected


def test_a_number_we_already_know_is_left_out() -> None:
    assert sig.phones_in("050 123 4567 and 052 999 8888", exclude=("0501234567",)) == [NEW]


def test_a_number_in_a_wrong_department_reply_is_kept_for_the_contact_finder(session, clock) -> None:
    w = make_world(session, clock)
    w.person.is_company_contact = True  # the reply came to the company's general line
    msg = _run_reply(session, clock, w, REPLY)

    (cp,) = _held(session)
    assert cp.person_id == w.person.id and cp.company_id == w.company.id
    # nothing is sent to it until it is verified
    assert cp.channel == "whatsapp" and cp.verification == "unverified"
    assert cp.source == f"person_published:reply:{msg.id}"
    keys = {j.idempotency_key for j in session.scalars(select(Job).where(Job.kind == "agent.contact_finder"))}
    assert f"agent.contact_finder:{w.cc.id}:reply_number:{msg.id}" in keys
    assert session.scalars(select(Event).where(Event.type == "conversation.reply_number_captured")).first()


def test_a_number_we_already_hold_is_not_added_twice(session, clock) -> None:
    w = make_world(session, clock)
    w.person.is_company_contact = True
    session.add(
        ContactPoint(
            person_id=w.person.id,
            company_id=w.company.id,
            channel="whatsapp",
            value_normalized=NEW,
            source="https://x.example",
            verification="verified",
        )
    )
    session.flush()
    _run_reply(session, clock, w, REPLY)
    held = _held(session)
    assert len(held) == 1 and held[0].verification == "verified"


def test_with_no_company_contact_to_hold_it_the_number_is_recorded_not_lost_silently(session, clock) -> None:
    w = make_world(session, clock)  # the replier is a named person; the company has no company-level contact
    _run_reply(session, clock, w, REPLY)
    assert _held(session) == []
    kind = "conversation.reply_number_not_attached"
    assert session.scalars(select(Event).where(Event.type == kind)).first()


def test_an_opt_out_is_never_turned_into_a_contact(session, clock) -> None:
    w = make_world(session, clock)
    w.person.is_company_contact = True
    _run_reply(session, clock, w, "STOP. Do not call 052 999 8888 again", label="opt_out")
    assert _held(session) == []


# ---------------------------------------------------------------------------- silent leads


def test_working_days_skip_the_weekend() -> None:
    mon, fri, next_mon = date(2026, 11, 16), date(2026, 11, 20), date(2026, 11, 23)
    assert working_days_between(mon, fri) == 4 and working_days_between(fri, next_mon) == 1
    assert working_days_between(mon, mon) == 0


def _sent(session, w, days_ago: int, *, channel: str = "whatsapp", count: int = 1) -> None:
    for i in range(count):
        m = session.get(Message, w.message.id) if i == 0 else None
        if m is None:
            m = Message(lead_id=w.lead.id, channel=channel, direction="out", status="sent", body="x")
            session.add(m)
        m.channel, m.status, m.direction = channel, "sent", "out"
        m.sent_at = w.clock.now() - timedelta(days=days_ago, minutes=i)
    session.flush()


def _monday() -> FrozenClock:
    return FrozenClock(datetime(2026, 11, 23, 8, 0, tzinfo=UTC))


def test_a_company_that_never_answered_is_listed_with_a_next_step(session) -> None:
    clock = _monday()
    w = make_world(session, clock)
    _sent(session, w, 8)  # sent Sunday 15 Nov: 6 working days of silence by Monday 23rd
    (r,) = silent_leads(session, w.campaign.id, clock=clock, working_days=5)
    assert r["channel"] == "whatsapp" and r["working_days_silent"] >= 5 and r["unanswered_messages"] == 1
    assert r["suggested_next_step"]


def test_a_company_contact_is_told_to_ask_for_the_right_person(session) -> None:
    clock = _monday()
    w = make_world(session, clock)
    w.person.is_company_contact = True
    _sent(session, w, 8)
    (r,) = silent_leads(session, w.campaign.id, clock=clock)
    assert r["person"] == "company contact" and "right person or number" in r["suggested_next_step"]


def test_a_company_that_replied_or_was_messaged_recently_is_not_listed(session) -> None:
    clock = _monday()
    w = make_world(session, clock)
    _sent(session, w, 1)  # too recent
    assert silent_leads(session, w.campaign.id, clock=clock) == []
    _sent(session, w, 8)
    session.add(Message(lead_id=w.lead.id, channel="whatsapp", direction="in", status="delivered", body="hi"))
    session.flush()
    assert silent_leads(session, w.campaign.id, clock=clock) == []  # they answered: not silent


def test_whatsapp_at_two_unanswered_says_so(session) -> None:
    clock = _monday()
    w = make_world(session, clock)
    _sent(session, w, 8, count=2)
    (r,) = silent_leads(session, w.campaign.id, clock=clock)
    assert r["unanswered_messages"] == 2 and "two-unanswered limit" in r["suggested_next_step"]


def test_the_campaigns_days_and_unanswered_limit_apply(session) -> None:
    """Campaign limits (owner, 12 Dec 2026): WhatsApp days all week count Saturday and Sunday as working
    days, and the campaign's own unanswered limit decides the step."""
    clock = _monday()
    w = make_world(session, clock)
    _sent(session, w, 8, count=2)  # Sunday 15 Nov
    (r,) = silent_leads(session, w.campaign.id, clock=clock)
    assert r["working_days_silent"] == 6 and "two-unanswered limit" in r["suggested_next_step"]
    w.campaign.options = {
        **(w.campaign.options or {}),
        "limits": {"hours": {"whatsapp": {"days": [0, 1, 2, 3, 4, 5, 6]}}, "whatsapp_max_unanswered": 3},
    }
    session.flush()
    (r,) = silent_leads(session, w.campaign.id, clock=clock)
    assert r["working_days_silent"] == 8  # Monday 16 to Monday 23, weekend included
    assert "unanswered limit" not in r["suggested_next_step"]  # 2 of 3: WhatsApp may still go once more


def test_the_record_carries_the_campaigns_hours_for_the_thread(session) -> None:
    """The live record carries the campaign's ``limits.hours.<channel>`` for the thread's channel, so the
    reply and follow-up times follow them (``timing.pack_of``); unset, it carries none (the pack's)."""
    from types import SimpleNamespace

    from paralax.agents.conversation_manager import timing as tm
    from paralax.agents.conversation_manager.record import load_record

    clock = _monday()
    w = make_world(session, clock)
    msg, _ = receive(w, "Thanks, send me more")
    ctx = SimpleNamespace(session=session, clock=clock, lead_id=None, defaults=None)
    rec = load_record(ctx, {"message_id": msg.id})
    assert rec["hours"] is None and tm.pack_of(rec).rules == tm.pack_for("AE").rules
    w.campaign.options = {**(w.campaign.options or {}), "limits": {"hours": {"whatsapp": {"days": [5, 6]}}}}
    session.flush()
    rec = load_record(ctx, {"message_id": msg.id})
    assert rec["hours"] == {"days": [5, 6]}
    assert tm.pack_of(rec).rules["reply_hours"]["weekdays"] == [5, 6]


# ---------------------------------------------------------------------------- the status report


def _classified(w, clock, **payload) -> Event:
    return Event(
        entity_type="lead",
        entity_id=w.lead.id,
        type="conversation.classified",
        actor_type="agent",
        actor_id="conversation_manager",
        campaign_id=w.campaign.id,
        payload=payload,
        occurred_at=clock.now(),
    )


def test_status_counts_labels_handovers_and_refusals(session, clock) -> None:
    w = make_world(session, clock)
    session.add_all(
        [
            _classified(w, clock, label="positive", counts_as_reply=True, response_working_minutes=6.0),
            _classified(w, clock, label="positive", counts_as_reply=True, response_working_minutes=12.0),
            _classified(w, clock, label="auto_reply", counts_as_reply=False),
            _classified(
                w,
                clock,
                label="objection",
                counts_as_reply=True,
                handover_reasons=["price"],
                response_working_minutes=30.0,
            ),
        ]
    )
    session.get(Lead, w.lead.id).state = "do_not_contact"
    session.flush()
    st = conversation_status(session, w.campaign.id)
    assert st["replies"] == 3 and st["auto_replies_excluded"] == 1
    assert st["labels"] == {"positive": 2, "auto_reply": 1, "objection": 1}
    assert st["handover_reasons"] == {"price": 1}
    assert st["median_response_working_minutes"] == 12.0 and st["response_target_met"] is True
    assert st["asked_not_to_be_contacted"] == 1 and st["handovers_open"] == 0
