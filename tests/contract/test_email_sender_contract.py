"""Email sender contract: the fake and SmtpEmailSender (against a fake SMTP server) honour the same API."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from paralax.adapters.capabilities.email_sender import EmailSender, OutboundEmail
from paralax.adapters.contracts import check_send_result
from paralax.adapters.impl.email_fake import FakeEmailSender
from paralax.adapters.impl.email_smtp import SmtpEmailSender
from paralax.core.clock import FrozenClock
from tests.unit.smtp_fakes import ACCOUNT, FakeSMTPServer

EMAIL = OutboundEmail(
    message_id="m-1",
    idempotency_key="msg:m-1",
    from_address="ronit@paralax-mail.com",
    from_name="Ronit Pahuja",
    to_address="feras@acmemotors.ae",
    subject="Acme Motors: WhatsApp reply time",
    body_text="Hi Feras, a quick question.\n\nReply STOP to opt out.",
)


@pytest.fixture(params=["fake", "smtp"])
def sender(request, monkeypatch) -> EmailSender:
    if request.param == "fake":
        return FakeEmailSender([])
    FakeSMTPServer().install(monkeypatch)
    monkeypatch.setenv(ACCOUNT.secret_ref, "pw-not-real")
    return SmtpEmailSender(
        resolver=lambda e: ACCOUNT, clock=FrozenClock(datetime(2026, 11, 9, 8, tzinfo=UTC))
    )


def test_protocol(sender) -> None:
    # EmailSender is a plain (not runtime-checkable) Protocol: check the shape it requires.
    assert callable(getattr(sender, "send", None))
    _typed: EmailSender = sender  # static check


def test_send_returns_provider_message_id(sender) -> None:
    check_send_result(sender.send(EMAIL))


def test_follow_up_send(sender) -> None:
    follow = OutboundEmail(
        **{**EMAIL.__dict__, "idempotency_key": "msg:m-2", "in_reply_to": "<abc@paralax-mail.com>"}
    )
    res = sender.send(follow)
    check_send_result(res)
    assert res["provider_message_id"] != sender.send(EMAIL)["provider_message_id"]
