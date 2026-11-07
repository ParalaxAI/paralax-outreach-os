"""SmtpEmailSender: message format and every error mapping (fake smtplib via monkeypatch)."""

from __future__ import annotations

import email
import smtplib
from datetime import UTC, datetime
from email import policy

import pytest

from paralax.adapters.capabilities.email_sender import OutboundEmail
from paralax.adapters.impl.email_smtp import (
    SMTP_PROVIDERS,
    SmtpAccount,
    SmtpEmailSender,
    build_message,
    register_smtp_senders,
    resolve_from_db,
)
from paralax.core.clock import FrozenClock
from paralax.db.models import AccountPool, SendingAccount
from paralax.orchestrator import sends
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable
from tests.unit.smtp_fakes import ACCOUNT, FakeSMTPServer

NOW = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)
EMAIL = OutboundEmail(
    message_id="m-1",
    idempotency_key="msg:m-1",
    from_address="Ronit@Paralax-Mail.com",
    from_name="Ronit Pahuja",
    to_address="feras@acmemotors.ae",
    subject="Acme Motors: WhatsApp reply time",
    body_text="Hi Feras, a quick question about replies.\n\nReply STOP to opt out.\nللإلغاء، أرسل STOP.",
)


@pytest.fixture
def server(monkeypatch) -> FakeSMTPServer:
    monkeypatch.setenv(ACCOUNT.secret_ref, "pw-not-real")
    return FakeSMTPServer().install(monkeypatch)


def _sender(account: SmtpAccount = ACCOUNT) -> SmtpEmailSender:
    return SmtpEmailSender(resolver=lambda e: account, clock=FrozenClock(NOW))


def _parsed(raw: bytes):
    return email.message_from_bytes(raw, policy=policy.default)


# ---------------------------------------------------------------- message format


def test_message_headers_and_plain_text_body(server) -> None:
    res = _sender().send(EMAIL)
    frm, to, raw = server.delivered[0]
    assert (frm, to) == ("ronit@paralax-mail.com", "feras@acmemotors.ae")
    m = _parsed(raw)
    assert m["Message-ID"] == res["provider_message_id"]
    assert m["Message-ID"].endswith("@paralax-mail.com>")
    assert m["Date"] == "Mon, 09 Nov 2026 08:00:00 +0000"
    assert m["From"] == "Ronit Pahuja <ronit@paralax-mail.com>"
    assert m["To"] == "feras@acmemotors.ae" and m["Subject"] == EMAIL.subject
    assert m["List-Unsubscribe"] == "<mailto:ronit@paralax-mail.com?subject=unsubscribe>"
    assert m.get_content_type() == "text/plain" and not m.is_multipart()
    body = m.get_content()
    assert "Reply STOP to opt out." in body and "أرسل STOP" in body
    assert "<img" not in body and "http" not in body  # no pixel, no link added
    assert "In-Reply-To" not in m and "References" not in m
    assert b"\r\n" in raw  # SMTP line endings


def test_message_id_is_deterministic_per_idempotency_key() -> None:
    a, ida = build_message(EMAIL, now=NOW)
    b, idb = build_message(EMAIL, now=NOW)
    c, idc = build_message(OutboundEmail(**{**EMAIL.__dict__, "idempotency_key": "msg:m-1:2"}), now=NOW)
    assert ida == idb != idc


def test_follow_up_threading_headers() -> None:
    e = OutboundEmail(
        **{
            **EMAIL.__dict__,
            "in_reply_to": "<first@paralax-mail.com>",
            "references": ("<zero@paralax-mail.com>", "first@paralax-mail.com"),
            "unsubscribe_address": "optout@paralax-mail.com",
            "headers": {"X-Campaign": "c1", "From": "spoof@evil.com", "Bcc": "x@y.z"},
        }
    )
    m, _ = build_message(e, now=NOW)
    assert m["In-Reply-To"] == "<first@paralax-mail.com>"
    assert m["References"] == "<zero@paralax-mail.com> <first@paralax-mail.com>"
    assert m["List-Unsubscribe"] == "<mailto:optout@paralax-mail.com?subject=unsubscribe>"
    assert m["X-Campaign"] == "c1" and m["From"].endswith("<ronit@paralax-mail.com>") and m["Bcc"] is None


def test_header_injection_is_permanent() -> None:
    with pytest.raises(Permanent):
        build_message(OutboundEmail(**{**EMAIL.__dict__, "subject": "hi\r\nBcc: victim@x.com"}), now=NOW)


def test_ssl_login_uses_env_password_and_sender_domain_as_ehlo_name(server) -> None:
    _sender().send(EMAIL)
    s = server.sessions[0]
    assert s.ssl and (s.host, s.port) == ("smtp.paralax-mail.com", 465)
    assert s.login_args == ("ronit@paralax-mail.com", "pw-not-real")
    assert s.kw["local_hostname"] == "paralax-mail.com"
    assert s.calls == ["login", "mail", "rcpt", "data", "quit"]


def test_starttls_path(server) -> None:
    acct = SmtpAccount(**{**ACCOUNT.__dict__, "security": "starttls", "port": 587})
    _sender(acct).send(EMAIL)
    s = server.sessions[0]
    assert not s.ssl and s.calls[:3] == ["ehlo", "starttls", "ehlo"]


def test_starttls_unsupported_never_sends_in_clear(server) -> None:
    server.fail["starttls"] = smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server.")
    acct = SmtpAccount(**{**ACCOUNT.__dict__, "security": "starttls", "port": 587})
    with pytest.raises(ChannelProblem):
        _sender(acct).send(EMAIL)
    assert "login" not in server.sessions[0].calls


# ---------------------------------------------------------------- error mapping


def test_missing_password_env_is_channel_problem(server, monkeypatch) -> None:
    monkeypatch.delenv(ACCOUNT.secret_ref)
    with pytest.raises(ChannelProblem) as ei:
        _sender().send(EMAIL)
    assert ei.value.account_id == "acct-1" and "pw" not in str(ei.value)
    assert server.sessions == []


@pytest.mark.parametrize(
    "stage,fail,exc",
    [
        ("connect", ConnectionRefusedError(10061, "refused"), ChannelProblem),
        ("connect", TimeoutError("timed out"), ChannelProblem),
        ("connect", smtplib.SMTPConnectError(554, b"no service"), ChannelProblem),
        ("connect", smtplib.SMTPConnectError(421, b"busy, try later"), Retryable),
        ("login", smtplib.SMTPAuthenticationError(535, b"5.7.8 bad credentials"), ChannelProblem),
        ("login", smtplib.SMTPAuthenticationError(454, b"4.7.0 temporary auth failure"), Retryable),
        ("login", smtplib.SMTPServerDisconnected("gone"), ChannelProblem),
        ("mail", (550, b"5.7.1 sender rejected"), ChannelProblem),
        ("mail", (451, b"4.7.1 slow down"), Retryable),
        ("rcpt", (550, b"5.1.1 user unknown"), Permanent),
        ("rcpt", (553, b"mailbox name not allowed"), Permanent),
        ("rcpt", (450, b"4.2.1 mailbox busy"), Retryable),
        ("rcpt", TimeoutError("timed out"), ChannelProblem),
        ("data", (451, b"4.3.0 try again"), Retryable),
        ("data", (554, b"5.7.1 message rejected as spam"), ChannelProblem),
        ("data", (550, b"5.4.5 daily sending quota exceeded"), ChannelProblem),
        ("data", (552, b"message size exceeds fixed maximum"), Permanent),
        ("data", (550, b"rate limit exceeded for this user"), ChannelProblem),
        ("data", (554, b"5.6.0 malformed content"), Permanent),
        ("data", smtplib.SMTPServerDisconnected("Connection unexpectedly closed"), OutcomeUnknown),
        ("data", TimeoutError("timed out"), OutcomeUnknown),
        ("data", ConnectionResetError(10054, "reset"), OutcomeUnknown),
    ],
)
def test_error_mapping(server, stage, fail, exc) -> None:
    server.fail[stage] = fail
    with pytest.raises(exc) as ei:
        _sender().send(EMAIL)
    if exc is ChannelProblem:
        assert ei.value.account_id == "acct-1"
    assert not server.delivered


def test_from_address_must_match_account(server) -> None:
    with pytest.raises(Permanent):
        _sender().send(OutboundEmail(**{**EMAIL.__dict__, "from_address": "someone@else.com"}))


# ---------------------------------------------------------------- account resolution and registration


def test_resolve_from_db_by_from_address(factory, session) -> None:
    pool = AccountPool(channel="email", name="p")
    session.add(pool)
    session.flush()
    acc = SendingAccount(
        pool_id=pool.id,
        channel="email",
        provider="mailforge",
        address="ronit@paralax-mail.com",
        secret_ref="INBOX_1_SMTP_PASSWORD",  # noqa: S106 - env var name / test value
        config={"host": "smtp.mailforge.ai", "port": 587, "security": "starttls"},
    )
    session.add(acc)
    session.commit()
    a = resolve_from_db(EMAIL, factory)
    assert (a.account_id, a.host, a.port, a.security, a.username) == (
        acc.id,
        "smtp.mailforge.ai",
        587,
        "starttls",
        "ronit@paralax-mail.com",
    )
    with pytest.raises(Permanent):
        resolve_from_db(OutboundEmail(**{**EMAIL.__dict__, "from_address": "x@nowhere.ae"}), factory)


def test_bad_config_is_channel_problem() -> None:
    acc = SendingAccount(
        id="a1",
        channel="email",
        provider="own_smtp",
        address="a@b.ae",
        secret_ref="X",  # noqa: S106 - env var name
        config={},
    )
    with pytest.raises(ChannelProblem):
        SmtpAccount.from_model(acc)


def test_register_smtp_senders(monkeypatch) -> None:
    monkeypatch.setattr(sends, "_SENDERS", {})
    s = register_smtp_senders()
    assert (
        set(sends._SENDERS)
        == set(SMTP_PROVIDERS)
        == {
            "own_smtp",
            "mailforge",
            "zapmail",
            "maildoso",
            "google_workspace",
        }
    )
    assert all(v is s for v in sends._SENDERS.values())
