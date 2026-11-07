"""Unipile client: request shapes (ported DubiCars test), error mapping, and the shared-account rule."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
import respx
from sqlalchemy import func, select

from paralax.adapters.capabilities.chat import ChatSummary, filter_inbound, snapshot_foreign_threads
from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.adapters.impl.unipile import (
    UnipileChatInbox,
    UnipileClient,
    UnipileLinkedIn,
    UnipileWhatsApp,
    health_from_account,
)
from paralax.db.models import ContactPoint, ForeignThread, Message, Thread
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable
from tests.guardrails.builders import build_world
from tests.unit.unipile_emulator import BASE, DSN, form

# ---------------------------------------------------------------- request shapes


def test_start_chat_request_shape() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("X-API-KEY")
        seen["form"] = form(request)
        return httpx.Response(201, json={"object": "ChatStarted", "chat_id": "chat-9", "message_id": "msg-9"})

    client = UnipileClient("api1.unipile.com:13111", "k", transport=httpx.MockTransport(handler))
    res = UnipileWhatsApp(client).start_chat("acc-A", "+971 52 970 4956", "Hi. Reply STOP to opt out.")
    assert res.chat_id == "chat-9" and res.message_id == "msg-9"
    assert seen["url"] == "https://api1.unipile.com:13111/api/v1/chats" and seen["key"] == "k"
    assert seen["form"] == {
        "account_id": "acc-A",
        "attendees_ids": "971529704956@s.whatsapp.net",
        "text": "Hi. Reply STOP to opt out.",
    }


def test_invitation_request_shape() -> None:
    with respx.mock() as router:
        route = router.post(f"{BASE}/users/invite").respond(
            200, json={"object": "UserInvitationSent", "invitation_id": "inv-1", "usage": 75}
        )
        res = UnipileLinkedIn(UnipileClient(DSN, "k")).send_invitation("acc-L", "ACoAAB", "Hi Feras")
    import json

    assert json.loads(route.calls[0].request.content) == {
        "account_id": "acc-L",
        "provider_id": "ACoAAB",
        "message": "Hi Feras",
    }
    assert res.invitation_id == "inv-1" and res.usage_percent == 75


def test_list_messages_passes_after_and_follows_cursor() -> None:
    from datetime import UTC, datetime

    since = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)
    with respx.mock() as router:
        route = router.get(f"{BASE}/chats/c1/messages").mock(
            side_effect=[
                httpx.Response(
                    200,
                    json={
                        "items": [
                            {"id": "m2", "text": "b", "timestamp": "2026-11-09T09:00:00.000Z", "is_sender": 0}
                        ],
                        "cursor": "next",
                    },
                ),
                httpx.Response(
                    200,
                    json={
                        "items": [
                            {"id": "m1", "text": "a", "timestamp": "2026-11-09T08:30:00.000Z", "is_sender": 1}
                        ],
                        "cursor": None,
                    },
                ),
            ]
        )
        msgs = UnipileChatInbox(UnipileClient(DSN, "k")).list_messages("c1", since=since)
    assert route.calls[0].request.url.params["after"] == "2026-11-09T08:00:00.000Z"
    assert route.calls[1].request.url.params["cursor"] == "next"
    assert [m.message_id for m in msgs] == ["m1", "m2"] and msgs[0].is_from_us


def test_no_credentials_is_not_configured() -> None:
    from paralax.adapters.impl._common import AdapterNotConfigured

    with pytest.raises(AdapterNotConfigured):
        UnipileClient("", "")


# ---------------------------------------------------------------- error mapping


def _client(handler) -> UnipileClient:
    return UnipileClient(
        DSN, "k", transport=httpx.MockTransport(handler), account_resolver={"acc-A": "sa-1"}.get
    )


def _respond(code: int, etype: str = ""):
    return lambda request: httpx.Response(code, json={"status": code, "type": etype, "title": "x"})


@pytest.mark.parametrize(
    "code,etype,exc",
    [
        (401, "errors/disconnected_account", ChannelProblem),
        (403, "errors/account_restricted", ChannelProblem),
        (422, "errors/invalid_recipient", Permanent),
        (422, "errors/cannot_resend_yet", ChannelProblem),
        (422, "errors/limit_exceeded", ChannelProblem),
        (400, "errors/too_many_characters", Permanent),
        (404, "errors/resource_not_found", Permanent),
        (429, "errors/too_many_requests", Retryable),
        (503, "errors/provider_unavailable", Retryable),
        (500, "errors/unexpected_error", OutcomeUnknown),
        (504, "errors/request_timeout", OutcomeUnknown),
    ],
)
def test_send_error_mapping(code, etype, exc) -> None:
    wa = UnipileWhatsApp(_client(_respond(code, etype)))
    with pytest.raises(exc) as ei:
        wa.start_chat("acc-A", "+971501234567", "hi")
    if exc is ChannelProblem:
        assert ei.value.account_id == "sa-1"  # resolved to our SendingAccount id


def test_read_5xx_is_retryable_not_unknown() -> None:
    with pytest.raises(Retryable):
        UnipileChatInbox(_client(_respond(500))).list_chats("acc-A")


def test_timeout_after_post_is_outcome_unknown() -> None:
    def boom(request):
        raise httpx.ReadTimeout("read timed out", request=request)

    with pytest.raises(OutcomeUnknown):
        UnipileWhatsApp(_client(boom)).send_in_chat("c1", "hi")


def test_connect_failure_is_retryable_even_for_sends() -> None:
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(Retryable):
        UnipileWhatsApp(_client(boom)).start_chat("acc-A", "+971501234567", "hi")


def test_read_timeout_on_get_is_retryable() -> None:
    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(Retryable):
        UnipileChatInbox(_client(boom)).list_messages("c1")


def test_account_status_maps_401_and_404() -> None:
    assert UnipileWhatsApp(_client(_respond(401))).account_status("acc-A").status == "disconnected"
    assert UnipileWhatsApp(_client(_respond(404))).account_status("acc-A").status == "not_found"


def test_health_takes_the_worst_source() -> None:
    acc = {"sources": [{"id": "1", "status": "OK"}, {"id": "2", "status": "CREDENTIALS"}]}
    assert health_from_account(acc).status == "needs_reconnect"
    assert health_from_account({"sources": []}).status == "error"


def test_chat_start_without_chat_id_is_unknown() -> None:
    with pytest.raises(OutcomeUnknown):
        UnipileWhatsApp(_client(lambda r: httpx.Response(201, json={}))).start_chat(
            "acc-A", "+971501234567", "x"
        )


# ---------------------------------------------------------------- the shared-account rule

DEALER_WA = "971529704956@s.whatsapp.net"  # a DubiCars dealer chat already on Ronit's number


@pytest.fixture
def shared(session, clock):
    """Our world on WhatsApp, on a Unipile account that also carries DubiCars dealer chats."""
    w = build_world(session, clock, channel="whatsapp")
    w.account.provider = "unipile"
    w.account.provider_account_ref = "acc-A"
    provider = FakeChatProvider(channel="whatsapp")
    provider.add_account("acc-A")
    ours = provider.seed_chat("acc-A", "971501234567@s.whatsapp.net", chat_id=w.thread.provider_thread_id)
    dealer = provider.seed_chat("acc-A", DEALER_WA, text="Is the 2021 Patrol still available?")
    session.flush()
    return w, provider, ours, dealer


def _count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_snapshot_records_every_non_ours_chat_as_foreign(shared) -> None:
    w, provider, ours, dealer = shared
    foreign = snapshot_foreign_threads(w.session, w.account, provider, clock=w.clock)
    assert foreign == [dealer.chat_id]
    rows = w.session.scalars(select(ForeignThread)).all()
    assert [(r.channel, r.provider_account_ref, r.provider_thread_id) for r in rows] == [
        ("whatsapp", "acc-A", dealer.chat_id)
    ]
    assert w.account.health["foreign_snapshot_count"] == 1
    snapshot_foreign_threads(w.session, w.account, provider, clock=w.clock)  # idempotent
    assert _count(w.session, ForeignThread) == 1


@pytest.mark.guardrail
def test_dubicars_dealer_chat_on_shared_account_is_ignored(shared) -> None:
    w, provider, ours, dealer = shared
    snapshot_foreign_threads(w.session, w.account, provider, clock=w.clock)
    provider.receive(dealer.chat_id, "Hello? Still there?")
    provider.receive(ours.chat_id, "Yes, interested")
    before = (_count(w.session, Message), _count(w.session, Thread), _count(w.session, ContactPoint))

    chats = provider.list_chats("acc-A").items
    matched = filter_inbound(w.session, chats)

    assert [(m.chat.chat_id, m.lead_id, m.matched_by) for m in matched] == [
        (ours.chat_id, w.lead.id, "thread")
    ]
    after = (_count(w.session, Message), _count(w.session, Thread), _count(w.session, ContactPoint))
    assert after == before  # filtering stores nothing


@pytest.mark.guardrail
def test_foreign_chat_never_adopted_even_if_dealer_becomes_a_lead(shared, clock) -> None:
    w, provider, ours, dealer = shared
    snapshot_foreign_threads(w.session, w.account, provider, clock=clock)
    # Later the same dealer number becomes a contact point we wrote to.
    w.cp.value_normalized = "+971529704956"
    w.message.status, w.message.sent_at = "sent", clock.now() - timedelta(hours=1)
    w.session.flush()
    assert filter_inbound(w.session, [dealer]) == []


def test_chat_from_our_contact_we_wrote_to_is_kept_without_a_thread(shared, clock) -> None:
    w, provider, ours, dealer = shared
    w.message.status, w.message.sent_at = "sent", clock.now() - timedelta(hours=1)
    w.session.flush()
    # A chat id we did not record (e.g. crash after send, before the thread row), same attendee.
    chat = ChatSummary(
        chat_id="chat-new",
        account_id="acc-A",
        channel="whatsapp",
        attendee_provider_id="971501234567@s.whatsapp.net",
    )
    got = filter_inbound(w.session, [chat])
    assert len(got) == 1 and got[0].lead_id == w.lead.id and got[0].matched_by == "contact_point"


def test_lead_contact_we_never_wrote_to_is_dropped(shared) -> None:
    w, *_ = shared
    chat = ChatSummary(
        chat_id="chat-x",
        account_id="acc-A",
        channel="whatsapp",
        attendee_provider_id="971501234567@s.whatsapp.net",
    )
    assert filter_inbound(w.session, [chat]) == []  # the world's message is approved, not sent


def test_contact_written_from_another_account_is_dropped(shared, clock) -> None:
    w, *_ = shared
    w.message.status, w.message.sent_at = "sent", clock.now() - timedelta(hours=1)
    w.session.flush()
    chat = ChatSummary(
        chat_id="chat-y",
        account_id="acc-OTHER",
        channel="whatsapp",
        attendee_provider_id="971501234567@s.whatsapp.net",
    )
    assert filter_inbound(w.session, [chat]) == []


def test_group_chats_and_strangers_are_dropped(shared) -> None:
    w, *_ = shared
    group = ChatSummary(
        chat_id=w.thread.provider_thread_id, account_id="acc-A", channel="whatsapp", is_group=True
    )
    stranger = ChatSummary(
        chat_id="chat-z",
        account_id="acc-A",
        channel="whatsapp",
        attendee_provider_id="971555555555@s.whatsapp.net",
    )
    assert filter_inbound(w.session, [group, stranger]) == []


def test_linkedin_match_by_provider_id_or_handle(session, clock) -> None:
    w = build_world(session, clock, channel="linkedin")
    w.account.provider_account_ref = "acc-L"
    w.message.status, w.message.sent_at = "sent", clock.now() - timedelta(hours=1)
    session.flush()
    by_handle = ChatSummary(
        chat_id="li-1",
        account_id="acc-L",
        channel="linkedin",
        attendee_provider_id="ACoAAXYZ",
        attendee_handle="https://www.linkedin.com/in/ferashaddad/",
    )
    assert [m.lead_id for m in filter_inbound(session, [by_handle])] == [w.lead.id]
