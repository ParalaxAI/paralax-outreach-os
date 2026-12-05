"""Unipile API v2 client (owner, 30 Nov 2026): request shapes from the v2 reference, replies translated to the
shapes the existing adapters read, error mapping, and v1-vs-v2 selection by UNIPILE_DSN."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from paralax.adapters.impl.unipile import (
    UnipileChatInbox,
    UnipileClient,
    UnipileLinkedIn,
    UnipileProfileReader,
    _client,
)
from paralax.adapters.impl.unipile_v2 import UnipileV2Client
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable

ACC = "acc_01abc"


def _client_with(handler) -> tuple[UnipileV2Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return UnipileV2Client("k", transport=httpx.MockTransport(wrapped)), seen


def _body(req: httpx.Request) -> dict:
    return json.loads(req.content)


def test_v2_is_used_when_there_is_no_dsn(monkeypatch) -> None:
    from paralax.adapters.impl import _common

    _common.adapter_settings.cache_clear() if hasattr(_common.adapter_settings, "cache_clear") else None
    monkeypatch.setenv("UNIPILE_API_KEY", "k")
    monkeypatch.setenv("UNIPILE_DSN", "")
    assert isinstance(_client(None), UnipileV2Client)
    monkeypatch.setenv("UNIPILE_DSN", "api1.unipile.com:13111")
    c = _client(None)
    assert isinstance(c, UnipileClient) and not isinstance(c, UnipileV2Client)


def test_start_chat_and_send_in_chat() -> None:
    def handler(req):
        if req.url.path.endswith("/chats/send"):
            return httpx.Response(201, json={"object": "ChatStarted", "chat_id": "c1", "message_id": ["m1"]})
        return httpx.Response(201, json={"object": "MessageSent", "message_id": "m2"})

    client, seen = _client_with(handler)
    li = UnipileLinkedIn(client)
    res = li.start_chat(ACC, "ACoAAB", "Hi Feras")
    assert (res.chat_id, res.message_id) == ("c1", "m1")
    # LinkedIn chats start from the Classic primary inbox (/chats/send answered 501 live, 5 Dec 2026)
    assert str(seen[0].url) == f"https://api.unipile.com/v2/{ACC}/inboxes/CLASSIC_PRIMARY/chats/send"
    assert seen[0].headers["X-API-KEY"] == "k"
    assert _body(seen[0]) == {"text": "Hi Feras", "users_ids": "ACoAAB"}
    sent = li.send_in_chat("c1", "Thanks", account_id=ACC)
    assert sent.message_id == "m2"
    assert seen[1].url.path == f"/v2/{ACC}/chats/c1/messages/send" and _body(seen[1]) == {"text": "Thanks"}


def _linkedin_inboxes(sales_nav: bool):
    """/chats answers 501 (as live for LinkedIn); Classic inbox has two pages, Sales Navigator one."""

    def handler(req: httpx.Request) -> httpx.Response:
        p, cur = req.url.path, req.url.params.get("cursor")
        if p == f"/v2/{ACC}/chats":
            return httpx.Response(501, json={"type": "api/not_implemented"})
        if p.endswith("/inboxes/CLASSIC_PRIMARY/chats") and int(req.url.params.get("limit", 20)) > 25:
            return httpx.Response(400, json={"type": "api/invalid_parameters"})  # as live
        if p.endswith("/inboxes/CLASSIC_PRIMARY/chats"):
            if not cur:
                return httpx.Response(
                    200,
                    json={"data": [{"id": "c1", "is_1to1": True, "user_id": "ACoA"}], "next_cursor": "p2"},
                )
            return httpx.Response(200, json={"data": [{"id": "c2", "is_1to1": True, "user_id": "ACoB"}]})
        if p.endswith("/inboxes/SALES_NAVIGATOR_PRIMARY/chats"):
            if not sales_nav:
                return httpx.Response(400, json={"type": "api/invalid_parameters"})
            return httpx.Response(200, json={"data": [{"id": "s1", "is_1to1": True, "user_id": "ACoC"}]})
        return httpx.Response(404)

    return handler


@pytest.mark.parametrize("sales_nav", [True, False])
def test_linkedin_chats_are_read_from_the_inboxes_when_the_chat_list_is_not_implemented(sales_nav) -> None:
    client, seen = _client_with(_linkedin_inboxes(sales_nav))
    inbox = UnipileChatInbox(client)
    ids = inbox.snapshot_chat_ids(ACC)
    assert ids == (["c1", "c2", "s1"] if sales_nav else ["c1", "c2"])
    page = client.list_chats(ACC)
    assert page["items"][0]["attendee_provider_id"] == "ACoA" and page["items"][0]["type"] == 0


def test_a_501_is_not_retried() -> None:
    client, _ = _client_with(lambda r: httpx.Response(501, json={"type": "api/not_implemented"}))
    with pytest.raises(Permanent):
        client.send_message("c1", "hi", account_ref=ACC)


def test_whatsapp_chat_keeps_the_plain_start_route() -> None:
    client, seen = _client_with(lambda r: httpx.Response(201, json={"chat_id": "c2", "message_id": "m3"}))
    client.start_chat(ACC, "971500000000@s.whatsapp.net", "Hi")
    assert seen[0].url.path == f"/v2/{ACC}/chats/send"


def test_send_in_chat_without_the_account_is_refused() -> None:
    client, seen = _client_with(lambda r: httpx.Response(201, json={}))
    with pytest.raises(Permanent):
        UnipileLinkedIn(client).send_in_chat("c1", "Thanks")
    assert not seen


def test_sales_navigator_inmail_goes_through_the_primary_inbox_with_a_subject() -> None:
    client, seen = _client_with(lambda r: httpx.Response(201, json={"chat_id": "c9", "message_id": "m9"}))
    li = UnipileLinkedIn(client)
    res = li.send_inmail(ACC, "ACwAAB", "Hello", subject="Speed to lead")
    assert res.chat_id == "c9"
    assert seen[0].url.path == f"/v2/{ACC}/inboxes/SALES_NAVIGATOR_PRIMARY/chats/send"
    assert _body(seen[0]) == {
        "text": "Hello",
        "users_ids": "ACwAAB",
        "specifics": {"linkedin": {"sales_navigator": {"subject": "Speed to lead"}}},
    }
    with pytest.raises(Permanent):
        li.send_inmail(ACC, "ACwAAB", "Hello")  # v2 requires a subject: nothing is sent without one
    assert len(seen) == 1


def test_invitation_uses_relation_requests() -> None:
    reply = {"object": "RelationRequest", "id": "inv7"}
    client, seen = _client_with(lambda r: httpx.Response(201, json=reply))
    res = UnipileLinkedIn(client).send_invitation(ACC, "ACoAAB", "Hi Feras")
    assert res.invitation_id == "inv7" and res.usage_percent is None
    assert seen[0].url.path == f"/v2/{ACC}/users/me/relation-requests"
    assert _body(seen[0]) == {"user_id": "ACoAAB", "message": "Hi Feras"}


def test_account_status_maps_v2_states() -> None:
    def make(status, locked=False):
        return lambda r: httpx.Response(200, json={"id": ACC, "status": status, "is_locked": locked})

    for status, expected in [
        ("running", "ok"),
        ("disconnected", "needs_reconnect"),
        ("partial", "permissions"),
        ("errored", "error"),
        ("degraded", "error"),
    ]:
        client, seen = _client_with(make(status))
        assert UnipileLinkedIn(client).account_status(ACC).status == expected
        assert seen[0].url.path == f"/v2/accounts/{ACC}"
    client, _ = _client_with(make("running", locked=True))
    assert UnipileLinkedIn(client).account_status(ACC).status == "stopped"


def test_chats_and_messages_are_translated() -> None:
    def handler(req):
        if req.url.path.endswith("/messages"):
            assert req.url.params["after"] == "2026-11-30T08:00:00.000Z"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "m1",
                            "chat_id": "c1",
                            "sender_id": "ACoAAB",
                            "text": "Sounds good",
                            "timestamp": "2026-11-30T09:00:00Z",
                            "is_sender": False,
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "c1",
                        "provider": "linkedin",
                        "is_1to1": True,
                        "user_id": "ACoAAB",
                        "user": {"public_identifier": "feras"},
                        "name": "Feras",
                        "last_message_timestamp": "2026-11-30T09:00:00Z",
                        "unread_count": 1,
                    }
                ],
                "next_cursor": None,
            },
        )

    client, seen = _client_with(handler)
    inbox = UnipileChatInbox(client)
    page = inbox.list_chats(ACC)
    chat = page.items[0]
    assert chat.channel == "linkedin" and not chat.is_group and chat.attendee_provider_id == "ACoAAB"
    assert chat.attendee_handle == "feras" and chat.account_id == ACC and page.cursor is None
    msgs = inbox.list_messages("c1", since=datetime(2026, 11, 30, 8, 0, tzinfo=UTC), account_id=ACC)
    assert [m.text for m in msgs] == ["Sounds good"] and not msgs[0].is_from_us
    assert seen[1].url.path == f"/v2/{ACC}/chats/c1/messages"


def test_profile_read_is_translated_and_never_notifies() -> None:
    def handler(req):
        if req.url.path.endswith("/posts"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "share_url": "https://www.linkedin.com/posts/x",
                            "text": "We opened Dubai",
                            "created_at": "2026-11-20T10:00:00Z",
                            "is_repost": False,
                        }
                    ]
                },
            )
        assert req.url.params["variant"] == "linkedin_classic"
        assert req.url.params.get_list("with_sections") == ["linkedin_experience"]
        assert "notify" not in req.url.params
        return httpx.Response(
            200,
            json={
                "id": "ACoAAB",
                "public_identifier": "feras",
                "first_name": "Feras",
                "last_name": "Haddad",
                "description": "Head of Sales",
                "specifics": {
                    "experience": [
                        {
                            "job_title": "Head of Sales",
                            "company": {"name": "Acme Motors", "id": "123"},
                            "started_on": "03/01/2022",
                        },
                        {
                            "job_title": "Sales Manager",
                            "company": {"name": "Old Co"},
                            "started_on": "01/15/2018",
                            "ended_on": "02/28/2022",
                        },
                    ]
                },
            },
        )

    client, seen = _client_with(handler)
    out = UnipileProfileReader(client).read_profile(ACC, "https://www.linkedin.com/in/feras/")
    assert seen[0].url.path == f"/v2/{ACC}/users/feras"
    assert out["name"] == "Feras Haddad" and out["headline"] == "Head of Sales"
    assert out["current_positions"] == [
        {
            "company": "Acme Motors",
            "title": "Head of Sales",
            "start": "2022-03",
            "end": "",
            "current": True,
            "company_id": "123",
        }
    ]
    assert out["work_experience"][1]["end"] == "2022-02" and not out["work_experience"][1]["current"]
    assert out["posts"][0]["date"] == "2026-11-20T10:00:00Z" and out["posts"][0]["kind"] == "authored"
    assert seen[1].url.path == f"/v2/{ACC}/users/ACoAAB/posts"


def test_inmail_credits_are_read() -> None:
    def handler(req):
        if req.url.path.endswith("/inmail-credits"):
            return httpx.Response(200, json={"object": "InmailCredits", "credits": {"sales_navigator": 42}})
        return httpx.Response(200, json={"id": ACC, "status": "running"})

    client, _ = _client_with(handler)
    limits = UnipileLinkedIn(client).account_limits(ACC)
    assert limits["inmail_credits"]["balance"] == 42


@pytest.mark.parametrize(
    ("status", "etype", "send", "exc"),
    [
        (401, "provider/invalid_authorization", False, ChannelProblem),
        (403, "api/inactive_subscription", False, ChannelProblem),
        (429, "provider/too_many_requests", True, ChannelProblem),
        (422, "provider/unprocessable_entity", True, ChannelProblem),
        (429, "api/too_many_requests", True, Retryable),
        (500, "api/internal", True, OutcomeUnknown),
        (400, "api/invalid_parameters", True, Permanent),
    ],
)
def test_error_mapping(status, etype, send, exc) -> None:
    client, _ = _client_with(lambda r: httpx.Response(status, json={"type": etype, "status": status}))
    li = UnipileLinkedIn(client)
    with pytest.raises(exc):
        if send:
            li.send_invitation(ACC, "ACoAAB", "Hi")
        else:
            li.account_limits(ACC)
