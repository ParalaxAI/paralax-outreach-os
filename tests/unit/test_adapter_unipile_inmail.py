"""Unipile LinkedIn: InMail request shape and account limits (Sales Navigator + InMail balance), parsed
defensively. The field names are unverified against the live API (see unipile.py): these tests pin what we
send and that anything unreadable comes back as "unknown" (which blocks InMail)."""

from __future__ import annotations

import httpx
import pytest

from paralax.adapters.capabilities.chat import LinkedInSender
from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.adapters.impl.unipile import (
    INMAIL_BALANCE_PATH,
    UnipileClient,
    UnipileLinkedIn,
    parse_inmail_balance,
    premium_features,
)
from paralax.orchestrator.errors import OutcomeUnknown, Permanent
from tests.unit.unipile_emulator import form


def _li(handler) -> UnipileLinkedIn:
    return UnipileLinkedIn(
        UnipileClient("api1.unipile.com:13111", "k", transport=httpx.MockTransport(handler))
    )


def test_inmail_request_shape() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["form"] = form(request)
        return httpx.Response(201, json={"object": "ChatStarted", "chat_id": "chat-im", "message_id": "m-1"})

    res = _li(handler).send_inmail("acc-L", "ACoAAB", "Hi Feras", subject="Acme Motors")
    assert res.chat_id == "chat-im" and res.message_id == "m-1"
    assert seen["path"] == "/api/v1/chats"
    assert seen["form"] == {
        "account_id": "acc-L",
        "attendees_ids": "ACoAAB",
        "text": "Hi Feras",
        "linkedin[api]": "sales_navigator",
        "linkedin[inmail]": "true",
        "subject": "Acme Motors",
    }


def test_inmail_without_chat_id_is_outcome_unknown() -> None:
    with pytest.raises(OutcomeUnknown):
        _li(lambda r: httpx.Response(201, json={"object": "ChatStarted"})).send_inmail("a", "ACo", "Hi")


def test_inmail_needs_attendee_and_text() -> None:
    with pytest.raises(Permanent):
        _li(lambda r: httpx.Response(500)).send_inmail("a", "", "Hi")


def test_account_limits_reads_sales_navigator_and_balance() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/accounts/acc-L":
            return httpx.Response(
                200,
                json={
                    "id": "acc-L",
                    "type": "LINKEDIN",
                    "connection_params": {"im": {"premiumFeatures": ["premium", "SALES_NAVIGATOR"]}},
                    "sources": [{"status": "OK"}],
                },
            )
        if request.url.path == f"/api/v1{INMAIL_BALANCE_PATH}":
            assert request.url.params["account_id"] == "acc-L"
            return httpx.Response(200, json={"object": "InMailBalance", "sales_navigator": 37, "premium": 5})
        return httpx.Response(404)

    limits = _li(handler).account_limits("acc-L")
    assert limits["sales_navigator"] is True
    assert limits["premium_features"] == ["premium", "sales_navigator"]
    assert limits["inmail_credits"]["balance"] == 37


def test_account_limits_unknown_balance_when_endpoint_missing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/accounts/acc-L":
            return httpx.Response(
                200, json={"connection_params": {"im": {"premiumFeatures": ["sales_navigator"]}}}
            )
        return httpx.Response(404, json={"type": "errors/not_found"})

    limits = _li(handler).account_limits("acc-L")
    assert limits["sales_navigator"] is True and limits["inmail_credits"] is None


def test_account_limits_not_sales_navigator_skips_balance() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"connection_params": {"im": {"premiumFeatures": []}}})

    limits = _li(handler).account_limits("acc-L")
    assert limits == {"sales_navigator": False, "premium_features": [], "inmail_credits": None}
    assert calls == ["/api/v1/accounts/acc-L"]


@pytest.mark.parametrize(
    ("data", "want"),
    [
        ({"sales_navigator": 12}, 12),
        ({"sales_navigator": {"balance": 4}}, 4),
        ({"balance": "9"}, 9),
        ({"data": {"credits": 3}}, 3),
        (7, 7),
        ({"sales_navigator": -1}, None),
        ({"sales_navigator": True}, None),
        ({"something": "else"}, None),
        (None, None),
    ],
)
def test_parse_inmail_balance_is_defensive(data, want) -> None:
    assert parse_inmail_balance(data) == want


def test_premium_features_absent_is_unknown() -> None:
    assert premium_features({"id": "x"}) is None


def test_fake_and_unipile_satisfy_linkedin_sender() -> None:
    assert isinstance(FakeChatProvider(channel="linkedin"), LinkedInSender)
    assert isinstance(_li(lambda r: httpx.Response(200)), LinkedInSender)


def test_fake_account_limits_are_configurable() -> None:
    fake = FakeChatProvider(channel="linkedin")
    assert fake.account_limits("a")["inmail_credits"]["balance"] == 10
    fake.limits["a"] = {"sales_navigator": False, "premium_features": [], "inmail_credits": None}
    assert fake.account_limits("a")["sales_navigator"] is False
