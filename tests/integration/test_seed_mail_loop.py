"""The whole email loop against the local seed mailbox (no keys): send → inbox poll → replies.

Only mail that matches our own sent messages is stored; out-of-office isn't a reply; STOP suppresses the
person everywhere and moves the lead to Do-not-contact."""

from __future__ import annotations

from email import message_from_bytes

import pytest
from sqlalchemy import select

from paralax.adapters.impl import email_seed
from paralax.db.models import Event, Lead, Message, Suppression
from paralax.orchestrator.queue import enqueue
from paralax.orchestrator.sends import register_sender
from paralax.orchestrator.worker import Worker
from tests.guardrails.builders import build_world


@pytest.fixture
def seed_root(tmp_path, monkeypatch):
    root = tmp_path / "seed_mail"
    monkeypatch.setattr(email_seed, "DEFAULT_ROOT", root)
    register_sender("seed", email_seed.SeedEmailSender(root))
    yield root
    register_sender("seed", email_seed.SeedEmailSender())


def _drain(worker: Worker, clock, n: int = 20) -> None:
    for _ in range(n):
        if not worker.run_once():
            return


def test_seed_loop_send_reply_ooo_and_stop(session, factory, clock, seed_root) -> None:
    import paralax.orchestrator.inbound  # noqa: F401
    import paralax.orchestrator.inbox_poll  # noqa: F401
    import paralax.orchestrator.sends  # noqa: F401

    w = build_world(session, clock, channel="email")
    w.account.provider = "seed"
    lead_id, msg_id, account_addr = w.lead.id, w.message.id, w.account.address
    enqueue(
        session,
        kind="message.send",
        payload={"message_id": msg_id},
        idempotency_key=f"send:{msg_id}",
        lead_id=lead_id,
        campaign_id=w.campaign.id,
        clock=clock,
    )
    session.commit()

    worker = Worker(factory, worker_id="t", clock=clock)
    _drain(worker, clock)

    with factory() as s:
        sent = s.get_one(Message, msg_id)
        assert sent.status == "sent", sent.gate_results
        assert s.get_one(Lead, lead_id).state == "contacted"
    files = list((seed_root / "sent").rglob("*.eml"))
    assert len(files) == 1
    eml = message_from_bytes(files[0].read_bytes())
    assert eml["Message-ID"] == sent.provider_message_id
    assert "Reply STOP to opt out." in eml.get_payload() and eml["List-Unsubscribe"]

    # 1) a stranger's email to our inbox: ignored, never stored
    email_seed.write_reply(
        to_account=account_addr,
        from_address="dealer@dubicars-like.example",
        in_reply_to="<not-ours@x>",
        subject="Car enquiry",
        text="Is the car available?",
        root=seed_root,
        now=clock.now(),
    )
    # 2) out of office: stored for the timeline, not a reply
    email_seed.write_reply(
        to_account=account_addr,
        from_address="feras@acmemotors.ae",
        in_reply_to=sent.provider_message_id,
        subject=sent.subject,
        text="I'm away until Sunday.",
        root=seed_root,
        now=clock.now(),
        auto_reply=True,
    )
    enqueue_poll = lambda k: enqueue(  # noqa: E731
        session, kind="inbox.poll", idempotency_key=f"poll:{k}", clock=clock
    )
    enqueue_poll(1)
    session.commit()
    _drain(worker, clock)
    with factory() as s:
        inbound = s.scalars(select(Message).where(Message.direction == "in")).all()
        assert len(inbound) == 1  # only the out-of-office from our prospect
        assert s.get_one(Lead, lead_id).state == "contacted"
        assert s.scalars(select(Event).where(Event.type == "message.auto_reply")).one()

    # 3) STOP: suppressed everywhere, Do-not-contact
    clock.advance(minutes=5)
    email_seed.write_reply(
        to_account=account_addr,
        from_address="feras@acmemotors.ae",
        in_reply_to=sent.provider_message_id,
        subject=sent.subject,
        text="STOP",
        root=seed_root,
        now=clock.now(),
    )
    enqueue_poll(2)
    session.commit()
    _drain(worker, clock)
    with factory() as s:
        assert s.get_one(Lead, lead_id).state == "do_not_contact"
        reasons = {x.reason for x in s.scalars(select(Suppression))}
        assert "opt_out" in reasons
        # polling again does not re-read old mail
    enqueue_poll(3)
    session.commit()
    _drain(worker, clock)
    with factory() as s:
        assert len(s.scalars(select(Message).where(Message.direction == "in")).all()) == 2
