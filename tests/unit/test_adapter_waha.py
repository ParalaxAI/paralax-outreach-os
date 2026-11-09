"""WAHA client: request shapes, status mapping, error mapping, inbox parsing (all on MockTransport)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from paralax.adapters import registry
from paralax.adapters.capabilities.chat import REACHOUT_TIMELOCK, ChatInbox, WhatsAppSender
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.waha import (
    AUTH_QR_PATH,
    CHECK_EXISTS_PATH,
    SEND_TEXT_PATH,
    SESSIONS_PATH,
    WahaClient,
    WahaWhatsApp,
    chat_id_for,
    health_from_session,
    session_name_for,
    waha_from_env,
)
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable
from tests.unit.waha_emulator import BASE, KEY, PNG, WahaEmulator

S = "paralax-971509999999"


@pytest.fixture
def emu() -> WahaEmulator:
    e = WahaEmulator()
    e.sessions[S] = "WORKING"
    return e


def _single(handler) -> WahaWhatsApp:  # type: ignore[no-untyped-def]
    return WahaWhatsApp(WahaClient(BASE, KEY, transport=httpx.MockTransport(handler)))


# ---------------------------------------------------------------- shapes


def test_implements_the_chat_protocols(emu) -> None:
    w = emu.client()
    assert isinstance(w, WhatsAppSender) and isinstance(w, ChatInbox)


def test_start_chat_sends_text_to_c_us_with_api_key_header(emu) -> None:
    res = emu.client().start_chat(S, "+971 50 123 4567", "Hi Feras. Reply STOP to opt out.")
    req = emu.requests[-1]
    assert req.method == "POST" and req.url.path == SEND_TEXT_PATH == "/api/sendText"
    assert req.headers["X-Api-Key"] == KEY
    assert json.loads(req.content) == {
        "session": S,
        "chatId": "971501234567@c.us",
        "text": "Hi Feras. Reply STOP to opt out.",
        "linkPreview": False,
    }
    assert res.chat_id == "971501234567@c.us" and res.message_id and res.message_id.startswith("true_")


def test_send_in_chat_uses_the_given_chat_and_session(emu) -> None:
    emu.client().send_in_chat("971501234567@c.us", "Thanks!", account_id=S)
    assert emu.sent()[-1]["chatId"] == "971501234567@c.us" and emu.sent()[-1]["session"] == S


def test_send_refuses_group_empty_text_and_bad_numbers(emu) -> None:
    w = emu.client()
    with pytest.raises(Permanent):
        w.send_in_chat("123-456@g.us", "hi", account_id=S)
    with pytest.raises(Permanent):
        w.start_chat(S, "+971501234567", "   ")
    with pytest.raises(Permanent):
        w.start_chat(S, "not a number", "hi")
    assert emu.sent() == []


def test_message_id_parsed_from_engine_specific_shapes() -> None:
    for body, expected in [
        ({"id": "true_1@c.us_A"}, "true_1@c.us_A"),
        ({"id": {"_serialized": "true_1@c.us_B", "fromMe": True}}, "true_1@c.us_B"),
        ({"key": {"id": "C"}}, "C"),
        ({}, None),
    ]:
        w = _single(lambda r, b=body: httpx.Response(201, json=b))
        assert w.send_in_chat("1@c.us", "x", account_id=S).message_id == expected


def test_session_management_shapes(emu) -> None:
    w = emu.client()
    w.start_session("paralax-971502222222")
    create = emu.requests[-1]
    assert create.url.path == SESSIONS_PATH and json.loads(create.content) == {
        "name": "paralax-971502222222",
        "start": True,
    }
    assert w.session_status("paralax-971502222222") == "SCAN_QR_CODE"
    png = w.get_qr("paralax-971502222222")
    assert png == PNG
    qr = emu.requests[-1]
    assert qr.url.path == AUTH_QR_PATH.format(session="paralax-971502222222")
    assert qr.url.params["format"] == "image" and qr.headers["accept"] == "image/png"
    # already exists -> start instead
    w.start_session("paralax-971502222222")
    assert emu.requests[-1].url.path == "/api/sessions/paralax-971502222222/start"
    w.logout("paralax-971502222222")
    assert emu.requests[-1].url.path == "/api/sessions/paralax-971502222222/logout"
    assert w.session_status("nope") == ""


def test_pairing_code_request_shape() -> None:
    seen = {}

    def h(r: httpx.Request) -> httpx.Response:
        seen["path"], seen["body"] = r.url.path, json.loads(r.content)
        return httpx.Response(201, json={"code": "ABCD-EFGH"})

    assert _single(h).request_pairing_code(S, "+971509999999") == "ABCD-EFGH"
    assert seen == {"path": f"/api/{S}/auth/request-code", "body": {"phoneNumber": "971509999999"}}


def test_check_number_is_read_only_and_fails_closed(emu) -> None:
    emu.on_whatsapp.add("971501234567")
    w = emu.client()
    assert w.check_number(S, "+971501234567") is True
    req = emu.requests[-1]
    assert req.method == "GET" and req.url.path == CHECK_EXISTS_PATH
    assert dict(req.url.params) == {"phone": "971501234567", "session": S}
    assert w.check_number(S, "+971502222222") is False
    emu.fail_next = httpx.Response(500)
    assert w.check_number(S, "+971501234567") is None
    assert _single(lambda r: httpx.Response(200, json={})).check_number(S, "+971501234567") is None
    assert emu.sent() == []  # never sends to test a number


def test_session_and_chat_helpers() -> None:
    assert chat_id_for("+971 50 123 4567") == "971501234567@c.us"
    assert session_name_for("00971501234567") == "paralax-971501234567"


# ---------------------------------------------------------------- status mapping


@pytest.mark.parametrize(
    ("waha", "ours"),
    [
        ("WORKING", "ok"),
        ("SCAN_QR_CODE", "needs_reconnect"),
        ("PASSKEY_REQUIRED", "needs_reconnect"),
        ("FAILED", "needs_reconnect"),
        ("STOPPED", "stopped"),
        ("STARTING", "connecting"),
        ("SOMETHING_NEW", "error"),
    ],
)
def test_status_mapping(waha, ours) -> None:
    h = health_from_session({"status": waha})
    assert h.status == ours and h.reason == waha


def test_failed_keeps_its_reason(emu) -> None:
    emu.sessions[S] = "FAILED"
    h = emu.client().account_status(S)
    assert h.status == "needs_reconnect" and h.reason == "FAILED"


def test_timelock_is_a_distinct_reason_with_end_time(emu) -> None:
    emu.timelocks[S] = {"isActive": True, "timeEnforcementEnds": 1_794_297_600, "enforcementType": "x"}
    h = emu.client().account_status(S)
    assert h.status == "ok" and h.reason == REACHOUT_TIMELOCK
    assert h.until == datetime(2026, 11, 10, 8, 0, tzinfo=UTC)
    assert emu.requests[-1].url.path == f"/api/sessions/{S}/timelock"


def test_no_timelock_is_plain_ok_and_missing_endpoint_is_tolerated(emu) -> None:
    assert emu.client().account_status(S).reason == "WORKING"

    def h(r: httpx.Request) -> httpx.Response:
        if r.url.path.endswith("/timelock"):
            return httpx.Response(404, json={"message": "Cannot GET"})
        return httpx.Response(200, json={"name": S, "status": "WORKING"})

    st = _single(h).account_status(S)
    assert st.status == "ok"


def test_unknown_session_is_not_found(emu) -> None:
    assert emu.client().account_status("paralax-000").status == "not_found"


# ---------------------------------------------------------------- error mapping


@pytest.mark.parametrize(
    ("resp", "exc"),
    [
        (httpx.Response(401, json={"message": "Unauthorized"}), ChannelProblem),
        (httpx.Response(403), ChannelProblem),
        (httpx.Response(422, json={"message": "Session status is not as expected"}), ChannelProblem),
        (httpx.Response(500, json={"message": "server returned error 463"}), ChannelProblem),
        (httpx.Response(429), Retryable),
        (httpx.Response(503), Retryable),
        (httpx.Response(500), OutcomeUnknown),
        (httpx.Response(502), OutcomeUnknown),
        (httpx.Response(504), OutcomeUnknown),
        (httpx.Response(400, json={"message": "bad chatId"}), Permanent),
    ],
)
def test_send_error_mapping(emu, resp, exc) -> None:
    emu.fail_next = resp
    with pytest.raises(exc):
        emu.client().start_chat(S, "+971501234567", "Hi")


def test_timelock_send_error_names_the_reason(emu) -> None:
    emu.fail_next = httpx.Response(500, json={"message": "server returned error 463"})
    with pytest.raises(ChannelProblem) as ei:
        emu.client().start_chat(S, "+971501234567", "Hi")
    assert REACHOUT_TIMELOCK in ei.value.reason and ei.value.account_id == S


def test_transport_errors(emu) -> None:
    req = httpx.Request("POST", BASE)
    emu.fail_next = httpx.ConnectError("refused", request=req)
    with pytest.raises(Retryable):
        emu.client().start_chat(S, "+971501234567", "Hi")  # never reached WAHA: nothing sent
    emu.fail_next = httpx.ReadTimeout("slow", request=req)
    with pytest.raises(OutcomeUnknown):
        emu.client().start_chat(S, "+971501234567", "Hi")  # may have been sent: never resent blindly
    emu.fail_next = httpx.ReadTimeout("slow", request=req)
    with pytest.raises(Retryable):
        emu.client().list_chats(S)  # a read is safe to retry
    emu.fail_next = httpx.Response(500)
    with pytest.raises(Retryable):
        emu.client().list_chats(S)


# ---------------------------------------------------------------- inbox


def test_list_chats_and_messages(emu) -> None:
    emu.add_chat(S, "971501234567@c.us", text="hello")
    emu.add_chat(S, "120363@g.us", text="group")
    w = emu.client()
    page = w.list_chats(S, limit=50)
    assert [c.chat_id for c in page.items] == ["971501234567@c.us", "120363@g.us"] and page.cursor is None
    one, grp = page.items
    assert one.attendee_phone == "+971501234567" and not one.is_group and one.account_id == S
    assert grp.is_group
    emu.add_message(S, "971501234567@c.us", "our reply", from_me=True)
    msgs = w.bound(S).list_messages("971501234567@c.us")
    assert [(m.text, m.is_from_us) for m in msgs] == [("hello", False), ("our reply", True)]
    since = msgs[0].sent_at
    assert [m.text for m in w.list_messages("971501234567@c.us", since=since, account_id=S)] == ["our reply"]
    assert w.snapshot_chat_ids(S) == ["971501234567@c.us", "120363@g.us"]


def test_list_messages_needs_a_session(emu) -> None:
    with pytest.raises(Permanent):
        emu.client().list_messages("971501234567@c.us")


def test_lid_chat_unresolved_has_no_attendee(emu) -> None:
    emu.add_chat(S, "2342346230@lid")
    [chat] = emu.client().list_chats(S).items
    assert chat.attendee_provider_id is None and chat.attendee_phone is None  # unmatched -> dropped


# ---------------------------------------------------------------- config / registry


def test_not_configured_without_url_or_key(monkeypatch) -> None:
    with pytest.raises(AdapterNotConfigured):
        WahaClient("", KEY)
    with pytest.raises(AdapterNotConfigured):
        WahaClient(BASE, "")
    with pytest.raises(AdapterNotConfigured):
        WahaClient(BASE, KEY, engine="BAILEYS")
    monkeypatch.setenv("WAHA_API_KEY", "")
    with pytest.raises(AdapterNotConfigured):
        waha_from_env()


def test_config_from_env(monkeypatch) -> None:
    monkeypatch.setenv("WAHA_BASE_URL", "http://localhost:3999")
    monkeypatch.setenv("WAHA_API_KEY", "abc")
    monkeypatch.setenv("WAHA_ENGINE", "noweb")
    w = waha_from_env()
    assert str(w.client._c.base_url) == "http://localhost:3999" and w.client.engine == "NOWEB"
    assert w.platform_limit()["engine"] == "NOWEB"


def test_registered_and_default_for_whatsapp() -> None:
    assert "waha" in registry.implementations("whatsapp_sender")
    assert "waha" in registry.implementations("chat_inbox")
    assert registry.DEFAULTS["whatsapp_sender"] == "waha"
    assert registry.DEFAULTS["linkedin_sender"] == "unipile"
