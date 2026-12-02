"""WhatsApp and LinkedIn through the ONE send path (message.send): pool account → all gates → outbox →
last-second recheck → provider → lead moves. All on the fake chat provider (no keys, no network).

Locked rules (guardrails): never send into a chat that isn't ours or is recorded as foreign; a LinkedIn
message needs an accepted connection; InMail only for Priority 1, where a connection request isn't suitable,
with credits left; a blocked send never reaches the provider; an unknown outcome is never resent.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.db.models import ForeignThread, KillSwitch, Lead, Message, SendAttempt, SendingAccount, Thread
from paralax.orchestrator import chat_sends
from paralax.orchestrator.errors import OutcomeUnknown
from paralax.orchestrator.queue import enqueue
from paralax.orchestrator.worker import Worker
from tests.guardrails.builders import BODY, build_world

pytestmark = pytest.mark.guardrail

FOLLOW_UP = (
    "Hi Feras, following up on my note about how quickly Acme Motors answers WhatsApp enquiries. "
    "Would a short call this week be useful?\n\nRonit, Paralax\nReply STOP to opt out."
)
LI_NOTE = BODY  # the builder's compliant first touch (no link, no pitch, under 300 characters)
LI_PROVIDER_ID = "ACoAAFerasHaddad"


@pytest.fixture
def fake(monkeypatch):
    providers: dict[str, FakeChatProvider] = {}

    def get(channel: str) -> FakeChatProvider:
        if channel not in providers:
            providers[channel] = FakeChatProvider(channel=channel)
            monkeypatch.setitem(chat_sends._CHAT_SENDERS, ("fake", channel), providers[channel])
        return providers[channel]

    return get


def _world(session, clock, channel: str, *, keep_thread: bool = False):
    w = build_world(session, clock, channel=channel)
    w.account.provider_account_ref = f"acc-{channel}"
    if channel == "linkedin":
        w.cp.provider_ref = LI_PROVIDER_ID
        w.message.linkedin_kind = "connection_note"
    if not keep_thread:  # a first message: no chat with this lead yet
        w.message.thread_id = None
        session.flush()
        session.delete(w.thread)
    session.flush()
    return w


def _send(session, factory, clock, message_id: str, lead_id: str) -> Message:
    import paralax.orchestrator.sends  # noqa: F401  (registers message.send)

    enqueue(
        session,
        kind="message.send",
        payload={"message_id": message_id},
        idempotency_key=f"send:{message_id}",
        lead_id=lead_id,
        clock=clock,
    )
    session.commit()
    worker = Worker(factory, worker_id="t", clock=clock)
    while worker.run_once():
        pass
    with factory() as s:
        return s.get_one(Message, message_id)


def _follow_up(w, body: str = FOLLOW_UP, **kw) -> Message:
    m = Message(
        lead_id=w.lead.id,
        sequence_step=1,
        channel=w.channel,
        direction="out",
        sending_account_id=w.account.id,
        contact_point_id=w.cp.id,
        body=body,
        language="en",
        batch_id=w.batch.id,
        is_first_touch=False,
        status="approved",
        **kw,
    )
    w.session.add(m)
    w.session.flush()
    return m


def _blocks(msg: Message) -> list[str]:
    return [b["reason"] for b in (msg.gate_results or {}).get("blocks", [])]


def _attempts(factory, message_id: str) -> list[SendAttempt]:
    with factory() as s:
        return list(s.scalars(select(SendAttempt).where(SendAttempt.message_id == message_id)))


# ------------------------------------------------------------------------------------------- WhatsApp


def test_whatsapp_first_message_starts_a_chat_and_records_our_thread(session, factory, clock, fake) -> None:
    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp")
    msg = _send(session, factory, clock, w.message.id, w.lead.id)

    assert msg.status == "sent", msg.gate_results
    assert wa.calls == [("start_chat", "acc-whatsapp")]
    chat_id = next(iter(wa.chats))
    assert wa.chats[chat_id].attendee_provider_id == "971501234567@s.whatsapp.net"
    with factory() as s:
        th = s.scalars(select(Thread).where(Thread.lead_id == w.lead.id)).one()
        assert (th.channel, th.provider_thread_id, th.sending_account_id) == (
            "whatsapp",
            chat_id,
            w.account.id,
        )
        assert s.get_one(Message, w.message.id).thread_id == th.id
        assert s.get_one(Lead, w.lead.id).state == "contacted"
    assert msg.provider_message_id  # the provider's message id


def test_whatsapp_follow_up_uses_the_same_chat(session, factory, clock, fake) -> None:
    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp")
    _send(session, factory, clock, w.message.id, w.lead.id)
    chat_id = next(iter(wa.chats))

    # the next working day: at most 1 WhatsApp a day to the same number (owner decision 10 Nov 2026)
    clock.advance(days=1)
    m2 = _follow_up(w)
    sent = _send(session, factory, clock, m2.id, w.lead.id)
    assert sent.status == "sent", sent.gate_results
    assert wa.calls == [("start_chat", "acc-whatsapp"), ("send_in_chat", chat_id)]
    assert len(wa.chats) == 1 and [m.text for m in wa.messages[chat_id]] == [w.message.body, FOLLOW_UP]
    with factory() as s:
        assert len(s.scalars(select(Thread).where(Thread.lead_id == w.lead.id)).all()) == 1


def test_whatsapp_foreign_chat_id_is_never_sent_into(session, factory, clock, fake) -> None:
    """The lead's thread points at a chat recorded as foreign (DubiCars): blocked, nothing reaches the
    provider, no outbox attempt."""
    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp", keep_thread=True)
    session.add(
        ForeignThread(
            channel="whatsapp", provider_thread_id=w.thread.provider_thread_id, note="DubiCars dealer"
        )
    )
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked"
    assert "target:foreign_thread" in _blocks(msg)
    assert wa.calls == [] and _attempts(factory, w.message.id) == []


def test_whatsapp_foreign_chat_attached_from_threads_table_is_blocked(session, factory, clock, fake) -> None:
    """The message has no thread, but the lead's thread on this account is foreign: the send path attaches it
    BEFORE the gates, so gate 5 sees it and blocks (it never starts a new chat around it either)."""
    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp", keep_thread=True)
    w.message.thread_id = None
    session.add(ForeignThread(channel="whatsapp", provider_thread_id=w.thread.provider_thread_id))
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked" and msg.thread_id == w.thread.id
    assert "target:foreign_thread" in _blocks(msg)
    assert wa.calls == []


def test_whatsapp_another_leads_chat_is_never_sent_into(session, factory, clock, fake) -> None:
    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp")
    other = Thread(
        lead_id=w.other_lead.id,
        channel="whatsapp",
        sending_account_id=w.account.id,
        provider_thread_id="chat-other-lead",
    )
    session.add(other)
    session.flush()
    w.message.thread_id = other.id
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked" and "target:thread_other_lead" in _blocks(msg)
    assert wa.calls == []


def test_chat_landing_in_a_foreign_chat_is_not_adopted(session, factory, clock, fake) -> None:
    """Unipile returns the existing chat when the number already has one on the shared account. If that chat
    is foreign, the send is confirmed (it happened) but the chat is NOT adopted and an alert is raised."""
    from paralax.db.models import Alert

    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp")
    dealer = wa.seed_chat(
        "acc-whatsapp", "971501234567@s.whatsapp.net", text="DubiCars: is the car available?"
    )
    session.add(ForeignThread(channel="whatsapp", provider_thread_id=dealer.chat_id))
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "sent"
    with factory() as s:
        assert s.scalars(select(Thread).where(Thread.provider_thread_id == dealer.chat_id)).all() == []
        assert s.get_one(Message, w.message.id).thread_id is None
        assert s.scalars(select(Alert).where(Alert.kind == "chat_not_ours")).all()


def test_whatsapp_unknown_outcome_is_never_resent(session, factory, clock, fake) -> None:
    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp")
    wa.fail_next = OutcomeUnknown("timeout after the request was written")
    _send(session, factory, clock, w.message.id, w.lead.id)
    assert [a.status for a in _attempts(factory, w.message.id)] == ["unknown"]
    # the job is retried / re-enqueued: the outbox refuses to call the provider again
    clock.advance(seconds=600)
    _send(session, factory, clock, w.message.id, w.lead.id)
    assert wa.calls == [("start_chat", "acc-whatsapp")]
    with factory() as s:
        assert s.scalars(select(Thread).where(Thread.lead_id == w.lead.id)).all() == []


# ------------------------------------------------------------------------------------------- LinkedIn


def test_linkedin_note_sends_an_invitation(session, factory, clock, fake) -> None:
    li = fake("linkedin")
    w = _world(session, clock, "linkedin")
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "sent", msg.gate_results
    assert li.calls == [("send_invitation", "acc-linkedin")]
    assert li.invitations == [("acc-linkedin", LI_PROVIDER_ID, LI_NOTE)]
    assert msg.provider_message_id.startswith("inv-")
    with factory() as s:
        assert s.scalars(select(Thread).where(Thread.lead_id == w.lead.id)).all() == []  # no chat yet
        assert s.get_one(Lead, w.lead.id).state == "contacted"


def test_linkedin_note_with_a_link_never_reaches_the_provider(session, factory, clock, fake) -> None:
    li = fake("linkedin")
    w = _world(session, clock, "linkedin")
    w.message.body = "Hi Feras, see https://paralax.ai for what we do."
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked" and "compliance:linkedin_note_link" in _blocks(msg)
    assert li.calls == []


def test_linkedin_kind_is_read_from_the_stored_message(session, factory, clock, fake) -> None:
    """The gates see the kind stored on the message (no extras at send time): a stored "message" to a
    non-connection is blocked even though the body would be a fine note."""
    li = fake("linkedin")
    w = _world(session, clock, "linkedin")
    w.message.linkedin_kind = "message"
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked" and "compliance:linkedin_not_connected" in _blocks(msg)
    assert li.calls == []


def test_linkedin_message_after_connection_starts_a_chat(session, factory, clock, fake) -> None:
    li = fake("linkedin")
    w = _world(session, clock, "linkedin")
    w.message.linkedin_kind = "message"
    chat_sends.mark_linkedin_connected(session, w.cp, w.account, clock=clock)
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "sent", msg.gate_results
    assert li.calls == [("start_chat", "acc-linkedin")]
    chat_id = next(iter(li.chats))
    assert li.chats[chat_id].attendee_provider_id == LI_PROVIDER_ID
    with factory() as s:
        th = s.scalars(select(Thread).where(Thread.lead_id == w.lead.id)).one()
        assert th.provider_thread_id == chat_id


def test_linkedin_connection_on_another_account_does_not_count(session, factory, clock, fake) -> None:
    li = fake("linkedin")
    w = _world(session, clock, "linkedin")
    w.message.linkedin_kind = "message"
    other = w.add_account()
    chat_sends.mark_linkedin_connected(session, w.cp, other, clock=clock)
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked" and "compliance:linkedin_not_connected" in _blocks(msg)
    assert li.calls == []


def test_linkedin_without_provider_id_fails_before_the_provider(session, factory, clock, fake) -> None:
    li = fake("linkedin")
    w = _world(session, clock, "linkedin")
    w.cp.provider_ref = ""
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "failed" and li.calls == []
    assert [a.status for a in _attempts(factory, w.message.id)] == ["failed"]


# ------------------------------------------------------------------------------------------- InMail


def _inmail_world(session, clock, *, priority: int = 1, balance: int | None = 3, suitable: bool = False):
    w = _world(session, clock, "linkedin")
    w.message.linkedin_kind = "inmail"
    w.message.subject = "Acme Motors: WhatsApp reply time"
    w.message.gate_results = {"connection_request_suitable": suitable}
    w.cc.priority = priority
    if balance is not None:
        w.account.platform_limit = {"inmail_credits": {"balance": balance, "monthly_allowance": 50}}
    session.flush()
    return w


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"priority": 2}, "health:inmail:priority_1_only"),
        ({"balance": 0}, "health:inmail:no_credits_left"),
        ({"balance": None}, "health:inmail:credit_balance_unknown"),
        ({"suitable": True}, "health:inmail:connection_request_suitable"),
    ],
)
def test_inmail_outside_the_rules_is_blocked(session, factory, clock, fake, kw, reason) -> None:
    li = fake("linkedin")
    w = _inmail_world(session, clock, **kw)
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked" and reason in _blocks(msg), _blocks(msg)
    assert li.calls == [] and li.inmails == []


def test_valid_inmail_is_sent_and_spends_a_credit(session, factory, clock, fake) -> None:
    li = fake("linkedin")
    w = _inmail_world(session, clock, balance=3)
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "sent", msg.gate_results
    assert li.calls == [("send_inmail", "acc-linkedin")]
    assert li.inmails == [("acc-linkedin", LI_PROVIDER_ID, "Acme Motors: WhatsApp reply time", LI_NOTE)]
    with factory() as s:
        acct = s.get_one(SendingAccount, w.account.id)
        assert acct.platform_limit["inmail_credits"]["balance"] == 2
        assert acct.platform_limit["inmail_credits"]["monthly_allowance"] == 50
        th = s.scalars(select(Thread).where(Thread.lead_id == w.lead.id)).one()
        assert th.provider_thread_id == next(iter(li.chats))
        assert s.get_one(Lead, w.lead.id).state == "contacted"


def test_last_inmail_credit_then_blocked(session, factory, clock, fake) -> None:
    li = fake("linkedin")
    w = _inmail_world(session, clock, balance=1)
    assert _send(session, factory, clock, w.message.id, w.lead.id).status == "sent"
    m2 = _follow_up(
        w,
        body="Hi Feras, one more thought on WhatsApp reply times.",
        linkedin_kind="inmail",
        gate_results={"connection_request_suitable": False},
    )
    clock.advance(minutes=10)  # LinkedIn sends are at least 2 minutes apart (pacing, 2 Dec 2026)
    sent = _send(session, factory, clock, m2.id, w.lead.id)
    assert sent.status == "blocked" and "health:inmail:no_credits_left" in _blocks(sent)
    assert len(li.inmails) == 1


def test_apply_account_limits_refreshes_the_balance(session, clock) -> None:
    w = build_world(session, clock, channel="linkedin")
    w.account.platform_limit = {"daily": 100, "inmail_credits": {"balance": 1, "monthly_allowance": 50}}
    chat_sends.apply_account_limits(
        w.account, {"sales_navigator": True, "inmail_credits": {"balance": 42}}, clock=clock
    )
    pl = w.account.platform_limit
    assert pl["daily"] == 100 and pl["sales_navigator"] is True
    assert pl["inmail_credits"]["balance"] == 42 and pl["inmail_credits"]["monthly_allowance"] == 50
    chat_sends.apply_account_limits(w.account, {"sales_navigator": None, "inmail_credits": None}, clock=clock)
    assert "inmail_credits" not in w.account.platform_limit  # unknown balance = no InMail


# ------------------------------------------------------------------------------------------- any gate


@pytest.mark.parametrize("channel", ["whatsapp", "linkedin"])
def test_a_blocked_send_never_reaches_the_provider(session, factory, clock, fake, channel) -> None:
    prov = fake(channel)
    w = _world(session, clock, channel)
    session.add(KillSwitch(scope="channel", scope_ref=channel, engaged=True))
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked"
    assert prov.calls == [] and _attempts(factory, w.message.id) == []
    with factory() as s:
        assert s.get_one(Lead, w.lead.id).state == "new"


@pytest.mark.parametrize("channel", ["whatsapp", "linkedin"])
def test_suppressed_person_never_reaches_the_provider(session, factory, clock, fake, channel) -> None:
    from paralax.domain.suppression import suppress_person_everywhere

    prov = fake(channel)
    w = _world(session, clock, channel)
    suppress_person_everywhere(session, w.person.id, reason="stop", clock=clock)
    session.flush()
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status == "blocked" and prov.calls == []


def test_first_message_to_a_number_with_a_dubicars_chat_is_blocked_before_sending(
    session, factory, clock, fake
) -> None:
    """The first-connect snapshot records who each existing chat is with. A first message to that number
    would land inside the DubiCars chat, so the target gate refuses it and the provider is never called."""
    from paralax.adapters.capabilities.chat import snapshot_foreign_threads

    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp")
    wa.seed_chat("acc-whatsapp", "971501234567@s.whatsapp.net", text="DubiCars: is the car available?")
    snapshot_foreign_threads(session, w.account, wa, clock=clock)
    ft = session.scalars(select(ForeignThread)).one()
    assert ft.attendee_value == w.cp.value_normalized
    calls_before = list(wa.calls)
    msg = _send(session, factory, clock, w.message.id, w.lead.id)
    assert msg.status != "sent"
    assert "target:recipient_has_foreign_chat" in _blocks(msg)
    assert wa.calls == calls_before  # nothing reached the provider
    assert _attempts(factory, w.message.id) == []


def test_snapshot_of_an_empty_account_is_still_marked(session, clock, fake) -> None:
    from paralax.adapters.capabilities.chat import snapshot_foreign_threads

    wa = fake("whatsapp")
    w = _world(session, clock, "whatsapp")
    assert snapshot_foreign_threads(session, w.account, wa, clock=clock) == []
    assert w.account.health.get("foreign_snapshot_at")
