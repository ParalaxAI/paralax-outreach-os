"""Inbound chat polling (WhatsApp + LinkedIn) on a Unipile account shared with DubiCars.

Locked: only OUR chats are read. A DubiCars dealer chat on the same account gets no record and no reply; a
chat that existed at first connect is never adopted, even if its attendee later becomes a lead."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from paralax.adapters.capabilities.chat import wa_attendee
from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import Event, ForeignThread, Job, Message
from paralax.domain.lead_states import LeadState
from paralax.domain.suppression import is_suppressed
from paralax.orchestrator.chat_poll import CURSOR_KEY, poll_chats
from paralax.orchestrator.scheduler import Scheduler
from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail

REF = "unipile-acc-ronit"
DEALER = "971555000111@s.whatsapp.net"


def _world(session, clock, channel="whatsapp"):
    w = build_world(session, clock, channel=channel)
    w.account.provider_account_ref = REF
    w.lead.state = LeadState.CONTACTED.value
    session.flush()
    fake = FakeChatProvider(channel=channel, now=clock.now() - timedelta(hours=2))
    fake.add_account(REF)
    return w, fake


def _poll(w, fake):
    return poll_chats(w.session, w.clock, inbox_for=lambda acc: fake)


def _inbound(session):
    return list(session.scalars(select(Message).where(Message.direction == "in")))


def _start_our_chat(w, fake, attendee):
    """We open a chat (as the send path would) and record its id on our thread."""
    sent = fake.start_chat(REF, attendee, "Hi Feras, quick question about WhatsApp reply times.")
    w.thread.provider_thread_id = sent.chat_id
    w.thread.sending_account_id = w.account.id
    w.session.flush()
    return sent.chat_id


def test_dubicars_dealer_chat_gets_no_record_and_no_reply(session, clock) -> None:
    w, fake = _world(session, clock)
    old = fake.seed_chat(REF, DEALER, text="Is the 2021 Patrol still available?")
    _poll(w, fake)  # first connect: the dealer chat is snapshotted as foreign
    assert session.scalar(select(func.count(ForeignThread.id))) == 1
    assert w.account.health["foreign_snapshot_at"]

    fake.receive(old.chat_id, "Hello?? price please")
    new_dealer = fake.seed_chat(REF, "971555000222@s.whatsapp.net", text="Do you buy cars?")  # after connect
    res = _poll(w, fake)

    assert res["ours"] == 0 and res["stored"] == 0
    assert _inbound(session) == []
    assert all(not m.is_from_us for cid in (old.chat_id, new_dealer.chat_id) for m in fake.messages[cid])
    events = session.scalars(select(Event).where(Event.type == "message.received")).all()
    assert events == []
    assert old.chat_id not in (w.account.config or {}).get(CURSOR_KEY, {})


def test_chat_existing_at_first_connect_is_never_adopted(session, clock) -> None:
    w, fake = _world(session, clock)
    # A chat with this person already existed on the shared account (e.g. a DubiCars conversation)...
    pre = fake.seed_chat(REF, wa_attendee(w.cp.value_normalized), text="Salam, about the car")
    _poll(w, fake)
    # ...later the same person becomes our lead and we message them from this account.
    w.add_sent(account=w.account, is_first_touch=True).contact_point_id = w.cp.id
    session.flush()
    fake.receive(pre.chat_id, "Yes, interested")
    res = _poll(w, fake)
    assert res["ours"] == 0
    assert _inbound(session) == []
    assert w.lead.state == LeadState.CONTACTED.value
    assert w.cc.company_lock_at is None


def test_reply_on_our_whatsapp_thread_marks_replied_and_locks_company(session, clock) -> None:
    w, fake = _world(session, clock)
    _poll(w, fake)  # first connect on an empty account
    chat_id = _start_our_chat(w, fake, w.cp.value_normalized)
    fake.receive(chat_id, "Sounds interesting, tell me more")
    res = _poll(w, fake)

    assert res["ours"] == 1 and res["stored"] == 1 and res["echoes"] == 1
    [msg] = _inbound(session)
    assert msg.channel == "whatsapp" and msg.thread_id == w.thread.id and msg.lead_id == w.lead.id
    assert msg.received_at is not None and msg.body == "Sounds interesting, tell me more"
    assert w.lead.state == LeadState.REPLIED.value
    assert w.cc.company_lock_at is not None
    assert w.thread.last_inbound_at == msg.received_at


def test_reply_on_chat_we_started_by_contact_point_is_picked_up(session, clock) -> None:
    w, fake = _world(session, clock)
    _poll(w, fake)
    sent = fake.start_chat(REF, w.cp.value_normalized, "Hi Feras")
    w.thread.provider_thread_id = ""  # the send path did not record the chat id
    w.message.status, w.message.sent_at = "sent", clock.now() - timedelta(minutes=30)
    session.flush()
    fake.receive(sent.chat_id, "Who is this?")
    res = _poll(w, fake)
    assert res["ours"] == 1 and res["stored"] == 1
    assert w.thread.provider_thread_id == sent.chat_id
    assert w.lead.state == LeadState.REPLIED.value


def test_stop_on_linkedin_suppresses_everywhere(session, clock) -> None:
    w, fake = _world(session, clock, channel="linkedin")
    _poll(w, fake)
    chat_id = _start_our_chat(w, fake, "ACoAAferas")
    fake.receive(chat_id, "STOP")
    _poll(w, fake)

    assert w.lead.state == LeadState.DO_NOT_CONTACT.value
    assert is_suppressed(session, person_id=w.person.id)
    assert is_suppressed(session, contact_values=[("linkedin", w.cp.value_normalized)])
    # suppressed on every channel: the person id blocks email and WhatsApp sends too
    assert any(r.startswith("suppressed:person") for r in is_suppressed(session, person_id=w.person.id))


def test_duplicate_polling_does_not_double_store(session, clock) -> None:
    w, fake = _world(session, clock)
    _poll(w, fake)
    chat_id = _start_our_chat(w, fake, w.cp.value_normalized)
    fake.receive(chat_id, "ok")
    _poll(w, fake)
    _poll(w, fake)
    w.account.config = {**w.account.config, CURSOR_KEY: {}}  # lost cursor: everything is fetched again
    res = _poll(w, fake)
    assert res["duplicates"] == 1 and res["stored"] == 0
    assert len(_inbound(session)) == 1


def test_one_failing_account_does_not_stop_the_others(session, clock) -> None:
    w, fake = _world(session, clock)
    _poll(w, fake)
    chat_id = _start_our_chat(w, fake, w.cp.value_normalized)
    fake.receive(chat_id, "hello")
    broken = w.add_account()
    broken.provider_account_ref = "unipile-broken"

    class Broken:
        def snapshot_chat_ids(self, account_id):
            raise RuntimeError("down")

    res = poll_chats(session, clock, inbox_for=lambda acc: Broken() if acc.id == broken.id else fake)
    assert res["failed"] == 1 and res["stored"] == 1


def test_scheduler_queues_chat_poll_and_health_jobs(factory, clock) -> None:
    from paralax.core.config import Settings

    Scheduler(
        factory, clock, settings=Settings(_env_file=None, paralax_env="test"), holder_id="scheduler:t:1"
    ).tick()
    with factory() as s:
        kinds = set(s.scalars(select(Job.kind)))
    assert {"chat.poll", "accounts.health"} <= kinds


def _invited(w, provider_ref="ACoAAferas"):
    w.cp.provider_ref = provider_ref
    w.message.linkedin_kind = "connection_note"
    w.message.status, w.message.sent_at = "sent", w.now - timedelta(days=1)
    w.session.flush()


def test_linkedin_new_chat_after_invite_marks_connected(session, clock) -> None:
    w, fake = _world(session, clock, channel="linkedin")
    _invited(w)
    _poll(w, fake)  # first connect, empty account
    fake.seed_chat(REF, "ACoAAferas")  # they accepted: a 1:1 chat appears
    res = _poll(w, fake)
    assert res["connections"] == 1
    assert w.cp.linkedin_connected_at == clock.now()
    assert w.cp.linkedin_connected_account_id == w.account.id


def test_linkedin_foreign_or_uninvited_chat_never_marks_connected(session, clock) -> None:
    w, fake = _world(session, clock, channel="linkedin")
    fake.seed_chat(REF, "ACoAAferas", text="old DubiCars-era chat")  # existed at first connect
    _poll(w, fake)
    _invited(w)
    _poll(w, fake)
    assert w.cp.linkedin_connected_at is None  # foreign chat does not count

    w2_chat = fake.seed_chat(REF, "ACoAAomar")  # a lead we never invited
    w.other_cp.provider_ref = "ACoAAomar"
    session.flush()
    _poll(w, fake)
    assert w.other_cp.linkedin_connected_at is None
    assert w2_chat.chat_id
