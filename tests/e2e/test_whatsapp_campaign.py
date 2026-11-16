"""A WhatsApp-only campaign, from scratch, on the REAL pipeline with fakes at the edges (owner, 10 Nov
2026: "I start a campaign, the agents decide what to do"): brief approved -> research -> reports -> target
list approved -> contacts found and checked on WhatsApp -> messages drafted for WhatsApp -> sample approved
-> sends go through the pool, every gate and the outbox onto the simulated WhatsApp. In testing mode (the
go-live hold) nothing reaches a company; with OWNER_TEST_WHATSAPP set, messages go to the owner's phone."""

from __future__ import annotations

import random
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from paralax import demo_day2, demo_day5
from paralax.adapters.impl import chat_fake
from paralax.core.clock import FrozenClock
from paralax.core.config import Settings
from paralax.db.models import (
    AccountPool,
    Approval,
    Job,
    Message,
    SendAttempt,
    SendingAccount,
    User,
)
from paralax.orchestrator import chat_sends, sandbox
from paralax.orchestrator.scheduler import Scheduler
from paralax.orchestrator.worker import Worker, load_handler_modules
from paralax.services import ops
from paralax.services.campaigns import create_campaign, decide_approval, submit_brief
from paralax.storage.blobs import BlobStore

WORLD = demo_day5.World5()
WA_REF = "paralax-971500000101"
SETTINGS = Settings(_env_file=None, paralax_env="test", pipeline_mode="real")


def _drain(factory, clock, worker, max_rounds: int = 4000) -> None:
    for _ in range(max_rounds):
        if not worker.run_once():
            clock.advance(seconds=4)
            with factory() as s:
                if not s.scalar(select(func.count()).select_from(Job).where(Job.status == "queued")):
                    return
    raise AssertionError("the queue did not drain")


def _send_day(factory, clock, worker, settings, *, steps: int = 80) -> None:
    """The scheduler plans paced WhatsApp sends, the worker sends them as their slots come (human gaps)."""
    sched = Scheduler(factory, clock, settings=settings, holder_id="s:e2e", rng=random.Random(3))  # noqa: S311 - pacing jitter, seeded
    for _ in range(steps):
        sched.tick()
        while worker.run_once():
            pass
        clock.advance(minutes=15)


def _failed(factory) -> list[tuple[str, str]]:
    with factory() as s:
        return [(j.kind, j.last_error or "") for j in s.scalars(select(Job).where(Job.status == "failed"))]


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    load_handler_modules()
    store = BlobStore(tmp_path / "blobs")
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    monkeypatch.setattr("paralax.agents.report_builder.persist.default_store", lambda: store)
    monkeypatch.setattr("paralax.agents.buyer_mapper.research.SLEEP", lambda s: None)
    provider = chat_fake.FakeChatProvider(channel="whatsapp", now=demo_day2.START)
    provider.add_account(WA_REF)
    monkeypatch.setitem(chat_sends._CHAT_SENDERS, ("fake", "whatsapp"), provider)
    from paralax.adapters import registry

    registry._ensure_loaded()
    for cap in (
        "whatsapp_sender",
        "chat_inbox",
    ):  # the health and poll jobs must see the same simulated WhatsApp
        monkeypatch.setitem(registry._IMPLS[cap], "fake", lambda ctx: provider)
    demo_day5.install_fakes(WORLD)
    yield provider
    demo_day5.restore_handlers()


def _start(factory, clock, *, held: bool):
    with factory() as s:
        admin = User(name="Ronit", email="ronit@example.com", password_hash="unused", role="admin")  # noqa: S106
        s.add(admin)
        s.flush()
        demo_day5.qualify_agents(s, clock)
        pool = AccountPool(channel="whatsapp", name="WhatsApp pool", status="active")
        s.add(pool)
        s.flush()
        s.add(
            SendingAccount(
                pool_id=pool.id,
                channel="whatsapp",
                provider="fake",
                address="+971500000101",
                display_name="Paralax AI test number",
                provider_account_ref=WA_REF,
                config={"roles": ["send"]},
                status="active",
                prewarmed=True,
                current_daily_volume=25,
                timezone="Asia/Dubai",
                health={"foreign_snapshot_at": clock.now().isoformat(), "foreign_snapshot_count": 0},
                warmup_state={  # connected long ago: past the first week's low caps
                    "connected_at": (clock.now() - timedelta(days=20)).isoformat(),
                    "last_connected_at": (clock.now() - timedelta(days=20)).isoformat(),
                },
            )
        )
        if held:
            ops.set_go_live_hold(s, held=True, user=None, clock=clock)
        camp = create_campaign(s, name="UAE dealers on WhatsApp", owner_user_id=admin.id, clock=clock)
        submit_brief(
            s,
            camp,
            direction=demo_day2.DIRECTION,
            offer=demo_day2.OFFER,
            geography="Dubai and Sharjah",
            goal_number=10,
            goal_metric="meetings",
            goal_date=demo_day2.GOAL_DATE,
            limits={"channels_allowed": ["whatsapp"], "languages": ["en"], "do_not_target": []},
            sender_name=demo_day2.DEMO_SENDER_NAME,
            sender_company="Paralax",
            sender_signature=demo_day2.DEMO_SIGNATURE,
            user_id=admin.id,
            clock=clock,
        )
        s.flush()
        ap = s.scalars(select(Approval).where(Approval.kind == "brief", Approval.status == "pending")).one()
        decide_approval(s, ap.id, user=admin, decision="approved", notes="Brief approved", clock=clock)
        s.commit()
        return admin.id, camp.id


def _worker(factory, clock) -> Worker:
    return Worker(
        factory,
        worker_id="e2e-wa",
        clock=clock,
        settings=SETTINGS,
    )


def _approve(factory, clock, admin_id: str, kind: str) -> None:
    with factory() as s:
        ap = s.scalars(select(Approval).where(Approval.kind == kind, Approval.status == "pending")).one()
        decide_approval(s, ap.id, user=s.get_one(User, admin_id), decision="approved", clock=clock)
        s.commit()


def _run_to_sample(factory, clock, admin_id):
    worker = _worker(factory, clock)
    _drain(factory, clock, worker)
    assert _failed(factory) == []
    _approve(factory, clock, admin_id, "target_list")
    _drain(factory, clock, worker)
    assert _failed(factory) == []
    return worker


def test_whatsapp_campaign_runs_from_the_brief_to_a_send(factory, fakes) -> None:
    clock = FrozenClock(demo_day2.START)
    admin_id, _ = _start(factory, clock, held=False)
    worker = _run_to_sample(factory, clock, admin_id)
    with factory() as s:
        drafts = s.scalars(select(Message).where(Message.direction == "out")).all()
        assert drafts and all(m.channel == "whatsapp" for m in drafts), [
            (m.channel, m.status) for m in drafts
        ]
        assert all("STOP" not in m.body for m in drafts)  # no opt-out line (owner, 16 Nov 2026)
    _approve(factory, clock, admin_id, "message_sample")
    _send_day(factory, clock, worker, SETTINGS)
    assert _failed(factory) == []
    with factory() as s:
        out = s.scalars(select(Message).where(Message.direction == "out")).all()
        diag = [(x.status, (x.gate_results or {}).get("blocks")) for x in out]
        sent = [x for x in out if x.status == "sent"]
        assert sent, diag
        assert s.scalar(select(func.count(SendAttempt.id))) == len(sent)
    assert len(fakes.chats) == len(sent)  # one chat per company, all on the simulated WhatsApp


def test_in_testing_mode_the_campaign_runs_but_nothing_is_sent(factory, fakes) -> None:
    clock = FrozenClock(demo_day2.START)
    admin_id, _ = _start(factory, clock, held=True)
    worker = _run_to_sample(factory, clock, admin_id)
    _approve(factory, clock, admin_id, "message_sample")
    _send_day(factory, clock, worker, SETTINGS)
    with factory() as s:
        out = s.scalars(select(Message).where(Message.direction == "out")).all()
        assert out and not [m for m in out if m.status == "sent"]
        blocks = {str(b) for m in out for b in ((m.gate_results or {}).get("blocks") or [])}
        assert any("go_live_hold" in str(b) for b in blocks), blocks
    assert fakes.chats == {}


def test_testing_mode_sandbox_sends_every_message_to_the_owners_phone_only(
    factory, fakes, monkeypatch
) -> None:
    """Held + OWNER_TEST_WHATSAPP set: the campaign runs, every gate passes on the real recipient, each
    message lands on the owner's phone with a [TEST ...] prefix. Nothing goes to any company."""
    sandbox.set_test_number("+971507778888")
    monkeypatch.setattr(sandbox, "MAX_PER_DAY", 50)
    try:
        clock = FrozenClock(demo_day2.START)
        admin_id, _ = _start(factory, clock, held=True)
        worker = _run_to_sample(factory, clock, admin_id)
        _approve(factory, clock, admin_id, "message_sample")
        _send_day(factory, clock, worker, SETTINGS)
    finally:
        sandbox.set_test_number(None)
    assert _failed(factory) == []
    with factory() as s:
        out = s.scalars(select(Message).where(Message.direction == "out")).all()
        sent = [m for m in out if m.status == "sent"]
        assert sent, [(m.status, (m.gate_results or {}).get("blocks")) for m in out]
        from paralax.db.models import Event, Thread

        assert s.scalar(select(func.count(Event.id)).where(Event.type == sandbox.EVENT)) == len(sent)
        assert s.scalar(select(func.count(Thread.id)).where(Thread.channel == "whatsapp")) == 0
    chats = list(fakes.chats.values())
    assert chats and all("971507778888" in c.attendee_provider_id for c in chats)  # only the owner's number
    texts = [m.text for c in chats for m in fakes.messages[c.chat_id]]
    assert len(texts) == len(sent) and all(t.startswith("[TEST, not sent to ") for t in texts)
    assert all("STOP" not in t for t in texts)  # no opt-out line (owner, 16 Nov 2026)


def test_sandbox_daily_cap_blocks_the_rest(factory, fakes, monkeypatch) -> None:
    sandbox.set_test_number("+971507778888")
    monkeypatch.setattr(sandbox, "MAX_PER_DAY", 2)
    try:
        clock = FrozenClock(demo_day2.START)
        admin_id, _ = _start(factory, clock, held=True)
        worker = _run_to_sample(factory, clock, admin_id)
        _approve(factory, clock, admin_id, "message_sample")
        _send_day(factory, clock, worker, SETTINGS, steps=12)  # one working day only
    finally:
        sandbox.set_test_number(None)
    assert sum(len(v) for v in fakes.messages.values()) == 2


def test_sandbox_replies_from_the_owners_phone_take_the_normal_reply_path(
    factory, fakes, monkeypatch
) -> None:
    """Testing mode: the owner answers a "[TEST, not sent to X]" message; it is handled as a reply from X:
    stored, classified, the company paused, a task for the owner (pricing goes to a human)."""
    from paralax.db.models import HumanTask, Lead

    sandbox.set_test_number("+971507778888")
    monkeypatch.setattr(sandbox, "MAX_PER_DAY", 50)
    try:
        clock = FrozenClock(demo_day2.START)
        admin_id, _ = _start(factory, clock, held=True)
        worker = _run_to_sample(factory, clock, admin_id)
        _approve(factory, clock, admin_id, "message_sample")
        _send_day(factory, clock, worker, SETTINGS, steps=20)
        chat = next(c for c in fakes.chats.values() if "971507778888" in c.attendee_provider_id)
        fakes.now = clock.now()  # the simulated WhatsApp stamps messages with its own clock
        fakes.receive(chat.chat_id, "How much does it cost per month?")
        _send_day(factory, clock, worker, SETTINGS, steps=6)
    finally:
        sandbox.set_test_number(None)
    assert _failed(factory) == []
    with factory() as s:
        inbound = s.scalars(select(Message).where(Message.direction == "in")).all()
        assert [m.body for m in inbound] == ["How much does it cost per month?"]
        lead = s.get_one(Lead, inbound[0].lead_id)
        assert lead.state == "replied"
        assert s.scalars(select(HumanTask)).all(), "a pricing reply must reach a human"


def test_worker_killed_mid_send_never_sends_twice(factory, fakes, monkeypatch) -> None:
    """Day 7 crash test: the provider delivers a message, then the process dies before the result is stored.
    After a restart that message is NOT sent again (it waits for a person to check), and the rest still go."""
    from paralax.db.models import HumanTask, SendAttempt

    class Died(BaseException):
        """The process was killed."""

    real_start = fakes.start_chat
    state = {"died": False}

    def delivered_then_killed(account_id, attendee, text):
        out = real_start(account_id, attendee, text)  # delivered...
        if not state["died"]:
            state["died"] = True
            raise Died  # ...then the process dies before the outbox stores the result
        return out

    monkeypatch.setattr(fakes, "start_chat", delivered_then_killed)
    clock = FrozenClock(demo_day2.START)
    admin_id, _ = _start(factory, clock, held=False)
    worker = _run_to_sample(factory, clock, admin_id)
    _approve(factory, clock, admin_id, "message_sample")
    with pytest.raises(Died):
        _send_day(factory, clock, worker, SETTINGS)
    clock.advance(minutes=30)  # the restart happens later: leases and the intent have gone stale
    _send_day(factory, clock, _worker(factory, clock), SETTINGS)
    texts = [m.text for msgs in fakes.messages.values() for m in msgs]
    assert len(texts) == len(set(texts)), "a message was sent twice"
    from paralax.orchestrator import outbox

    with factory() as s:
        statuses = [a.status for a in s.scalars(select(SendAttempt))]
        assert "unknown" in statuses and statuses.count("sent") >= 1
        outbox.reconcile_unknown(s, lambda key: None, clock)  # the provider cannot confirm: a person checks
        s.commit()
        assert s.scalars(select(HumanTask).where(HumanTask.kind == "manual_review")).all()
