"""Locked rules for WhatsApp numbers on WAHA: never send from a PARALAX_NEVER_SEND_FROM number (the DubiCars
number), never send from a check-only number, a reach-out timelock stops new chats, and the health check
pauses and resumes a WAHA number from its session status."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.db.models import Alert
from paralax.orchestrator import pools
from paralax.orchestrator.account_health import check_account, check_all
from paralax.orchestrator.chat_poll import poll_chats
from paralax.orchestrator.waha_events import PAUSED_BY_KEY, TIMELOCK_KEY
from tests.guardrails.builders import assert_blocked, assert_passes, build_world
from tests.unit.waha_emulator import WahaEmulator

pytestmark = pytest.mark.guardrail

S = "paralax-971509999999"


@pytest.fixture
def wa(session, clock):
    w = build_world(session, clock, channel="whatsapp")
    w.account.provider = "waha"
    w.account.provider_account_ref = S
    session.flush()
    return w


@pytest.fixture
def emu() -> WahaEmulator:
    e = WahaEmulator()
    e.sessions[S] = "WORKING"
    return e


# ---------------------------------------------------------------- never send from


def test_baseline_waha_account_passes(wa, monkeypatch) -> None:
    monkeypatch.setenv("PARALAX_NEVER_SEND_FROM", "+971555000000")
    assert_passes(wa.run())


@pytest.mark.parametrize("listed", ["+971509999999", "00971 50 999 9999", "+971555000000, +971509999999"])
def test_never_send_from_number_blocked_at_gate(wa, monkeypatch, listed) -> None:
    monkeypatch.setenv("PARALAX_NEVER_SEND_FROM", listed)
    assert_blocked(wa.run(), "health", "health:never_send_from_this_number")


def test_never_send_from_number_never_chosen_by_pool(wa, monkeypatch) -> None:
    monkeypatch.setenv("PARALAX_NEVER_SEND_FROM", "+971509999999")
    assert pools.headroom(wa.session, wa.account, wa.now) == 0
    assert pools.choose_account(wa.session, channel="whatsapp", lead_id=wa.other_lead.id, now=wa.now) is None


# ---------------------------------------------------------------- check-only numbers


def test_check_only_number_never_sends(wa) -> None:
    wa.account.config = {"roles": ["check"]}
    wa.session.flush()
    assert_blocked(wa.run(), "health", "health:account_not_for_sending")
    assert pools.headroom(wa.session, wa.account, wa.now) == 0
    assert pools.choose_account(wa.session, channel="whatsapp", lead_id=wa.other_lead.id, now=wa.now) is None
    assert pools.choose_account(wa.session, channel="whatsapp", lead_id=wa.lead.id, now=wa.now) is None


# ---------------------------------------------------------------- reach-out timelock


def test_timelock_blocks_new_chats_only(wa) -> None:
    wa.account.health = {TIMELOCK_KEY: (wa.now + timedelta(hours=5)).isoformat()}
    wa.session.flush()
    assert_passes(wa.run())  # a message in our existing chat still goes
    wa.thread.provider_thread_id = ""
    assert_blocked(wa.run(), "health", "health:reachout_timelock", also=("target",))
    # the pool doesn't pick this number for a lead without a chat on it
    assert pools.choose_account(wa.session, channel="whatsapp", lead_id=wa.other_lead.id, now=wa.now) is None


def test_expired_timelock_no_longer_blocks(wa) -> None:
    wa.account.health = {TIMELOCK_KEY: (wa.now - timedelta(minutes=1)).isoformat()}
    wa.thread.provider_thread_id = ""
    wa.session.flush()
    assert "health:reachout_timelock" not in [b.reason for b in wa.run().blocks]


# ---------------------------------------------------------------- health check through WAHA


def test_health_check_pauses_on_scan_qr_and_resumes_on_working(wa, emu) -> None:
    sender = emu.client()
    emu.sessions[S] = "SCAN_QR_CODE"
    out = check_account(wa.session, wa.account, clock=wa.clock, sender=sender)
    assert out["provider"] == "needs_reconnect" and wa.account.status == "paused"
    assert wa.account.health[PAUSED_BY_KEY]
    alert = wa.session.scalars(
        select(Alert).where(Alert.dedupe_key == f"account:{wa.account.id}:status")
    ).one()
    assert alert.severity == "critical" and "QR code" in alert.message

    emu.sessions[S] = "WORKING"
    check_account(wa.session, wa.account, clock=wa.clock, sender=sender)
    assert wa.account.status == "active" and PAUSED_BY_KEY not in wa.account.health


def test_health_check_records_timelock(wa, emu) -> None:
    emu.timelocks[S] = {
        "isActive": True,
        "timeEnforcementEnds": int((wa.now + timedelta(hours=3)).timestamp()),
    }
    check_account(wa.session, wa.account, clock=wa.clock, sender=emu.client())
    assert wa.account.status == "active" and wa.account.health[TIMELOCK_KEY]
    assert (
        wa.session.scalars(select(Alert).where(Alert.kind == "account_timelock")).one().severity == "warning"
    )
    emu.timelocks[S] = {"isActive": False}
    check_account(wa.session, wa.account, clock=wa.clock, sender=emu.client())
    assert TIMELOCK_KEY not in wa.account.health


def test_connecting_number_is_left_to_the_connect_flow(wa, emu) -> None:
    wa.account.status = "connecting"
    emu.sessions[S] = "SCAN_QR_CODE"
    emu.add_chat(S, "971555000111@c.us", text="dealer chat")
    wa.session.flush()
    check_all(wa.session, wa.clock, sender_for=lambda acc: emu.client())
    assert wa.account.status == "connecting"  # not paused while the admin scans the QR
    res = poll_chats(wa.session, wa.clock, inbox_for=lambda acc: emu.client().bound(S))
    assert res["accounts"] == 0  # no snapshot before WORKING
    assert not (wa.account.health or {}).get("foreign_snapshot_at")


def test_never_send_number_refused_by_cli(monkeypatch, capsys) -> None:
    from paralax import cli

    monkeypatch.setenv("PARALAX_NEVER_SEND_FROM", "+971555000111")
    code = cli.main(
        [
            "add-chat-account",
            "--channel",
            "whatsapp",
            "--address",
            "+971555000111",
            "--name",
            "DubiCars",
            "--provider-account-ref",
            "x",
        ]
    )
    assert code == 2 and "never-send-from" in capsys.readouterr().err  # refused before any DB access
