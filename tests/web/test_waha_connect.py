"""Accounts → "Connect a WhatsApp number" (WAHA): admin only, QR served by our server, never-send numbers
refused, check-only numbers, and the first-connect snapshot when the session reaches WORKING."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import AccountPool, ForeignThread, SendingAccount
from tests.unit.waha_emulator import KEY, PNG, WahaEmulator
from tests.web.helpers import post

pytestmark = pytest.mark.guardrail

PHONE = "+971 50 777 8888"
SESSION = "paralax-971507778888"


@pytest.fixture
def emu(app) -> WahaEmulator:
    e = WahaEmulator()
    app.state.waha = e.client()
    return e


def _connect(client, **data):  # type: ignore[no-untyped-def]
    form = {"display_name": "Paralax sales 1", "phone": PHONE, "role": "send", **data}
    return post(client, "/accounts/connect", form, page="/accounts/connect")


def _accounts(factory) -> list[SendingAccount]:
    with factory() as s:
        return list(s.scalars(select(SendingAccount)))


def test_admin_only(member_client, emu, factory) -> None:
    assert member_client.get("/accounts/connect").status_code == 403
    r = post(
        member_client, "/accounts/connect", {"display_name": "x", "phone": PHONE, "role": "send"}, page="/"
    )
    assert r.status_code == 403
    assert _accounts(factory) == [] and emu.sessions == {}
    assert 'href="/accounts/connect"' not in member_client.get("/accounts").text


def test_connect_flow_shows_qr_from_our_server(admin_client, emu, factory) -> None:
    assert 'href="/accounts/connect"' in admin_client.get("/accounts").text
    page = admin_client.get("/accounts/connect")
    assert page.status_code == 200 and "Only checks numbers" in page.text

    r = _connect(admin_client)
    assert r.status_code == 303
    [acc] = _accounts(factory)
    assert r.headers["location"] == f"/accounts/{acc.id}/connect"
    assert acc.provider == "waha" and acc.status == "connecting" and acc.address == "+971507778888"
    assert acc.provider_account_ref == SESSION and acc.config == {"roles": ["send"]}
    assert emu.sessions[SESSION] == "SCAN_QR_CODE"

    status = admin_client.get(r.headers["location"])
    assert status.status_code == 200
    html = status.text
    assert f'src="/accounts/{acc.id}/qr.png"' in html
    assert '<meta http-equiv="refresh" content="5">' in html
    assert "Waiting for the QR code to be scanned" in html
    assert KEY not in html and "waha.test" not in html  # the browser never sees WAHA or its key

    qr = admin_client.get(f"/accounts/{acc.id}/qr.png")
    assert qr.status_code == 200 and qr.content == PNG and qr.headers["content-type"] == "image/png"
    assert "no-store" in qr.headers["cache-control"]
    assert KEY not in qr.headers.values()


def test_qr_and_status_are_admin_only(member_client, emu, factory) -> None:
    with factory() as s:
        pool = AccountPool(channel="whatsapp", name="WhatsApp pool")
        s.add(pool)
        s.flush()
        acc = SendingAccount(
            pool_id=pool.id,
            channel="whatsapp",
            provider="waha",
            address="+971507778888",
            provider_account_ref=SESSION,
            status="connecting",
        )
        s.add(acc)
        s.commit()
    emu.sessions[SESSION] = "SCAN_QR_CODE"
    assert member_client.get(f"/accounts/{acc.id}/qr.png").status_code == 403
    assert member_client.get(f"/accounts/{acc.id}/connect").status_code == 403


def test_scan_completes_with_foreign_snapshot(admin_client, emu, factory) -> None:
    _connect(admin_client)
    [acc] = _accounts(factory)
    # chats already on the phone (e.g. a DubiCars dealer) appear once linked
    emu.add_chat(SESSION, "971555000111@c.us", text="Is the Patrol available?")
    emu.sessions[SESSION] = "WORKING"
    html = admin_client.get(f"/accounts/{acc.id}/connect").text
    assert "Connected" in html and "http-equiv" not in html
    [acc] = _accounts(factory)
    assert acc.status == "active" and acc.health["foreign_snapshot_at"]
    with factory() as s:
        foreign = s.scalars(select(ForeignThread.provider_thread_id)).all()
    assert foreign == ["971555000111@c.us"]


def test_never_send_number_refused_at_connect(admin_client, emu, factory, monkeypatch) -> None:
    monkeypatch.setenv("PARALAX_NEVER_SEND_FROM", "+971555000000,+971507778888")
    r = _connect(admin_client)
    assert r.status_code == 400 and "never-send-from" in r.text
    assert _accounts(factory) == [] and emu.sessions == {}  # no WAHA session was even created


def test_check_only_number(admin_client, emu, factory) -> None:
    _connect(admin_client, role="check")
    [acc] = _accounts(factory)
    assert acc.config == {"roles": ["check"]} and acc.current_daily_volume == 0
    with factory() as s:
        assert s.get_one(AccountPool, acc.pool_id).name == "WhatsApp number checkers"


@pytest.mark.parametrize(
    ("data", "words"),
    [
        ({"phone": "12"}, "not a valid phone number"),
        ({"display_name": " "}, "whose number"),
        ({"role": "both"}, "what the number is for"),
    ],
)
def test_bad_input(admin_client, emu, factory, data, words) -> None:
    r = _connect(admin_client, **data)
    assert r.status_code == 400 and words in r.text
    assert _accounts(factory) == []


def test_already_connected_number_refused(admin_client, emu, factory) -> None:
    _connect(admin_client)
    emu.sessions[SESSION] = "WORKING"
    [acc] = _accounts(factory)
    admin_client.get(f"/accounts/{acc.id}/connect")
    r = _connect(admin_client)
    assert r.status_code == 400 and "already connected" in r.text


def test_waha_not_configured(admin_client, app, factory, monkeypatch) -> None:
    app.state.waha = None
    monkeypatch.setenv("WAHA_API_KEY", "")
    assert "WAHA isn't set up yet" in admin_client.get("/accounts/connect").text
    r = _connect(admin_client)
    assert r.status_code == 503 and _accounts(factory) == []
