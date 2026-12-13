"""WhatsApp bulk first messages: the send planner, new-number warm-up, send-failure health signals and the
dry run. All on the fake chat provider and a frozen clock.

Locked rules (guardrail marker): planned sends stay inside the recipient's allowed hours with at least the
minimum gaps; never more than headroom or the warm-up cap; no catch-up burst after downtime; week-1 caps
10/15; no new chats in the first 24 h after a (re)connect, in warm-up and full sending alike; no raise
proposals (owner, 12 Dec 2026: the account's new chats a day is the raise; already-approved raises still
apply); batch release never bypasses the gates; the dry run refuses real transports.
"""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.compliance import base as compliance_base
from paralax.compliance.uae import UAE_RULES, UAEPack
from paralax.db.models import (
    CampaignCompany,
    Company,
    ContactPoint,
    Decision,
    Event,
    Finding,
    Job,
    Lead,
    Message,
    MessageBatch,
    MessageClaim,
    Person,
    SendingAccount,
    User,
)
from paralax.orchestrator import account_health as ah
from paralax.orchestrator import chat_sends, send_planner, warmup
from paralax.orchestrator.errors import Permanent
from paralax.orchestrator.queue import enqueue
from paralax.orchestrator.scheduler import Scheduler
from paralax.orchestrator.worker import Worker
from tests.guardrails.builders import build_world

DUBAI = ZoneInfo("Asia/Dubai")
guardrail = pytest.mark.guardrail


@pytest.fixture
def wa(monkeypatch) -> FakeChatProvider:
    p = FakeChatProvider(channel="whatsapp")
    monkeypatch.setitem(chat_sends._CHAT_SENDERS, ("fake", "whatsapp"), p)
    return p


def _connected(account: SendingAccount, now: datetime, days_ago: float) -> None:
    at = (now - timedelta(days=days_ago)).isoformat()
    account.warmup_state = {"connected_at": at, "last_connected_at": at}


def _world(session, clock, *, days_ago: float = 2.0, volume: int = 25):
    w = build_world(session, clock, channel="whatsapp")
    w.account.provider_account_ref = "acc-wa"
    w.account.current_daily_volume = volume
    _connected(w.account, clock.now(), days_ago)
    # the builder's message becomes a new chat (no thread yet), like every other first touch here
    w.message.thread_id = None
    w.message.sending_account_id = None
    session.flush()
    session.delete(w.thread)
    session.flush()
    return w


def _add_target(w, i: int, *, country: str = "AE", phone: str | None = None) -> Message:
    s, now = w.session, w.now
    name = f"Dealer {chr(64 + i)} Motors"  # no digits in the message text (the evidence gate checks numbers)
    co = Company(name=f"{name} LLC", normalized_domain=f"dealer{i}.example", country=country)
    s.add(co)
    s.flush()
    cc = CampaignCompany(
        campaign_id=w.campaign.id,
        company_id=co.id,
        priority=2,
        in_approved_target_list=True,
        status="qualified",
    )
    person = Person(company_id=co.id, full_name="", is_company_contact=True)
    s.add_all([cc, person])
    s.flush()
    lead = Lead(campaign_id=w.campaign.id, person_id=person.id, campaign_company_id=cc.id, state="new")
    cp = ContactPoint(
        person_id=person.id,
        company_id=co.id,
        channel="whatsapp",
        value_normalized=phone or f"+97150{1000000 + i * 7919:07d}",
        source=f"https://dealer{i}.example/contact",
        verification="verified",
        verified_at=now - timedelta(days=1),
        publicly_listed=True,
    )
    s.add_all([lead, cp])
    s.flush()
    minutes = 50 + i
    claim = f"your team took {minutes} minutes to answer a WhatsApp enquiry"
    f = Finding(
        campaign_id=w.campaign.id,
        company_id=co.id,
        kind="measured",
        method="mystery_shop",
        metric_key="whatsapp_first_reply_minutes",
        value_num=minutes,
        unit="minutes",
        text=f"First human reply took {minutes} minutes",
        observed_at=now - timedelta(days=3),
        stale_after=now + timedelta(days=60),
        captured_by="proxy_researcher",
    )
    s.add(f)
    s.flush()
    m = Message(
        lead_id=lead.id,
        channel="whatsapp",
        direction="out",
        contact_point_id=cp.id,
        body=(
            f"Hi {name} team, we mystery-shopped {name} last week: {claim}. We can get that under 2 minutes. "
            "Want to see how you compare?\n\nRonit, Paralax\nReply STOP to opt out."
        ),
        language="en",
        batch_id=w.batch.id,
        is_first_touch=True,
        status="approved",
    )
    s.add(m)
    s.flush()
    s.add_all(
        [
            MessageClaim(message_id=m.id, claim_text=claim, about="prospect", finding_id=f.id),
            MessageClaim(message_id=m.id, claim_text="We can get that under 2 minutes", about="offer"),
        ]
    )
    s.flush()
    return m


def _targets(w, n: int) -> list[Message]:
    return [_add_target(w, i) for i in range(1, n + 1)]


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - send-gap jitter, not security


def _plan(w, seed: int = 1) -> send_planner.PlanResult:
    r = send_planner.plan_sends(w.session, w.clock, rng=_rng(seed))
    w.session.flush()
    return r


def _slots(session) -> list[tuple[datetime, Message]]:
    out = []
    for m in session.scalars(select(Message).where(Message.status == "scheduled")):
        p = (m.gate_results or {}).get(send_planner.PLAN_KEY) or {}
        out.append((datetime.fromisoformat(p["slot"]), m))
    return sorted(out, key=lambda x: x[0])


def _run_worker(factory, clock) -> None:
    import paralax.orchestrator.sends  # noqa: F401 - registers message.send

    worker = Worker(factory, worker_id="t", clock=clock, kinds=["message.send"])
    while worker.run_once():
        pass


def _sent(factory) -> list[Message]:
    with factory() as s:
        return list(
            s.scalars(
                select(Message)
                .where(Message.direction == "out", Message.status.in_(("sent", "delivered")))
                .order_by(Message.sent_at)
            )
        )


# ------------------------------------------------------------------------------------------ planner


@guardrail
def test_planner_spreads_sends_inside_allowed_hours_with_min_gaps(session, clock) -> None:
    w = _world(session, clock, days_ago=2)  # day 3: cap 10
    _targets(w, 7)  # + the builder's message = 8 first touches
    r = _plan(w)
    assert r.planned == 8
    slots = _slots(session)
    pack = compliance_base.get_pack("AE")
    for t, _m in slots:
        local = t.astimezone(DUBAI)
        assert pack.allowed_now(t)
        assert 16 <= local.hour < 18  # 12:00 Dubai now: only the 16:00-18:00 window (CO-006) is left today
    gaps = [(b[0] - a[0]).total_seconds() for a, b in zip(slots, slots[1:], strict=False)]
    assert min(gaps) >= 180  # new chats: at least 3 minutes apart
    assert len({round(g) for g in gaps}) == len(gaps)  # never a fixed interval
    # every planned message has a queued send job at its slot; nothing is sent by planning itself
    jobs = list(session.scalars(select(Job).where(Job.kind == "message.send", Job.status == "queued")))
    assert len(jobs) == 8
    assert {j.run_after.replace(tzinfo=UTC) for j in jobs} == {t for t, _ in slots}
    assert not session.scalars(select(Message).where(Message.status == "sent")).all()


def test_planner_is_deterministic_with_a_seed(session, clock) -> None:
    w = _world(session, clock)
    _targets(w, 5)
    _plan(w, seed=42)
    first = [t for t, _ in _slots(session)]
    for _t, m in _slots(session):  # undo and plan again with the same seed
        m.status = "approved"
        m.gate_results = {}
    for j in session.scalars(select(Job)):
        session.delete(j)
    session.flush()
    _plan(w, seed=42)
    assert [t for t, _ in _slots(session)] == first


@guardrail
def test_planner_is_idempotent(session, clock) -> None:
    w = _world(session, clock)
    _targets(w, 5)
    assert _plan(w).planned == 6
    jobs = session.scalars(select(Job)).all()
    assert _plan(w, seed=2).planned == 0  # rerun: nothing queued twice
    assert len(session.scalars(select(Job)).all()) == len(jobs)


@guardrail
@pytest.mark.parametrize(("days_ago", "cap"), [(0.5 + 1, 10), (3.5, 15)])
def test_planner_never_exceeds_the_warmup_cap(session, clock, days_ago, cap) -> None:
    w = _world(session, clock, days_ago=days_ago)
    _targets(w, 24)
    r = _plan(w)
    assert r.planned == cap
    assert r.waiting.get("no capacity left today (daily volume or warm-up cap)") == 25 - cap
    _plan(w)  # a later run the same day adds nothing
    assert len(_slots(session)) == cap


@guardrail
def test_planner_never_exceeds_headroom(session, clock) -> None:
    w = _world(session, clock, days_ago=5, volume=6)
    w.add_sent(sent_at=clock.now() - timedelta(hours=1), is_first_touch=False)  # 1 of 6 already used today
    _targets(w, 10)
    assert _plan(w).planned == 5


@guardrail
def test_recipient_time_zone_is_respected(session, clock, monkeypatch) -> None:
    rules = {**UAE_RULES, "country": "GB", "timezone": "Europe/London"}
    gb = UAEPack(rules)
    gb.country = "GB"
    monkeypatch.setitem(compliance_base._REGISTRY, "GB", gb)
    compliance_base.get_pack("AE")  # make sure the built-ins are loaded too
    w = _world(session, clock)
    w.message.status = "draft"  # only the GB recipients in this test
    w.campaign.send_windows = {"whatsapp": [{"days": ["mon", "tue", "wed", "thu", "fri"], "from": "09:00",
                                             "to": "18:00"}]}  # fmt: skip
    clock.set(datetime(2026, 11, 9, 5, 0, tzinfo=UTC))  # 05:00 London, 09:00 Dubai
    for i in range(1, 4):
        _add_target(w, i, country="GB", phone=f"+4477009001{i:02d}")
    assert _plan(w).planned == 3
    for t, _m in _slots(session):
        local = t.astimezone(ZoneInfo("Europe/London"))
        assert 9 <= local.hour < 18, local  # London hours, not Dubai's (09:00 Dubai = 05:00 London)


@guardrail
def test_no_catch_up_burst_after_downtime(session, factory, clock, wa) -> None:
    w = _world(session, clock, days_ago=5)  # day 6: cap 15
    _targets(w, 9)
    assert _plan(w).planned == 10
    session.commit()
    # the worker was down from before 16:00 until 17:30 Dubai: most slots were missed
    clock.set(datetime(2026, 11, 9, 13, 30, tzinfo=UTC))
    _run_worker(factory, clock)
    assert len(_sent(factory)) <= 1  # at most one send at the moment the worker comes back
    with factory() as s:
        missed = s.scalars(select(Event).where(Event.type == "message.slot_missed")).all()
        assert missed  # the missed ones went back to the planner
    # replanned from 17:30 in the rest of the window, paced again; play the rest of the day
    end = datetime(2026, 11, 9, 14, 0, tzinfo=UTC)  # 18:00 Dubai
    rng = _rng(3)
    while clock.now() < end:
        with factory() as s:
            send_planner.plan_sends(s, clock, rng=rng)
            s.commit()
        _run_worker(factory, clock)
        clock.advance(seconds=30)
    sent = _sent(factory)
    assert len(sent) >= 3
    times = [m.sent_at.replace(tzinfo=UTC) for m in sent]
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:], strict=False)]
    assert min(gaps) >= 180, gaps  # never a burst
    assert all(16 <= t.astimezone(DUBAI).hour < 18 for t in times)


def test_follow_ups_use_the_smaller_pacing_and_are_not_new_chats(session, clock) -> None:
    w = _world(session, clock, days_ago=0.0 + 10, volume=25)
    w.account.warmup_state = {"connected_at": (clock.now() - timedelta(days=10)).isoformat()}
    w.message.is_first_touch = False
    w.message.sequence_step = 1
    for i in range(1, 4):
        m = _add_target(w, i)
        m.is_first_touch = False
        m.sequence_step = 1
    session.flush()
    _plan(w)
    slots = _slots(session)
    assert len(slots) == 4 and not any((m.gate_results["send_plan"]["new_chat"]) for _, m in slots)
    gaps = [(b[0] - a[0]).total_seconds() for a, b in zip(slots, slots[1:], strict=False)]
    assert min(gaps) >= 20


def test_scheduler_tick_plans_sends(session, factory, clock) -> None:
    w = _world(session, clock)
    _targets(w, 2)
    session.commit()
    from paralax.core.config import get_settings

    summary = Scheduler(factory, clock, settings=get_settings(), holder_id="s:1", rng=_rng(1)).tick()
    assert summary["planned"] == 3


# ------------------------------------------------------------------------------------------ warm-up


@guardrail
@pytest.mark.parametrize(
    ("days_ago", "cap", "stage"),
    [
        (1.2, 10, "Week 1: warming up (day 2)"),
        (2.9, 10, "Week 1: warming up (day 3)"),
        (3.1, 15, "Week 1: warming up (day 4)"),
        (6.9, 15, "Week 1: warming up (day 7)"),
        (8.0, 15, "Warm-up done: holding at 15 a day"),
    ],
)
def test_week1_caps_are_10_then_15(session, clock, days_ago, cap, stage) -> None:
    w = _world(session, clock, days_ago=days_ago)
    st = warmup.warmup_stage(session, w.account, clock.now())
    assert (st.new_chat_cap, st.stage) == (cap, stage)
    assert st.age_days == int(days_ago) + 1 and st.next_step


@guardrail
def test_no_new_chats_in_the_first_24h_after_a_connect(session, clock) -> None:
    w = _world(session, clock)
    w.account.warmup_state = {}
    warmup.record_connected(session, w.account, clock=clock)
    assert w.account.current_daily_volume == 15  # first connect: lowered to the week-1 top step, never raised
    st = warmup.warmup_stage(session, w.account, clock.now())
    assert st.new_chat_cap == 0 and "24 h" in st.stage
    w.message.sending_account_id = w.account.id
    session.flush()
    rep = w.run()
    assert "health:warmup_wait_after_connect" in rep.reasons("health")
    _targets(w, 3)
    assert _plan(w).planned == 0  # nothing planned for a just-connected number

    # a follow-up in an existing chat is not a new chat: the warm-up does not stop it
    w.message.is_first_touch = False
    w.message.sequence_step = 1
    w.add_sent(is_first_touch=True, sent_at=clock.now() - timedelta(days=3))
    session.flush()
    assert not [r for r in w.run().reasons() if r.startswith("health:warmup")]

    clock.advance(hours=24, minutes=1)
    w.message.is_first_touch = True
    session.flush()
    assert not [r for r in w.run().reasons() if r.startswith("health:warmup")]

    # a RE-connect of an older number starts another 24 h wait
    clock.advance(days=10)
    warmup.record_connected(session, w.account, clock=clock)
    assert "health:warmup_wait_after_connect" in w.run().reasons("health")
    assert warmup.age_days(w.account, clock.now()) == 12  # the age still counts from the first connect


@guardrail
def test_waha_connect_event_also_starts_the_24h_wait(session, clock) -> None:
    w = _world(session, clock)
    w.account.warmup_state = {}
    w.account.health = {"connected_at": clock.now().isoformat()}  # what the WAHA connect flow writes
    session.flush()
    assert warmup.warmup_stage(session, w.account, clock.now()).new_chat_cap == 0


@guardrail
def test_warmup_cap_enforced_at_send_time(session, clock) -> None:
    w = _world(session, clock, days_ago=1.5)  # cap 10
    w.message.sending_account_id = w.account.id
    for _ in range(10):
        w.add_sent(is_first_touch=True, lead=w.other_lead, sent_at=clock.now() - timedelta(minutes=30))
    rep = w.run()
    assert "health:warmup_new_chat_cap" in rep.reasons("health")
    # and the pool never hands this account out for a new chat
    from paralax.orchestrator.pools import choose_account, headroom

    assert headroom(session, w.account, clock.now()) > 0
    assert headroom(session, w.account, clock.now(), new_chat=True) == 0
    assert (
        choose_account(session, channel="whatsapp", lead_id=w.lead.id, now=clock.now(), new_chat=True) is None
    )


@guardrail
def test_no_warmup_raise_proposal_an_approved_raise_still_applies(session, clock) -> None:
    """Owner, 12 Dec 2026: the campaign/account value is the raise. After week 1 nothing is proposed and the
    number holds at the last step; a raise the owner already approved still applies."""
    w = _world(session, clock, days_ago=9, volume=15)
    assert warmup.review_warmups(session, clock) == 0
    assert warmup.maybe_propose_warmup_raise(session, w.account, clock=clock) is None
    assert ah.maybe_propose_raise(session, w.account, clock=clock) is None
    assert session.scalars(select(Decision)).all() == []
    assert w.account.current_daily_volume == 15  # nothing changes on its own
    st = warmup.warmup_stage(session, w.account, clock.now())
    assert (st.stage, st.new_chat_cap) == ("Warm-up done: holding at 15 a day", 15)
    assert "proposed" not in st.next_step

    d = Decision(
        agent="channel_operator",
        default_key="volume.raise",
        proposed_value={"daily_volume": 20, "from": 15},
        scope_type="global",
        scope_ref={"sending_account_id": w.account.id},
        default_value={"daily_volume": 15},
        reasoning="approved before 12 Dec 2026",
        status="approved",
    )
    session.add(d)
    session.flush()
    ah.apply_approved_raises(session, w.account, clock=clock)
    st = warmup.warmup_stage(session, w.account, clock.now())
    assert (st.stage, st.new_chat_cap) == ("Established", 20)


def _limits(account: SendingAccount, **values) -> None:
    account.config = {**(account.config or {}), "limits": values}


@guardrail
def test_full_mode_number_has_no_ramp_but_keeps_the_reconnect_wait(session, clock) -> None:
    w = _world(session, clock, days_ago=2, volume=80)  # week 1: the ramp would say 10
    _limits(w.account, mode="full", whatsapp_new_chats_per_day=60)
    st = warmup.warmup_stage(session, w.account, clock.now())
    assert st.new_chat_cap == 60  # no step, no hold, no 50 ceiling
    assert warmup.new_chats_left(session, w.account, clock.now()) == 60
    from paralax.orchestrator.pools import headroom

    assert headroom(session, w.account, clock.now(), new_chat=True) == 60
    w.message.sending_account_id = w.account.id
    session.flush()
    assert not [r for r in w.run().reasons() if r.startswith("health:warmup")]

    # reconnected 2 h ago: the 24 h wait stays in full sending
    st_ = dict(w.account.warmup_state)
    st_["last_connected_at"] = (clock.now() - timedelta(hours=2)).isoformat()
    w.account.warmup_state = st_
    session.flush()
    assert warmup.gate_reasons(session, w.account, w.message, clock.now()) == [
        "health:warmup_wait_after_connect"
    ]
    assert warmup.new_chats_left(session, w.account, clock.now()) == 0
    assert "health:warmup_wait_after_connect" in w.run().reasons("health")


@guardrail
def test_full_mode_without_a_new_chats_figure_uses_the_daily_volume(session, clock) -> None:
    w = _world(session, clock, days_ago=2, volume=80)
    _limits(w.account, mode="full")
    assert warmup.warmup_stage(session, w.account, clock.now()).new_chat_cap == 80


@guardrail
def test_full_mode_new_chats_are_not_capped_by_the_old_daily_volume(session, clock) -> None:
    """Final review, Important 1: in full sending the owner's new chats a day is not silently held to the
    number's daily volume (15) when the owner set no actions a day; unset = today's numbers exactly."""
    from paralax.orchestrator.linkedin_budget import daily_cap
    from paralax.orchestrator.pools import headroom

    w = _world(session, clock, days_ago=12, volume=15)
    # unset: today's numbers exactly (after week 1 the warm-up holds at 15, the daily volume is 15)
    assert daily_cap(w.account, clock.now()) == 15
    assert headroom(session, w.account, clock.now(), new_chat=True) == 15
    _limits(w.account, mode="full", whatsapp_new_chats_per_day=40)
    session.flush()
    assert daily_cap(w.account, clock.now()) == 40
    assert headroom(session, w.account, clock.now(), new_chat=True) == 40
    _targets(w, 44)  # + the builder's message = 45 first touches
    _set_limits(w.campaign, {"hours": {"whatsapp": ALL_WEEK_9_TO_8}})
    session.flush()
    assert _plan(w).planned == 40
    # the owner's own actions a day still wins when set
    _limits(w.account, mode="full", whatsapp_new_chats_per_day=40, daily_actions=25)
    session.flush()
    assert daily_cap(w.account, clock.now()) == 25


@guardrail
def test_prewarmed_number_with_no_limits_keeps_the_50_ceiling(session, clock) -> None:
    w = _world(session, clock, days_ago=2, volume=80)
    w.account.prewarmed = True
    assert warmup.warmup_stage(session, w.account, clock.now()).new_chat_cap == 50  # unset = today


@guardrail
def test_warmup_mode_new_chats_figure_is_the_raise_after_week1(session, clock) -> None:
    w = _world(session, clock, days_ago=2, volume=80)
    _limits(w.account, whatsapp_new_chats_per_day=30)
    assert warmup.warmup_stage(session, w.account, clock.now()).new_chat_cap == 10  # week 1 still ramps
    _limits(w.account, whatsapp_new_chats_per_day=5)
    assert warmup.warmup_stage(session, w.account, clock.now()).new_chat_cap == 5  # lower than the step
    _connected(w.account, clock.now(), 9)  # past week 1
    _limits(w.account, mode="warmup", whatsapp_new_chats_per_day=30)
    assert warmup.warmup_stage(session, w.account, clock.now()).new_chat_cap == 30  # no hold, no proposal
    _limits(w.account, mode="warmup", whatsapp_new_chats_per_day=70)
    assert warmup.warmup_stage(session, w.account, clock.now()).new_chat_cap == 50  # warm-up keeps 50


@guardrail
def test_no_raise_proposal_during_week1(session, clock) -> None:
    _world(session, clock, days_ago=5, volume=15)
    assert warmup.review_warmups(session, clock) == 0


# ------------------------------------------------------------------------------------------ failures


def _send_one(session, factory, clock, w) -> Message:
    import paralax.orchestrator.sends  # noqa: F401

    w.message.sending_account_id = w.account.id
    enqueue(session, kind="message.send", payload={"message_id": w.message.id},
            idempotency_key=f"send:{uuid.uuid4().hex}", lead_id=w.lead.id, clock=clock)  # fmt: skip
    session.commit()
    _run_worker(factory, clock)
    with factory() as s:
        return s.get_one(Message, w.message.id)


def _signals(factory, account_id: str) -> list[str]:
    with factory() as s:
        return [
            e.payload["kind"]
            for e in s.scalars(
                select(Event).where(Event.type == ah.SIGNAL_EVENT, Event.entity_id == account_id)
            )
        ]


@guardrail
def test_whatsapp_blocked_send_records_a_health_signal(session, factory, clock, wa) -> None:
    w = _world(session, clock)
    wa.fail_next = Permanent("recipient has blocked this number")
    msg = _send_one(session, factory, clock, w)
    assert msg.status == "failed"
    assert _signals(factory, w.account.id) == ["block"]


@guardrail
def test_repeated_undeliverable_sends_record_one_warning(session, factory, clock) -> None:
    w = _world(session, clock)
    for _ in range(3):
        kind = send_planner.record_send_failure(
            session, w.account, w.message, Permanent("message undeliverable"), clock=clock
        )
    assert kind == "warning"
    assert send_planner.record_send_failure(
        session, w.account, w.message, Permanent("message undeliverable"), clock=clock
    ) is None  # fmt: skip
    session.commit()
    assert _signals(factory, w.account.id) == ["warning"]
    # an unrelated error (bad number format) is not a health signal
    assert send_planner.classify_failure(Permanent("not a valid phone number")) is None


# ------------------------------------------------------------------------------------------ batch release


@guardrail
def test_batch_release_goes_through_the_planner_and_every_gate(session, factory, clock, wa) -> None:
    from paralax.domain.suppression import suppress
    from paralax.orchestrator.queue import set_waiting
    from paralax.services.batches import request_sample_approval
    from paralax.services.campaigns import decide_approval

    w = _world(session, clock, days_ago=5)
    w.batch.status = "drafting"
    msgs = [w.message, *_targets(w, 5)]
    for m in msgs:
        m.status = "checked"
    blocked = msgs[2]
    phone = session.get(ContactPoint, blocked.contact_point_id).value_normalized
    suppress(session, type="phone", value=phone, reason="manual", clock=clock)
    approval = request_sample_approval(session, w.batch, requested_by="t", clock=clock)
    for m in msgs:
        j = enqueue(session, kind="message.send", payload={"message_id": m.id},
                    idempotency_key=f"message.send:{m.id}", lead_id=m.lead_id, clock=clock)  # fmt: skip
        set_waiting(session, j, f"approval:{approval.id}")
    owner = User(name="Owner", email="o@x.test", password_hash="-", role="admin")  # noqa: S106
    session.add(owner)
    session.flush()
    decide_approval(session, approval.id, user=owner, decision="approved", clock=clock)
    session.flush()
    assert session.get(MessageBatch, w.batch.id).status == "released"
    # released, but NOT all queued at once: handed to the planner
    jobs = list(session.scalars(select(Job).where(Job.kind == "message.send")))
    assert all(j.status == "waiting" and j.waiting_for == f"plan:{w.batch.id}" for j in jobs)

    assert _plan(w).planned == 6
    jobs = list(session.scalars(select(Job).where(Job.kind == "message.send")))
    assert all(j.status == "queued" and j.payload.get("planned") for j in jobs)  # the parked jobs, reused
    assert len(jobs) == 6
    session.commit()

    end = datetime(2026, 11, 9, 14, 0, tzinfo=UTC)
    while clock.now() < end:
        _run_worker(factory, clock)
        clock.advance(seconds=60)
    with factory() as s:
        b = s.get_one(Message, blocked.id)
        assert b.status == "blocked"
        assert "dnc:suppressed:phone:manual" in [x["reason"] for x in b.gate_results["blocks"]]
        others = [s.get_one(Message, m.id) for m in msgs if m.id != blocked.id]
        assert all(m.status == "sent" for m in others), [(m.status, m.gate_results) for m in others]
        assert all(m.gate_results["checked"] for m in others)  # every one went through the gates
    assert len(wa.calls) == 5  # the suppressed recipient never reached the provider


# ------------------------------------------------------------------------------------------ dry run


@guardrail
def test_dry_run_refuses_real_transports(session, factory, clock, engine) -> None:
    from paralax.orchestrator.whatsapp_dry_run import DryRunRefused, check_transports, run

    w = _world(session, clock)
    check_transports(session)  # all fake: fine
    w.account.provider = "waha"
    session.commit()
    with pytest.raises(DryRunRefused, match="real one"):
        check_transports(session)
    url = str(engine.url)
    with pytest.raises(DryRunRefused):
        run(url)
    with factory() as s:
        assert not s.scalars(select(Message).where(Message.status == "sent")).all()


def test_dry_run_report(monkeypatch) -> None:  # noqa: PLR0915
    from paralax.orchestrator.whatsapp_dry_run import run

    before = chat_sends._CHAT_SENDERS.get(("fake", "whatsapp"))
    report = run(seed=7, hours=10)
    assert chat_sends._CHAT_SENDERS.get(("fake", "whatsapp")) is before  # restored afterwards
    assert "Nothing was sent to a real number" in report
    assert "new chats sent, cap 10 today" in report and "new chats sent, cap 15 today" in report
    assert "dnc:suppressed:phone:manual" in report
    assert "compliance:no_pack:SA" in report
    assert "STOP" in report and "Do-not-contact" in report and "positive" in report and "question" in report
    # weekend: Saturday replies processed at once, drafts sent Monday morning, oldest first
    weekend = report.split("Weekend: no messages of any kind on Saturday or Sunday", 1)[1]
    assert "Sat 21 Nov 10:12:00 Dubai" in weekend and "Processed at once (Sat 21 Nov" in weekend
    assert "STOP handled at intake at once" in weekend
    order = weekend.split("Monday morning send order", 1)[1].strip().splitlines()[1:]
    sent = [ln for ln in order if ln.strip().startswith("Mon 23 Nov")]
    assert len(sent) == 3
    assert all(" 09:" in ln for ln in sent)
    written = [ln.split("written ", 1)[1][:22] for ln in sent]
    assert written[0].startswith("Sat 21 Nov 10:12") and written[-1].startswith("Sun 22 Nov 16:40")
    assert "Sat" not in "".join(ln.split("answers")[0] for ln in sent)  # nothing went out on the weekend


def test_no_planned_sends_on_the_weekend_and_friday_mornings_only() -> None:
    """Owner decision G6 (10 Nov): no sends Saturday/Sunday; Friday only before 11:30 (recipient's time)."""
    from datetime import UTC, datetime

    from paralax.compliance.uae import UAEPack
    from paralax.orchestrator.send_planner import allowed_predicate, windows_for

    # a campaign window that would allow every day all day: the weekend rule still wins
    every_day = [
        {
            "days": set(range(7)),
            "from": __import__("datetime").time(9, 0),
            "to": __import__("datetime").time(18, 0),
        }
    ]
    ok = allowed_predicate(UAEPack(), every_day, [])
    dubai = lambda d, h, m: datetime(2026, 11, d, h - 4, m, tzinfo=UTC)  # noqa: E731
    assert ok(dubai(19, 10, 0))  # Thursday 10:00
    assert ok(dubai(20, 10, 0)) and ok(dubai(20, 11, 29))  # Friday morning
    assert not ok(dubai(20, 11, 30)) and not ok(dubai(20, 16, 0))  # Friday from 11:30
    assert not ok(dubai(21, 10, 0)) and not ok(dubai(22, 10, 0))  # Saturday, Sunday
    win, _ = windows_for(None, "whatsapp")
    fri = [w for w in win if 4 in w["days"]]
    assert fri and all(w["to"] <= __import__("datetime").time(11, 30) for w in fri)


# ------------------------------------------------------------------------------- owner decisions 10 Nov:
# weekends (no message of any kind), weekend replies on Monday oldest first, per-recipient WhatsApp cap


def _reply_world(session, clock, wa):
    """A WhatsApp world where both leads already have OUR chat (seeded on the fake provider)."""
    w = build_world(session, clock, channel="whatsapp")
    w.account.provider_account_ref = "acc-wa"
    w.account.warmup_state = {"connected_at": (clock.now() - timedelta(days=30)).isoformat()}
    from paralax.db.models import Thread

    other_thread = Thread(
        lead_id=w.other_lead.id,
        channel="whatsapp",
        sending_account_id=w.account.id,
        provider_thread_id="chat-o",
    )
    session.add(other_thread)
    session.flush()
    w.thread.provider_thread_id = "chat-w"
    wa.seed_chat("acc-wa", "971501234567@s.whatsapp.net", chat_id="chat-w")
    wa.seed_chat("acc-wa", "971502222222@s.whatsapp.net", chat_id="chat-o")
    w.other_cp.source = "https://zenithautos.ae/contact"
    w.message.status = "draft"  # the builder's first touch is not part of these tests
    session.flush()
    return w, other_thread


def _inbound(w, lead, thread, at: datetime) -> Message:
    m = Message(
        lead_id=lead.id,
        channel="whatsapp",
        direction="in",
        sending_account_id=w.account.id,
        thread_id=thread.id,
        body="Hello, tell me more",
        status="delivered",
        received_at=at,
    )
    w.session.add(m)
    w.session.flush()
    return m


def _reply_draft(w, lead, cp, thread, inbound: Message, run_after: datetime, name: str = "Feras") -> Message:
    m = Message(
        lead_id=lead.id,
        sequence_step=1,
        channel="whatsapp",
        direction="out",
        sending_account_id=w.account.id,
        contact_point_id=cp.id,
        thread_id=thread.id,
        body=f"Hi {name}, thanks for writing back. Ronit from Paralax will reply personally.\n"
        "Reply STOP to opt out.",
        language="en",
        status="approved",
        is_first_touch=False,
    )
    m.gate_results = {"is_reply": True, "conversation_manager": {"in_reply_to": inbound.id}}
    w.session.add(m)
    w.session.flush()
    key = f"message.send:{m.id}"
    enqueue(w.session, kind="message.send", payload={"message_id": m.id}, idempotency_key=key,
            run_after=run_after, lead_id=lead.id, clock=w.clock)  # fmt: skip
    return m


def _dubai(day: int, hh: int, mm: int = 0) -> datetime:
    return datetime(2026, 11, day, hh, mm, tzinfo=DUBAI).astimezone(UTC)


@guardrail
def test_no_reply_goes_out_on_a_weekend(session, factory, clock, wa) -> None:
    w, _ = _reply_world(session, clock, wa)
    inbound = _inbound(w, w.lead, w.thread, _dubai(14, 10))  # Saturday 10:00
    clock.set(_dubai(14, 10, 5))
    m = _reply_draft(w, w.lead, w.cp, w.thread, inbound, run_after=clock.now())
    session.commit()
    _run_worker(factory, clock)
    with factory() as s:
        msg = s.get_one(Message, m.id)
        assert msg.status == "scheduled", msg.gate_results  # held, not sent
        later = s.scalars(
            select(Job).where(Job.kind == "message.send", Job.status == "queued", Job.lead_id == w.lead.id)
        ).one()
        at = later.run_after.replace(tzinfo=UTC)
        assert _dubai(16, 9) <= at < _dubai(16, 9, 15)  # Monday morning, from 09:00
    assert wa.calls == []


@guardrail
def test_weekend_replies_go_out_monday_oldest_first_and_paced(session, factory, clock, wa) -> None:
    w, other_thread = _reply_world(session, clock, wa)
    older = _inbound(w, w.other_lead, other_thread, _dubai(14, 10))  # Saturday 10:00
    newer = _inbound(w, w.lead, w.thread, _dubai(15, 15))  # Sunday 15:00
    # the newer one's draft happens to be due first (random human-pace delay)
    a = _reply_draft(w, w.other_lead, w.other_cp, other_thread, older, _dubai(16, 9, 2), name="Omar")
    b = _reply_draft(w, w.lead, w.cp, w.thread, newer, run_after=_dubai(16, 9, 1))
    session.commit()
    clock.set(_dubai(16, 9, 0))
    while clock.now() < _dubai(16, 9, 30):
        _run_worker(factory, clock)
        clock.advance(seconds=15)
    with factory() as s:
        ma, mb = s.get_one(Message, a.id), s.get_one(Message, b.id)
        assert ma.status == "sent" and mb.status == "sent", (ma.gate_results, mb.gate_results)
        ta, tb = ma.sent_at.replace(tzinfo=UTC), mb.sent_at.replace(tzinfo=UTC)
    assert ta < tb  # the person who wrote first is answered first
    assert (tb - ta).total_seconds() >= 60  # paced per number (follow-up gap), no burst
    assert ta >= _dubai(16, 9)


def _sent_to(w, cp, at: datetime, *, is_reply: bool = False, lead=None) -> Message:
    m = w.add_sent(lead=lead or w.lead, sent_at=at)
    m.contact_point_id = cp.id
    if is_reply:
        m.gate_results = {"is_reply": True}
    w.session.flush()
    return m


@guardrail
def test_whatsapp_recipient_daily_cap(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    w.message.is_first_touch = False
    w.message.sequence_step = 1
    _sent_to(w, w.cp, clock.now() - timedelta(hours=2))  # earlier today (Dubai), same number
    rep = w.run()
    assert "compliance:whatsapp_recipient_daily_cap" in rep.reasons("compliance")
    assert "compliance:whatsapp_recipient_weekly_cap" not in rep.reasons("compliance")


@guardrail
def test_whatsapp_recipient_weekly_cap_counts_any_lead(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    # the same number reached twice in the last 7 days, once through another lead (another campaign/person)
    other_lead = w.other_lead
    _sent_to(w, w.cp, clock.now() - timedelta(days=2))
    _sent_to(w, w.cp, clock.now() - timedelta(days=5), lead=other_lead)
    rep = w.run()
    assert "compliance:whatsapp_recipient_weekly_cap" in rep.reasons("compliance")
    assert "compliance:whatsapp_recipient_daily_cap" not in rep.reasons("compliance")
    # older than a rolling week no longer counts
    clock.advance(days=3)
    assert "compliance:whatsapp_recipient_weekly_cap" not in w.run().reasons("compliance")


@guardrail
def test_replies_are_not_counted_or_capped(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    # two replies already sent today to the same number don't count toward the cap
    _sent_to(w, w.cp, clock.now() - timedelta(hours=1), is_reply=True)
    _sent_to(w, w.cp, clock.now() - timedelta(hours=2), is_reply=True)
    caps = ("compliance:whatsapp_recipient_daily_cap", "compliance:whatsapp_recipient_weekly_cap")
    assert not set(caps) & set(w.run().reasons("compliance"))
    # and a reply to someone who wrote to us is never capped, even after two first-touch/follow-up sends
    _sent_to(w, w.cp, clock.now() - timedelta(hours=3))
    _sent_to(w, w.cp, clock.now() - timedelta(days=2))
    assert set(caps) <= set(w.run().reasons("compliance"))
    _inbound(w, w.lead, w.thread, clock.now() - timedelta(minutes=30))
    w.message.is_first_touch = False
    w.message.gate_results = {"is_reply": True}
    session.flush()
    assert not set(caps) & set(w.run().reasons("compliance"))


# --------------------------------------------------------------------------- campaign limits (12 Dec 2026)
# Owner, 12 Dec 2026 (docs/superpowers/specs/2026-12-12-campaign-limits-design.md): a campaign's own days and
# hours replace the pack hours AND the CO-006 windows for that channel; its gaps replace the planner's pacing,
# never below the account's minimum gap. Unset = today's behaviour.


def _set_limits(campaign, limits: dict) -> None:
    campaign.options = {**(campaign.options or {}), "limits": limits}


ALL_WEEK_9_TO_8 = {"days": [0, 1, 2, 3, 4, 5, 6], "first": ["09:00", "20:00"]}


@guardrail
def test_campaign_hours_replace_co006_windows(session, clock) -> None:
    w = _world(session, clock)
    tue_1300 = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)  # Tuesday 13:00 Dubai: between CO-006's two windows
    pack = compliance_base.get_pack("AE")
    assert not send_planner.campaign_predicate(pack, w.campaign, "whatsapp")(tue_1300)  # unset: CO-006
    _set_limits(w.campaign, {"hours": {"whatsapp": ALL_WEEK_9_TO_8}})
    session.flush()
    ok = send_planner.campaign_predicate(pack, w.campaign, "whatsapp")
    assert ok(tue_1300)
    assert ok(datetime(2026, 11, 14, 15, 30, tzinfo=UTC))  # Saturday 19:30: the campaign chose weekends
    assert not ok(datetime(2026, 11, 10, 16, 0, tzinfo=UTC))  # Tuesday 20:00: its own end
    assert not ok(datetime(2026, 11, 10, 4, 30, tzinfo=UTC))  # Tuesday 08:30: before its start
    # the legal floor holds whatever is stored (a hand-edited 07:00-23:00 is clamped to 08:00-21:00)
    _set_limits(w.campaign, {"hours": {"whatsapp": {"days": [1], "first": ["07:00", "23:00"]}}})
    session.flush()
    ok = send_planner.campaign_predicate(pack, w.campaign, "whatsapp")
    assert ok(datetime(2026, 11, 10, 4, 0, tzinfo=UTC)) and ok(datetime(2026, 11, 10, 16, 59, tzinfo=UTC))
    assert not ok(datetime(2026, 11, 10, 3, 59, tzinfo=UTC))
    assert not ok(datetime(2026, 11, 10, 17, 0, tzinfo=UTC))
    # the planner itself: Monday 12:00 Dubai, campaign hours 09:00-20:00 -> slots before 16:00 too
    _set_limits(w.campaign, {"hours": {"whatsapp": ALL_WEEK_9_TO_8}})
    session.flush()
    _targets(w, 7)
    assert _plan(w).planned == 8
    local_hours = [t.astimezone(DUBAI).hour for t, _m in _slots(session)]
    assert any(12 <= h < 16 for h in local_hours), local_hours
    assert all(12 <= h < 20 for h in local_hours), local_hours


@guardrail
@pytest.mark.parametrize("account_min_gap", [None, 75])
def test_campaign_gaps(session, clock, account_min_gap) -> None:
    w = _world(session, clock)
    _set_limits(w.campaign, {"hours": {"whatsapp": ALL_WEEK_9_TO_8}, "gaps": {"whatsapp": [60, 90]}})
    if account_min_gap is not None:
        w.account.config = {**(w.account.config or {}), "limits": {"min_gap_seconds": account_min_gap}}
    session.flush()
    _targets(w, 1)  # + the builder's message = 2 new chats
    assert _plan(w).planned == 2
    (t1, m1), (t2, m2) = _slots(session)
    gap = (t2 - t1).total_seconds()
    floor = max(60, account_min_gap or 0)
    assert floor <= gap <= 90 + 60, gap  # the campaign's range; a pushed slot gets at most a minute extra
    if account_min_gap is None:
        assert gap <= 90
    # at send time the same gaps apply: the second slot is not held back to the old 3-minute pacing
    m1.status, m1.sent_at, m1.sending_account_id = "sent", t1, w.account.id
    session.flush()
    payload = {"message_id": m2.id, "slot": t2.isoformat()}
    assert send_planner.before_send(session, m2, payload, t2, rng=_rng(1)) is None
    early = t1 + timedelta(seconds=floor - 5)
    held = send_planner.before_send(session, m2, {"message_id": m2.id}, early, rng=_rng(1))
    assert held is not None and held.action == "wait"


@guardrail
def test_a_message_held_for_hours_is_retried_in_the_campaigns_hours(session, clock) -> None:
    """sends._next_allowed (a send the gate held for hours) follows the campaign's own days and hours when it
    sets them, so it isn't pushed to the pack's next window; unset = the pack's hours, as before."""
    from paralax.orchestrator.sends import _campaign_hours, _next_allowed

    w = _world(session, clock)
    pack = compliance_base.get_pack("AE")
    fri_1200 = datetime(2026, 11, 13, 8, 0, tzinfo=UTC)  # Friday 12:00 Dubai (after the 11:30 cut)
    assert _campaign_hours(w.campaign, "whatsapp") is None
    assert _next_allowed(pack, fri_1200) == datetime(2026, 11, 16, 5, 0, tzinfo=UTC)  # Monday 09:00
    _set_limits(w.campaign, {"hours": {"whatsapp": ALL_WEEK_9_TO_8}})
    session.flush()
    hours = _campaign_hours(w.campaign, "whatsapp")
    nxt = _next_allowed(pack, fri_1200, channel="whatsapp", hours=hours)
    assert nxt == datetime(2026, 11, 14, 5, 0, tzinfo=UTC)  # Saturday 09:00: the campaign chose weekends


# ------------------------------------------------------- a campaign's own per day (final review, 13 Dec)
# The spec's campaign setting "its own per day (its share of the account's day)": first messages a day per
# channel, counted from the campaign's own sends; the account's numbers still cap the total. Unset = no share.


def _move_to(session, campaign, msg: Message) -> None:
    """Make ``msg``'s lead (and its company row) another campaign's."""
    lead = session.get(Lead, msg.lead_id)
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    lead.campaign_id = cc.campaign_id = campaign.id
    session.flush()


@guardrail
def test_two_campaigns_share_one_account_by_their_own_per_day(session, clock) -> None:
    from paralax.db.models import Campaign

    w = _world(session, clock, days_ago=2)  # day 3 of the warm-up: the account's room is 10 new chats
    b = Campaign(name="Campaign B", status="active", timezone="Asia/Dubai", target_countries=["AE"])
    session.add(b)
    session.flush()
    _targets(w, 5)  # campaign A: the builder's message + 5
    for m in [_add_target(w, i) for i in range(6, 14)]:  # campaign B: 8
        _move_to(session, b, m)
    _set_limits(w.campaign, {"per_day": {"whatsapp": 3}})
    session.flush()
    r = _plan(w)
    planned = [m for _t, m in _slots(session)]
    by_campaign = {}
    for m in planned:
        cid = session.get(Lead, m.lead_id).campaign_id
        by_campaign[cid] = by_campaign.get(cid, 0) + 1
    assert by_campaign == {w.campaign.id: 3, b.id: 7}  # A at most its 3, B the rest of the account's 10
    assert r.waiting.get(send_planner.SHARE_WAIT) == 3
    # a later run the same day: A's planned sends count against its share, nothing more is planned
    assert _plan(w).planned == 0


@guardrail
def test_unset_per_day_plans_as_today(session, clock) -> None:
    w = _world(session, clock, days_ago=2)
    _targets(w, 12)
    _set_limits(w.campaign, {"per_day": {"whatsapp": ""}})  # blank = unset
    session.flush()
    r = _plan(w)
    assert r.planned == 10 and send_planner.SHARE_WAIT not in r.waiting


@guardrail
def test_the_gate_blocks_the_campaigns_first_message_past_its_per_day(session, clock) -> None:
    w = _world(session, clock, days_ago=12, volume=30)
    w.message.sending_account_id = w.account.id
    other = _targets(w, 3)
    for m in other:  # 3 first messages of campaign A already went out today, from this account
        m.status, m.sent_at, m.sending_account_id = "sent", clock.now() - timedelta(hours=1), w.account.id
    session.flush()
    assert "health:campaign_per_day_reached" not in w.run().reasons("health")  # unset: no share
    _set_limits(w.campaign, {"per_day": {"whatsapp": 4}})
    session.flush()
    assert "health:campaign_per_day_reached" not in w.run().reasons("health")  # the 4th may go
    _set_limits(w.campaign, {"per_day": {"whatsapp": 3}})
    session.flush()
    assert "health:campaign_per_day_reached" in w.run().reasons("health")  # A's 4th is blocked
    # another campaign's sends never count against A's share
    from paralax.db.models import Campaign

    b = Campaign(name="Campaign B", status="active", timezone="Asia/Dubai", target_countries=["AE"])
    session.add(b)
    session.flush()
    for m in other:
        _move_to(session, b, m)
    assert "health:campaign_per_day_reached" not in w.run().reasons("health")


def test_email_past_its_per_day_waits_for_tomorrow(session, factory, clock) -> None:
    from paralax.orchestrator.sends import _campaign_email_cap

    w = build_world(session, clock)  # email
    w.message.is_first_touch = True
    w.add_sent(is_first_touch=True)
    session.commit()
    assert _campaign_email_cap(factory, w.message.id, clock) is None  # unset: today's behaviour
    _set_limits(w.campaign, {"per_day": {"email": 1}})
    session.commit()
    retry = _campaign_email_cap(factory, w.message.id, clock)
    assert retry == datetime(2026, 11, 10, 5, 0, tzinfo=UTC)  # tomorrow 09:00 Dubai: waits, never dropped


def test_email_share_recommendation_comes_from_emails_a_week(session, clock) -> None:
    from paralax.services import limits_form as lf

    w = build_world(session, clock)
    assert lf.share_recommended(session, w.campaign, "email", "full") is None  # no "Emails a week": empty
    brief = session.get(lf.Brief, w.campaign.approved_brief_id)
    brief.limits = {**brief.limits, "emails_per_week": 64}
    session.flush()
    assert lf.share_recommended(session, w.campaign, "email", "full") == 10  # 64 / 7, rounded up
    assert lf.share_recommended(session, w.campaign, "whatsapp", "warmup") == 20
    assert lf.share_recommended(session, w.campaign, "linkedin", "full") == 25
