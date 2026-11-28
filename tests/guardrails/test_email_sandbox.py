"""Testing-mode email sandbox (owner, 28 Nov 2026): while the go-live hold is on and OWNER_TEST_EMAIL is set,
a gated email goes ONLY to the owner's address, its subject marked "[TEST, not sent to <company>]", with no
one-click unsubscribe link. Without a test address, emails stay blocked until GO LIVE."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.adapters.impl import email_fake
from paralax.db.events import record_event
from paralax.db.models import Event, Message
from paralax.orchestrator import sandbox
from paralax.orchestrator.queue import enqueue
from paralax.orchestrator.worker import Worker
from paralax.services import ops
from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail

OWNER = "owner@paralax.test"


@pytest.fixture(autouse=True)
def _reset():  # type: ignore[no-untyped-def]
    email_fake.SENT.clear()
    yield
    sandbox.set_test_email(None)
    email_fake.SENT.clear()


def _send(session, factory, clock, w) -> Message:  # type: ignore[no-untyped-def]
    import paralax.orchestrator.sends  # noqa: F401  (registers message.send)

    enqueue(
        session,
        kind="message.send",
        payload={"message_id": w.message.id},
        idempotency_key=f"send:{w.message.id}",
        lead_id=w.lead.id,
        campaign_id=w.campaign.id,
        clock=clock,
    )
    session.commit()
    worker = Worker(factory, worker_id="t", clock=clock)
    while worker.run_once():
        pass
    with factory() as s:
        return s.get_one(Message, w.message.id)


def test_held_email_goes_only_to_the_owner_marked_test(session, factory, clock) -> None:
    w = build_world(session, clock, channel="email")
    ops.set_go_live_hold(session, held=True, user=None, clock=clock)
    sandbox.set_test_email(OWNER.upper())
    msg = _send(session, factory, clock, w)
    assert msg.status == "sent", msg.gate_results
    assert len(email_fake.SENT) == 1
    out = email_fake.SENT[0]
    assert out.to_address == OWNER and out.to_address != w.cp.value_normalized
    assert out.subject.startswith(f"[TEST, not sent to {w.company.name}] ")
    assert out.unsubscribe_url is None  # pressing it would suppress the real person
    with factory() as s:
        ev = s.scalars(select(Event).where(Event.type == sandbox.EVENT)).one()
        assert ev.actor_id == sandbox.EMAIL_ACTOR and ev.entity_id == msg.id


def test_held_email_without_a_test_address_stays_blocked(session, factory, clock) -> None:
    w = build_world(session, clock, channel="email")
    ops.set_go_live_hold(session, held=True, user=None, clock=clock)
    msg = _send(session, factory, clock, w)
    assert msg.status == "blocked"
    assert {"gate": "health", "reason": "health:go_live_hold"} in msg.gate_results["blocks"]
    assert email_fake.SENT == []


def test_email_sandbox_has_its_own_daily_cap(session, factory, clock) -> None:
    w = build_world(session, clock, channel="email")
    ops.set_go_live_hold(session, held=True, user=None, clock=clock)
    sandbox.set_test_email(OWNER)
    for i in range(sandbox.MAX_PER_DAY):
        record_event(
            session,
            entity_type="message",
            entity_id=f"m{i}",
            type=sandbox.EVENT,
            actor_type="system",
            actor_id=sandbox.EMAIL_ACTOR,
            payload={},
            clock=clock,
        )
    session.flush()
    # email redirects never use up the WhatsApp sandbox's cap
    assert sandbox.redirected_today(session, clock.now()) == 0
    msg = _send(session, factory, clock, w)
    assert msg.status == "blocked"
    assert {"gate": "health", "reason": "health:sandbox_daily_cap"} in msg.gate_results["blocks"]
    assert email_fake.SENT == []


def test_live_email_goes_to_the_real_recipient_(session, factory, clock) -> None:
    w = build_world(session, clock, channel="email")
    sandbox.set_test_email(OWNER)  # set, but not in testing mode: ignored
    msg = _send(session, factory, clock, w)
    assert msg.status == "sent", msg.gate_results
    assert email_fake.SENT[0].to_address == w.cp.value_normalized
    assert not email_fake.SENT[0].subject.startswith("[TEST")


def test_test_address_must_look_like_an_email() -> None:
    sandbox.set_test_email("not-an-address")
    assert sandbox.owner_email() is None
    sandbox.set_test_email(" Owner@Paralax.Test ")
    assert sandbox.owner_email() == OWNER
