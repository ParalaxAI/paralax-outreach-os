"""Meta WhatsApp Cloud API: the client's error mapping and payloads (against a mock transport, never Meta),
and
``/webhooks/whatsapp-cloud``: signature check, the subscription handshake, and the shared rules (only OUR
chats
are kept, STOP suppresses everywhere, a redelivery is stored once)."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paralax.adapters.capabilities.chat import WhatsAppSender
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.whatsapp_cloud import CloudClient, WhatsAppCloud
from paralax.adapters.registry import get_adapter
from paralax.core.config import Settings
from paralax.db.models import ForeignThread, Message
from paralax.domain.lead_states import LeadState
from paralax.domain.suppression import is_suppressed
from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable
from paralax.web.app import create_app
from paralax.web.routes.whatsapp_cloud import sign
from tests.guardrails.builders import build_world

PNID = "109876543210987"
APP_SECRET = "test-app-secret"  # noqa: S105 - test value
VERIFY = "test-verify-token"
OUR_WA = "971501234567"  # the lead's number (builders.CONTACT_VALUES["whatsapp"])
OTHER_WA = "971555000111"


# ---------------------------------------------------------------- the client


def _adapter(handler, **kw) -> WhatsAppCloud:  # type: ignore[no-untyped-def]
    client = CloudClient("tok-default", transport=httpx.MockTransport(handler), **kw)
    return WhatsAppCloud(client)


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"messages": [{"id": "wamid.ABC"}], "contacts": [{"wa_id": OUR_WA}]})


def _err(status: int, code: int, message: str = "x"):  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": message, "code": code}})

    return handler


def test_the_adapter_meets_the_sender_contract() -> None:
    assert isinstance(_adapter(_ok), WhatsAppSender)


def test_a_text_message_is_posted_to_the_phone_number_with_the_bearer_token() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"], seen["auth"] = request.url.path, request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return _ok(request)

    sent = _adapter(handler).start_chat(PNID, "+971 50 123 4567", "Hello there")
    assert seen["path"] == f"/v23.0/{PNID}/messages" and seen["auth"] == "Bearer tok-default"
    assert seen["body"]["to"] == OUR_WA and seen["body"]["type"] == "text"
    assert seen["body"]["text"] == {"body": "Hello there", "preview_url": False}
    assert sent.chat_id == OUR_WA + "@c.us" and sent.message_id == "wamid.ABC"


def test_a_client_number_uses_its_own_token() -> None:
    tokens: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        tokens.append(request.headers["authorization"])
        return _ok(request)

    client = CloudClient(
        "tok-default", account_tokens={"555": "tok-client"}, transport=httpx.MockTransport(handler)
    )
    adapter = WhatsAppCloud(client)
    adapter.send_in_chat(OUR_WA + "@c.us", "hi", account_id="555")
    adapter.send_in_chat(OUR_WA + "@c.us", "hi", account_id=PNID)
    assert tokens == ["Bearer tok-client", "Bearer tok-default"]


def test_a_template_carries_its_name_language_and_parameters() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return _ok(request)

    _adapter(handler).send_template(
        PNID, "+971501234567", "enquiry_followup", language="en", body_params=["Ali"]
    )
    assert seen["type"] == "template" and seen["template"]["name"] == "enquiry_followup"
    assert seen["template"]["language"] == {"code": "en"}
    assert seen["template"]["components"][0]["parameters"] == [{"type": "text", "text": "Ali"}]


def test_a_closed_window_says_a_template_is_required() -> None:
    with pytest.raises(Permanent, match="template"):
        _adapter(_err(400, 131047, "Re-engagement message")).start_chat(PNID, "+971501234567", "hi")


@pytest.mark.parametrize(
    ("status", "code", "exc"),
    [
        (401, 190, ChannelProblem),  # token expired
        (403, 10, ChannelProblem),  # permission
        (400, 131048, ChannelProblem),  # spam rate limit: rest the number
        (400, 133010, ChannelProblem),  # number not registered
        (429, 130429, Retryable),  # throughput
        (400, 131056, Retryable),  # pair rate limit
        (400, 131030, Permanent),  # recipient not allowed
        (400, 131026, Permanent),  # undeliverable
        (400, 132001, Permanent),  # template does not exist
        (502, 0, OutcomeUnknown),  # a send that may have gone out: never resent blindly
        (503, 0, Retryable),
    ],
)
def test_meta_errors_map_to_our_error_types(status: int, code: int, exc: type[Exception]) -> None:
    with pytest.raises(exc):
        _adapter(_err(status, code)).start_chat(PNID, "+971501234567", "hi")


def test_an_empty_message_and_a_bad_number_are_refused_before_any_call() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request should be made")

    a = _adapter(boom)
    with pytest.raises(Permanent):
        a.start_chat(PNID, "+971501234567", "   ")
    with pytest.raises(Permanent):
        a.start_chat(PNID, "not a number", "hi")


def _info(status: str, quality: str = "GREEN", tier: str = "TIER_250"):  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"status": status, "quality_rating": quality, "messaging_limit_tier": tier}
        )

    return handler


def test_account_status_follows_meta_status_and_quality() -> None:
    assert _adapter(_info("CONNECTED")).account_status(PNID).ok
    red = _adapter(_info("CONNECTED", "RED")).account_status(PNID)
    assert not red.ok and "RED" in red.reason  # fail closed on a red number
    assert _adapter(_info("DISCONNECTED")).account_status(PNID).status == "disconnected"
    assert _adapter(_err(401, 190)).account_status(PNID).status == "needs_reconnect"


def test_the_messaging_tier_is_read_from_meta() -> None:
    assert _adapter(_info("CONNECTED", tier="TIER_1K")).new_chat_limit(PNID) == 1000
    assert _adapter(_info("CONNECTED", tier="TIER_UNLIMITED")).new_chat_limit(PNID) is None


def test_there_is_no_chat_list_to_poll() -> None:
    a = _adapter(_ok)
    assert a.list_chats(PNID).items == [] and a.snapshot_chat_ids(PNID) == [] and a.list_messages("x") == []


def test_without_a_token_the_adapter_is_not_configured(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("WHATSAPP_CLOUD_ACCESS_TOKEN", "")
    monkeypatch.setenv("WHATSAPP_CLOUD_ACCOUNT_TOKENS", "")
    with pytest.raises(AdapterNotConfigured):
        get_adapter("whatsapp_sender", "cloud")


# ---------------------------------------------------------------- the webhook


@pytest.fixture
def world(factory, clock):
    s = factory()
    w = build_world(s, clock, channel="whatsapp")
    w.account.provider = "cloud"
    w.account.provider_account_ref = PNID
    w.account.health = {"foreign_snapshot_at": clock.now().isoformat(), "foreign_snapshot_count": 0}
    w.thread.provider_thread_id = OUR_WA + "@c.us"
    w.lead.state = LeadState.CONTACTED.value
    s.add(
        ForeignThread(
            channel="whatsapp", provider_account_ref=PNID, provider_thread_id=OTHER_WA + "@c.us", note="x"
        )
    )
    s.commit()
    yield w
    s.close()


@pytest.fixture
def client(factory, clock):
    app = create_app(
        factory=factory,
        settings=Settings(paralax_env="test", secret_key="test-secret-key-not-for-prod"),  # noqa: S106
        clock=clock,
    )
    app.state.whatsapp_cloud_app_secret = APP_SECRET
    app.state.whatsapp_cloud_verify_token = VERIFY
    with TestClient(app) as c:
        yield c


def _delivery(*, messages=None, statuses=None, pnid: str = PNID) -> dict:  # type: ignore[no-untyped-def]
    value: dict = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": pnid}}
    if messages is not None:
        value["messages"] = messages
    if statuses is not None:
        value["statuses"] = statuses
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "waba", "changes": [{"field": "messages", "value": value}]}],
    }


def _text(frm: str, body: str, mid: str = "wamid.IN1") -> dict:
    return {"from": frm, "id": mid, "timestamp": "1794211300", "type": "text", "text": {"body": body}}


def _post(client, event: dict, *, secret: str | None = APP_SECRET, sig: str | None = None):  # type: ignore
    body = json.dumps(event).encode()
    headers = {"content-type": "application/json"}
    if secret is not None:
        headers["X-Hub-Signature-256"] = sig or sign(secret, body)
    return client.post("/webhooks/whatsapp-cloud", content=body, headers=headers)


def _inbound(factory) -> list[Message]:  # type: ignore[no-untyped-def]
    with factory() as s:
        return list(s.scalars(select(Message).where(Message.direction == "in")))


def test_the_handshake_echoes_the_challenge_only_for_the_right_token(client) -> None:
    ok = client.get(
        "/webhooks/whatsapp-cloud",
        params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "12345"},
    )
    assert ok.status_code == 200 and ok.text == "12345"
    bad = client.get(
        "/webhooks/whatsapp-cloud",
        params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "12345"},
    )
    assert bad.status_code == 403


@pytest.mark.parametrize("kwargs", [{"secret": None}, {"secret": "wrong"}, {"sig": "sha256=" + "00" * 32}])
def test_unsigned_or_wrongly_signed_deliveries_are_rejected_and_nothing_is_stored(
    client, world, factory, kwargs
) -> None:
    r = _post(client, _delivery(messages=[_text(OUR_WA, "STOP")]), **kwargs)
    assert r.status_code == 401 and _inbound(factory) == []


def test_no_app_secret_configured_rejects_everything(client, world, factory) -> None:
    client.app.state.whatsapp_cloud_app_secret = ""
    assert _post(client, _delivery(messages=[_text(OUR_WA, "hi")])).status_code == 503


def test_a_reply_on_our_chat_marks_the_lead_replied(client, world, factory) -> None:
    r = _post(client, _delivery(messages=[_text(OUR_WA, "Sounds interesting, tell me more")]))
    assert r.json()["stored"] == 1
    [msg] = _inbound(factory)
    assert msg.lead_id == world.lead.id and msg.body == "Sounds interesting, tell me more"
    assert msg.provider_message_id == "wamid.IN1"
    with factory() as s:
        from paralax.db.models import Lead

        assert s.get_one(Lead, world.lead.id).state == LeadState.REPLIED.value


def test_a_chat_we_did_not_start_stores_nothing(client, world, factory) -> None:
    for number in (OTHER_WA, "971500000000"):  # a foreign chat and a stranger
        r = _post(client, _delivery(messages=[_text(number, "hello?", mid=f"wamid.{number}")]))
        assert r.status_code == 200
    assert _inbound(factory) == []


def test_stop_suppresses_the_person_everywhere(client, world, factory) -> None:
    _post(client, _delivery(messages=[_text(OUR_WA, "STOP", mid="wamid.STOP")]))
    with factory() as s:
        from paralax.db.models import Lead

        assert s.get_one(Lead, world.lead.id).state == LeadState.DO_NOT_CONTACT.value
        assert is_suppressed(s, person_id=world.person.id)


def test_a_redelivery_is_stored_once(client, world, factory) -> None:
    event = _delivery(messages=[_text(OUR_WA, "ok, send details", mid="wamid.DUP")])
    assert _post(client, event).json()["stored"] == 1
    assert _post(client, event).json()["duplicates"] == 1
    assert len(_inbound(factory)) == 1


def test_a_voice_note_is_still_seen_as_a_reply(client, world, factory) -> None:
    voice = {
        "from": OUR_WA,
        "id": "wamid.V1",
        "timestamp": "1794211300",
        "type": "audio",
        "audio": {"id": "m1"},
    }
    _post(client, _delivery(messages=[voice]))
    assert _inbound(factory)[0].body == "[audio]"


def test_an_unknown_phone_number_id_is_ignored(client, world, factory) -> None:
    r = _post(client, _delivery(messages=[_text(OUR_WA, "hi")], pnid="999"))
    assert r.status_code == 200 and _inbound(factory) == []


def test_a_delivered_status_marks_our_message_delivered(client, world, factory) -> None:
    with factory() as s:
        m = s.get_one(Message, world.message.id)
        m.provider_message_id, m.status, m.direction, m.sending_account_id = (
            "wamid.OUT1",
            "sent",
            "out",
            world.account.id,
        )
        s.commit()
    r = _post(client, _delivery(statuses=[{"id": "wamid.OUT1", "status": "delivered"}]))
    assert r.json()["delivered"] == 1
    with factory() as s:
        assert s.get_one(Message, world.message.id).status == "delivered"
