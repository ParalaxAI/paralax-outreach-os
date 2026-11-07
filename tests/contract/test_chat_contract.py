"""Chat contract (whatsapp_sender, linkedin_sender, chat_inbox): the fake and Unipile (emulated) agree."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
import respx

from paralax.adapters.capabilities.chat import ChatInbox, LinkedInSender, WhatsAppSender
from paralax.adapters.contracts import check_chat_messages, check_chat_page, check_chat_sent
from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.adapters.impl.unipile import UnipileChatInbox, UnipileClient, UnipileLinkedIn, UnipileWhatsApp
from paralax.orchestrator.errors import ChannelProblem, Permanent
from tests.unit.unipile_emulator import DSN, install


@dataclass
class Rig:
    oracle: FakeChatProvider
    wa: Any
    li: Any
    inbox: Any


@pytest.fixture(params=["fake", "unipile"])
def rig(request) -> Rig:
    oracle = FakeChatProvider(channel="whatsapp")
    oracle.add_account("acc-A")
    if request.param == "fake":
        li = FakeChatProvider(channel="linkedin")
        li.accounts, li.invitations = oracle.accounts, oracle.invitations  # one shared provider account
        yield Rig(oracle, oracle, li, oracle)
        return
    with respx.mock(assert_all_called=False) as router:
        install(router, oracle)
        client = UnipileClient(DSN, "test-key")
        yield Rig(oracle, UnipileWhatsApp(client), UnipileLinkedIn(client), UnipileChatInbox(client))


def test_protocols(rig) -> None:
    assert isinstance(rig.wa, WhatsAppSender)
    assert isinstance(rig.li, LinkedInSender)
    assert isinstance(rig.inbox, ChatInbox)


def test_start_chat_then_send_in_chat(rig) -> None:
    first = rig.wa.start_chat("acc-A", "+971 50 123 4567", "Hi, quick question. Reply STOP to opt out.")
    check_chat_sent(first)
    again = rig.wa.start_chat("acc-A", "0501234567", "Second")
    assert again.chat_id == first.chat_id  # one chat per attendee
    follow = rig.wa.send_in_chat(first.chat_id, "Following up")
    check_chat_sent(follow)
    assert rig.oracle.chats[first.chat_id].attendee_provider_id == "971501234567@s.whatsapp.net"


def test_invalid_phone_is_permanent(rig) -> None:
    with pytest.raises(Permanent):
        rig.wa.start_chat("acc-A", "12", "hi")


def test_empty_text_is_permanent(rig) -> None:
    with pytest.raises(Permanent):
        rig.wa.start_chat("acc-A", "+971501234567", "   ")


def test_list_chats_and_snapshot_cover_every_page(rig) -> None:
    for i in range(130):
        rig.oracle.seed_chat("acc-A", f"9715{i:08d}@s.whatsapp.net", text="dealer chat")
    page = rig.inbox.list_chats("acc-A", limit=50)
    check_chat_page(page)
    assert len(page.items) == 50 and page.cursor
    ids = rig.inbox.snapshot_chat_ids("acc-A")
    assert len(ids) == len(set(ids)) == 130


def test_list_messages_since_oldest_first(rig) -> None:
    sent = rig.wa.start_chat("acc-A", "+971501234567", "Hello")
    first_reply = rig.oracle.receive(sent.chat_id, "Who is this?")
    rig.oracle.receive(sent.chat_id, "OK tell me more")
    msgs = rig.inbox.list_messages(sent.chat_id)
    check_chat_messages(msgs)
    assert [m.is_from_us for m in msgs] == [True, False, False]
    newer = rig.inbox.list_messages(sent.chat_id, since=first_reply.sent_at)
    check_chat_messages(newer, since=first_reply.sent_at)
    assert [m.text for m in newer] == ["OK tell me more"]


def test_account_status(rig) -> None:
    assert rig.wa.account_status("acc-A").ok
    rig.oracle.add_account("acc-B", "CREDENTIALS")
    h = rig.wa.account_status("acc-B")
    assert h.status == "needs_reconnect" and not h.ok
    assert rig.wa.account_status("acc-nope").status == "not_found"


def test_platform_limits_are_reported(rig) -> None:
    assert "min_seconds_between_messages" in rig.wa.platform_limit()
    assert rig.li.platform_limit()["note_max_chars"] == 300


def test_linkedin_invitation_note_rules(rig) -> None:
    with pytest.raises(Permanent):
        rig.li.send_invitation("acc-A", "ACoAAB123", "See https://paralax.ai")
    with pytest.raises(Permanent):
        rig.li.send_invitation("acc-A", "ACoAAB123", "x" * 301)
    assert rig.oracle.invitations == []


def test_linkedin_invitation_sent(rig) -> None:
    res = rig.li.send_invitation("acc-A", "ACoAAB123", "Hi Feras, saw your talk on dealer ops.")
    assert res.invitation_id
    assert rig.oracle.invitations == [("acc-A", "ACoAAB123", "Hi Feras, saw your talk on dealer ops.")]


def test_disconnected_account_send_is_channel_problem(rig) -> None:
    rig.oracle.add_account("acc-A", "CREDENTIALS")
    with pytest.raises(ChannelProblem):
        rig.wa.start_chat("acc-A", "+971501234567", "hi")
