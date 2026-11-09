"""POST /webhooks/waha: HMAC verification, inbound replies (only OUR chats), session status and the timelock.

Locked rules (guardrail): unsigned or wrongly signed deliveries are rejected; a DubiCars / foreign chat gets
no record; STOP suppresses everywhere; a duplicate delivery is stored once; a logged-out number is paused with
a critical alert; a reach-out timelock stops NEW chats.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from paralax.core.config import Settings
from paralax.db.models import Alert, ForeignThread, Message, SendingAccount
from paralax.domain.lead_states import LeadState
from paralax.domain.suppression import is_suppressed
from paralax.orchestrator.chat_poll import poll_chats
from paralax.orchestrator.waha_events import PAUSED_BY_KEY, TIMELOCK_KEY
from paralax.web.app import create_app
from paralax.web.routes.webhooks import sign
from tests.guardrails.builders import build_world
from tests.unit.waha_emulator import WahaEmulator

pytestmark = pytest.mark.guardrail

SECRET = "test-webhook-secret"  # noqa: S105 - test value
S = "paralax-971509999999"
OUR_CHAT = "971501234567@c.us"  # the lead's number (builders.CONTACT_VALUES["whatsapp"])
DEALER_CHAT = "971555000111@c.us"


@pytest.fixture
def emu() -> WahaEmulator:
    e = WahaEmulator()
    e.sessions[S] = "WORKING"
    return e


@pytest.fixture
def world(factory, clock):
    s = factory()
    w = build_world(s, clock, channel="whatsapp")
    w.account.provider = "waha"
    w.account.provider_account_ref = S
    w.account.health = {"foreign_snapshot_at": clock.now().isoformat(), "foreign_snapshot_count": 1}
    w.thread.provider_thread_id = OUR_CHAT
    w.lead.state = LeadState.CONTACTED.value
    s.add(ForeignThread(channel="whatsapp", provider_account_ref=S, provider_thread_id=DEALER_CHAT, note="x"))
    s.commit()
    yield w
    s.close()


@pytest.fixture
def client(factory, clock, emu):
    app = create_app(
        factory=factory,
        settings=Settings(paralax_env="test", secret_key="test-secret-key-not-for-prod"),  # noqa: S106
        clock=clock,
    )
    app.state.waha = emu.client()
    app.state.waha_webhook_secret = SECRET
    with TestClient(app) as c:
        yield c


def _post(client, event: dict, *, secret: str | None = SECRET, algorithm: str | None = "sha512", sig=None):
    body = json.dumps(event).encode()
    headers = {"content-type": "application/json"}
    if secret is not None:
        headers["X-Webhook-Hmac"] = sig or sign(secret, body)
    if algorithm is not None:
        headers["X-Webhook-Hmac-Algorithm"] = algorithm
    return client.post("/webhooks/waha", content=body, headers=headers)


def _msg_event(
    chat_id: str, text: str, *, mid: str = "false_x_1", from_me: bool = False, ts: int = 0
) -> dict:
    return {
        "id": "evt_" + mid,
        "event": "message",
        "session": S,
        "engine": "GOWS",
        "payload": {
            "id": mid,
            "timestamp": ts or 1_794_211_300,
            "from": chat_id,
            "fromMe": from_me,
            "to": "971509999999@c.us",
            "body": text,
            "hasMedia": False,
        },
    }


def _status_event(status: str, data=None) -> dict:  # type: ignore[no-untyped-def]
    return {"event": "session.status", "session": S, "payload": {"status": status, "data": data}}


def _inbound(factory) -> list[Message]:
    with factory() as s:
        return list(s.scalars(select(Message).where(Message.direction == "in")))


def _account(factory, world) -> SendingAccount:
    with factory() as s:
        return s.get_one(SendingAccount, world.account.id)


# ---------------------------------------------------------------- HMAC


def test_good_signature_accepted(client, world) -> None:
    r = _post(client, _msg_event(OUR_CHAT, "hello"))
    assert r.status_code == 200 and r.json()["ok"] is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"secret": None},  # unsigned
        {"secret": "wrong-secret"},  # signed with another key
        {"sig": "00" * 64},  # garbage signature
        {"algorithm": "sha256"},  # another algorithm
    ],
)
def test_bad_or_missing_signature_rejected_and_nothing_stored(client, world, factory, kwargs) -> None:
    r = _post(client, _msg_event(OUR_CHAT, "STOP"), **kwargs)
    assert r.status_code == 401
    assert _inbound(factory) == []
    with factory() as s:
        assert not is_suppressed(s, person_id=world.person.id)


def test_tampered_body_rejected(client, world, factory) -> None:
    body = json.dumps(_msg_event(OUR_CHAT, "hello")).encode()
    sig = sign(SECRET, body)
    tampered = body.replace(b"hello", b"STOP!")
    r = client.post(
        "/webhooks/waha",
        content=tampered,
        headers={
            "X-Webhook-Hmac": sig,
            "X-Webhook-Hmac-Algorithm": "sha512",
            "content-type": "application/json",
        },
    )
    assert r.status_code == 401 and _inbound(factory) == []


def test_no_key_configured_rejects_everything(client, world, factory) -> None:
    client.app.state.waha_webhook_secret = ""
    r = _post(client, _msg_event(OUR_CHAT, "hello"), secret="")
    assert r.status_code == 503 and _inbound(factory) == []


def test_no_login_and_no_csrf_needed_but_other_posts_still_need_csrf(client, world) -> None:
    assert _post(client, _msg_event(OUR_CHAT, "hi")).status_code == 200
    assert client.post("/logout", data={}).status_code == 403  # CSRF still enforced elsewhere


def test_unknown_session_ignored(client, world, factory) -> None:
    ev = _msg_event(OUR_CHAT, "hello")
    ev["session"] = "someone-else"
    r = _post(client, ev)
    assert r.status_code == 200 and r.json()["ignored"] == "unknown_session"
    assert _inbound(factory) == []


# ---------------------------------------------------------------- inbound


def test_dubicars_and_unknown_chats_store_nothing(client, world, factory) -> None:
    for i, chat in enumerate([DEALER_CHAT, "971555000222@c.us", "120363000@g.us"]):
        r = _post(client, _msg_event(chat, "Is the Patrol still available?", mid=f"false_d_{i}"))
        assert r.status_code == 200 and "ignored" in r.json()
    assert _inbound(factory) == []
    with factory() as s:
        acc = s.get_one(SendingAccount, world.account.id)
        assert acc.status == "active"


def test_reply_on_our_chat_marks_replied_and_locks_company(client, world, factory) -> None:
    r = _post(client, _msg_event(OUR_CHAT, "Sounds interesting, tell me more", mid="false_r_1"))
    assert r.json()["stored"] == 1
    [msg] = _inbound(factory)
    assert msg.lead_id == world.lead.id and msg.thread_id == world.thread.id
    assert msg.provider_message_id == "false_r_1" and msg.body == "Sounds interesting, tell me more"
    with factory() as s:
        from paralax.db.models import CampaignCompany, Lead

        assert s.get_one(Lead, world.lead.id).state == LeadState.REPLIED.value
        assert s.get_one(CampaignCompany, world.cc.id).company_lock_at is not None


def test_our_own_echo_is_skipped(client, world, factory) -> None:
    r = _post(client, _msg_event(OUR_CHAT, "our text", from_me=True))
    assert r.json()["ignored"] == "from_me" and _inbound(factory) == []


def test_stop_via_webhook_suppresses_everywhere(client, world, factory) -> None:
    _post(client, _msg_event(OUR_CHAT, "STOP", mid="false_stop"))
    with factory() as s:
        from paralax.db.models import Lead

        assert s.get_one(Lead, world.lead.id).state == LeadState.DO_NOT_CONTACT.value
        reasons = is_suppressed(s, person_id=world.person.id)
        assert any(r.startswith("suppressed:person") for r in reasons)
        assert is_suppressed(s, contact_values=[("whatsapp", world.cp.value_normalized)])


def test_duplicate_delivery_and_later_poll_store_once(client, world, factory, clock, emu) -> None:
    m = emu.add_message(S, OUR_CHAT, "ok, send details")
    ev = _msg_event(OUR_CHAT, m["body"], mid=m["id"], ts=m["timestamp"])
    assert _post(client, ev).json()["stored"] == 1
    assert _post(client, ev).json()["duplicates"] == 1  # WAHA retried the same delivery
    emu.chats[S] = [{"id": OUR_CHAT}]
    with factory() as s:
        res = poll_chats(s, clock, inbox_for=lambda acc: emu.client().bound(acc.provider_account_ref))
        s.commit()
    assert res["stored"] == 0 and res["duplicates"] == 1  # polling fallback sees it again: still one row
    assert len(_inbound(factory)) == 1


def test_message_ack_marks_delivered(client, world, factory, clock) -> None:
    with factory() as s:
        msg = s.get_one(Message, world.message.id)
        msg.status, msg.sent_at, msg.provider_message_id = "sent", clock.now(), "true_971501234567@c.us_A1"
        s.commit()
    ev = {"event": "message.ack", "session": S, "payload": {"id": "true_971501234567@c.us_A1", "ack": 1}}
    assert _post(client, ev).json()["ignored"] == "not_delivered"
    ev["payload"]["ack"] = 2
    assert _post(client, ev).json()["delivered"] == 1
    with factory() as s:
        assert s.get_one(Message, world.message.id).status == "delivered"


# ---------------------------------------------------------------- session status


def test_scan_qr_code_pauses_with_critical_alert_and_working_resumes(client, world, factory) -> None:
    r = _post(client, _status_event("SCAN_QR_CODE"))
    assert r.json()["session_status"] == "paused"
    acc = _account(factory, world)
    assert acc.status == "paused" and acc.health[PAUSED_BY_KEY] == "SCAN_QR_CODE"
    with factory() as s:
        [alert] = s.scalars(select(Alert).where(Alert.dedupe_key == f"account:{acc.id}:status")).all()
        assert alert.severity == "critical" and alert.resolved_at is None
    _post(client, _status_event("SCAN_QR_CODE"))  # repeat: still one alert
    with factory() as s:
        assert s.scalar(select(func.count(Alert.id))) == 1

    assert _post(client, _status_event("WORKING")).json()["session_status"] == "resumed"
    acc = _account(factory, world)
    assert acc.status == "active" and PAUSED_BY_KEY not in acc.health
    with factory() as s:
        assert s.scalars(select(Alert)).one().resolved_at is not None


@pytest.mark.parametrize("status", ["FAILED", "STOPPED"])
def test_failed_or_logged_out_pauses(client, world, factory, status) -> None:
    _post(client, _status_event(status))
    assert _account(factory, world).status == "paused"


def test_working_does_not_resume_a_manually_paused_number(client, world, factory) -> None:
    with factory() as s:
        s.get_one(SendingAccount, world.account.id).status = "paused"
        s.commit()
    _post(client, _status_event("SCAN_QR_CODE"))
    _post(client, _status_event("WORKING"))
    assert _account(factory, world).status == "paused"


def test_timelock_rests_new_chats_with_warning(client, world, factory, clock) -> None:
    ends = int((clock.now() + timedelta(hours=10)).timestamp())
    data = {"reachoutTimelock": {"isActive": True, "timeEnforcementEnds": ends, "enforcementType": "x"}}
    _post(client, _status_event("WORKING", data))
    acc = _account(factory, world)
    assert acc.status == "active" and acc.health[TIMELOCK_KEY]
    with factory() as s:
        alert = s.scalars(select(Alert).where(Alert.kind == "account_timelock")).one()
        assert alert.severity == "warning"
        # gate: a NEW chat from this number is blocked; a reply in our existing chat is not
        from paralax.db.models import Thread
        from paralax.orchestrator.gates import runner

        msg = s.get_one(Message, world.message.id)
        report = runner.run_send_gates(s, msg, clock=clock)
        assert "health:reachout_timelock" not in [b.reason for b in report.blocks]
        s.get_one(Thread, world.thread.id).provider_thread_id = ""
        s.flush()
        report = runner.run_send_gates(s, msg, clock=clock)
        assert "health:reachout_timelock" in [b.reason for b in report.blocks]
        s.rollback()
    # lifted
    _post(client, _status_event("WORKING", {"reachoutTimelock": {"isActive": False}}))
    assert TIMELOCK_KEY not in _account(factory, world).health
