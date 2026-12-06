"""`paralax whatsapp-test`: real WhatsApp tests go to the owner's own phone and nowhere else."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.db.models import Event, SendingAccount
from paralax.orchestrator import owner_test
from tests.agents.proxy_researcher.ms_world import build_ms_world

pytestmark = pytest.mark.guardrail
OWNER = "+971 50 777 8888"
OWNER_E164 = "+971507778888"


def _world(session):
    w = build_ms_world(session)  # has the dedicated mystery-shop number (fake provider), Tue 10:30 Dubai
    out = SendingAccount(
        pool_id=w.pool.id,
        channel="whatsapp",
        provider="fake",
        address="+971500000011",
        provider_account_ref="paralax-out-1",
        config={"roles": ["send"]},
        status="active",
        current_daily_volume=10,
    )
    session.add(out)
    session.flush()
    w.fake.add_account("paralax-out-1")
    return w, out


def _settings(number=OWNER):
    return SimpleNamespace(owner_test_whatsapp=number)


def test_outreach_test_goes_only_to_the_owner_number_from_the_outreach_number(session) -> None:
    w, out = _world(session)
    got = owner_test.send(session, kind="outreach", settings=_settings(), clock=w.clock, sender=w.fake)
    assert got["account_id"] == out.id and got["to"] == "…8888"
    (chat,) = [c for c in w.fake.chats.values() if c.account_id == "paralax-out-1"]
    assert OWNER_E164.lstrip("+") in chat.attendee_provider_id
    assert "STOP" not in got["text"]  # owner, 6 Dec 2026: no opt-out line on any message
    ev = session.scalars(select(Event).where(Event.type == owner_test.EVENT)).one()
    assert OWNER_E164 not in str(ev.payload)  # the number is not copied into the log


def test_mystery_shop_test_uses_only_the_dedicated_number(session) -> None:
    w, _ = _world(session)
    got = owner_test.send(session, kind="mystery_shop", settings=_settings(), clock=w.clock, sender=w.fake)
    assert got["account_id"] == w.account.id


@pytest.mark.parametrize("number", ["", "not a number"])
def test_no_owner_number_no_send(session, number) -> None:
    w, _ = _world(session)
    with pytest.raises(owner_test.OwnerTestRefused):
        owner_test.send(session, kind="outreach", settings=_settings(number), clock=w.clock, sender=w.fake)
    assert w.fake.chats == {}


def test_no_connected_outreach_number_no_send(session) -> None:
    w = build_ms_world(session)  # only the mystery-shop number: it never sends outreach tests
    with pytest.raises(owner_test.OwnerTestRefused, match="no connected outreach"):
        owner_test.send(session, kind="outreach", settings=_settings(), clock=w.clock, sender=w.fake)


def test_weekend_stop_and_daily_cap(session) -> None:
    from paralax.domain.suppression import suppress

    w, _ = _world(session)
    for _ in range(owner_test.MAX_PER_DAY):
        owner_test.send(session, kind="outreach", settings=_settings(), clock=w.clock, sender=w.fake)
    with pytest.raises(owner_test.OwnerTestRefused, match="already"):
        owner_test.send(session, kind="outreach", settings=_settings(), clock=w.clock, sender=w.fake)
    w.clock.set(w.clock.now() + timedelta(days=4))  # Saturday
    with pytest.raises(owner_test.OwnerTestRefused, match="weekend"):
        owner_test.send(session, kind="outreach", settings=_settings(), clock=w.clock, sender=w.fake)
    w.clock.set(w.clock.now() + timedelta(days=2))  # Monday
    suppress(session, type="whatsapp", value=OWNER_E164, reason="stop", clock=w.clock)
    with pytest.raises(owner_test.OwnerTestRefused, match="do-not-contact"):
        owner_test.send(session, kind="outreach", settings=_settings(), clock=w.clock, sender=w.fake)


def test_replies_are_read_back(session) -> None:
    w, _ = _world(session)
    got = owner_test.send(session, kind="outreach", settings=_settings(), clock=w.clock, sender=w.fake)
    w.fake.receive(got["chat_id"], "Got it, works")
    rows = owner_test.replies(session, clock=w.clock, sender=w.fake)
    assert [r["text"] for r in rows] == ["Got it, works"] and rows[0]["kind"] == "outreach"
