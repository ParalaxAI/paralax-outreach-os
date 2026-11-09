"""The Channel Operator step of message.send picks the recipient for a draft that has none (the Copywriter
writes for a lead, not an address): the lead's VERIFIED contact point on the channel, never an unverified one
(the target gate then blocks the send)."""

from __future__ import annotations

from sqlalchemy import select

from paralax.adapters.impl import email_fake
from paralax.db.models import ContactPoint, Message, SendAttempt
from paralax.orchestrator.queue import enqueue
from paralax.orchestrator.worker import Worker
from tests.guardrails.builders import build_world


def _send(session, factory, clock, w) -> Message:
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


def test_a_draft_without_recipient_goes_to_the_leads_verified_contact(session, factory, clock) -> None:
    email_fake.SENT.clear()
    w = build_world(session, clock)
    w.message.contact_point_id = None
    session.flush()
    sent = _send(session, factory, clock, w)
    assert sent.status == "sent", sent.gate_results
    assert sent.contact_point_id == w.cp.id


def test_an_unverified_contact_is_never_picked(session, factory, clock) -> None:
    email_fake.SENT.clear()
    w = build_world(session, clock)
    w.message.contact_point_id = None
    w.cp.verification = "risky"
    session.flush()
    msg = _send(session, factory, clock, w)
    assert msg.status == "blocked" and msg.contact_point_id is None
    assert {"gate": "target", "reason": "target:contact_point_missing"} in msg.gate_results["blocks"]
    with factory() as s:
        assert s.scalars(select(SendAttempt)).all() == []
        assert s.get_one(ContactPoint, w.cp.id).verification == "risky"
