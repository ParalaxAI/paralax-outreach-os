"""Inbox contract: the fake inbox and the IMAP reader (fake IMAP server) return the same InboundEmails."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from paralax.adapters.capabilities.inbox import InboxReader
from paralax.adapters.contracts import check_inbound
from paralax.adapters.impl.inbox_fake import FakeInbox
from paralax.adapters.impl.inbox_imap import ImapInbox
from paralax.db.models import SendingAccount
from paralax.orchestrator.errors import ChannelProblem
from tests.unit.inbox_fakes import LEAD, OUR, SENT_ID, FakeIMAP, dsn, ooo, reply

MAIL = {3: reply(), 4: ooo(), 7: dsn()}


def _account() -> SendingAccount:
    return SendingAccount(
        id="acct-1",
        channel="email",
        provider="own_smtp",
        address=OUR,
        secret_ref="INBOX_1_SMTP_PASSWORD",  # noqa: S106 - env var name / test value
        config={"host": "smtp.paralax-mail.com", "imap_host": "imap.paralax-mail.com"},
    )


@pytest.fixture(params=["fake", "imap"])
def inbox(request, monkeypatch) -> InboxReader:
    if request.param == "fake":
        return FakeInbox({OUR: sorted(MAIL.items())})
    monkeypatch.setenv("INBOX_1_SMTP_PASSWORD", "pw")
    return ImapInbox(imap_factory=FakeIMAP(dict(MAIL)).factory)


def test_protocol(inbox) -> None:
    assert isinstance(inbox, InboxReader)


def test_fetch_all(inbox) -> None:
    items = inbox.fetch_since(_account(), 0)
    check_inbound(items, last_uid=0)
    assert [m.uid for m in items] == [3, 4, 7]
    r, o, b = items
    assert r.from_address == LEAD and r.in_reply_to == SENT_ID and r.references == [SENT_ID]
    assert r.text_body == "Yes, happy to talk next week." and "> Hi Feras" in r.raw_text
    assert not r.auto_submitted and not r.bounce
    assert o.auto_submitted and not o.bounce
    assert b.bounce and b.bounce_recipient == LEAD and b.bounce_status == "5.1.1" and SENT_ID in b.references


def test_fetch_since_only_newer(inbox) -> None:
    items = inbox.fetch_since(_account(), 4)
    check_inbound(items, last_uid=4)
    assert [m.uid for m in items] == [7]
    assert inbox.fetch_since(_account(), 7) == []  # IMAP "8:*" returns UID 7; we drop it


def test_imap_is_read_only_and_uses_internaldate(monkeypatch) -> None:
    monkeypatch.setenv("INBOX_1_SMTP_PASSWORD", "pw")
    srv = FakeIMAP(dict(MAIL))
    items = ImapInbox(imap_factory=srv.factory).fetch_since(_account(), 0)
    assert srv.readonly is True and srv.calls[0] == ("connect", "imap.paralax-mail.com", 993, "ssl")
    assert items[0].received_at == datetime(2026, 11, 9, 8, 31, tzinfo=UTC) and items[0].uid_validity == 42
    assert srv.calls[-1] == ("logout",)


def test_imap_login_refused_is_channel_problem(monkeypatch) -> None:
    monkeypatch.setenv("INBOX_1_SMTP_PASSWORD", "wrong")
    with pytest.raises(ChannelProblem) as ei:
        ImapInbox(imap_factory=FakeIMAP(dict(MAIL)).factory).fetch_since(_account(), 0)
    assert ei.value.account_id == "acct-1"


def test_imap_missing_password_is_channel_problem(monkeypatch) -> None:
    monkeypatch.delenv("INBOX_1_SMTP_PASSWORD", raising=False)
    with pytest.raises(ChannelProblem):
        ImapInbox(imap_factory=FakeIMAP({}).factory).fetch_since(_account(), 0)
