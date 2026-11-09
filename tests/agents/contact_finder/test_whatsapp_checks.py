"""The WhatsApp check's own budget (owner decision 10 Nov 2026): checker preference, daily cap, random gaps,
cache reuse (live and not-live) with expiry, errors never cached, and the WAHA implementation's contract."""

from __future__ import annotations

import random

import pytest

from paralax.adapters.capabilities.whatsapp_check import WhatsAppCheck
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.whatsapp_check_fake import FakeWhatsAppChecker
from paralax.core.clock import FrozenClock
from paralax.db.models import WhatsAppNumberCheck
from paralax.orchestrator.whatsapp_checks import (
    CheckerConfig,
    PacedWhatsAppChecker,
    WhatsAppCheckDeferred,
    checker_config,
)
from tests.agents.contact_finder.world import NOW, whatsapp_account

CFG = CheckerConfig.from_mapping({})


def _paced(session, clock, inner=None, cfg=CFG):  # noqa: ANN001, ANN202
    return PacedWhatsAppChecker(
        inner or FakeWhatsAppChecker(clock=clock),
        implementation="fake",
        session=session,
        clock=clock,
        config=cfg,
        rng=random.Random(7),  # noqa: S311 - deterministic test gaps
    )


def test_defaults_carry_the_owner_numbers() -> None:
    cfg = checker_config()
    assert (cfg.cap, cfg.gap_min, cfg.gap_max, cfg.cache_days, cfg.min_age_hours) == (50, 20, 60, 90, 24)
    assert cfg.prefer_check_only and cfg.fallback_to_sending


def test_check_only_account_is_preferred(session) -> None:
    clock = FrozenClock(NOW)
    whatsapp_account(session, address="+971500000001", now=NOW)  # sending number
    dual = whatsapp_account(session, address="+971500000002", roles=["send", "check"], now=NOW)
    only = whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)
    res = _paced(session, clock).check("+971501110000")
    assert res.live is True and res.account_id == only.id
    clock.advance(seconds=61)
    session.query(WhatsAppNumberCheck).delete()
    only.status = "paused"
    assert _paced(session, clock).check("+971501110001").account_id == dual.id


def test_sending_number_only_when_no_checker_exists(session) -> None:
    clock = FrozenClock(NOW)
    sender = whatsapp_account(session, address="+971500000001", now=NOW)
    assert _paced(session, clock).check("+971501110000").account_id == sender.id
    checker = whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)
    checker.status = "paused"  # a checker exists (even if unusable): never fall back to the sender
    clock.advance(seconds=61)
    with pytest.raises(WhatsAppCheckDeferred) as exc:
        _paced(session, clock).check("+971501110001")
    assert exc.value.reason == "no_checker_account"


def test_fresh_accounts_are_not_used(session) -> None:
    clock = FrozenClock(NOW)
    whatsapp_account(session, address="+971500000003", roles=["check"], age_hours=2, now=NOW)
    with pytest.raises(WhatsAppCheckDeferred):
        _paced(session, clock).check("+971501110000")


def test_random_gap_between_checks(session) -> None:
    clock = FrozenClock(NOW)
    whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)
    paced = _paced(session, clock)
    paced.check("+971501110000")
    row = session.query(WhatsAppNumberCheck).one()
    gap = (row.next_allowed_at - row.checked_at).total_seconds()
    assert 20 <= gap <= 60
    with pytest.raises(WhatsAppCheckDeferred) as exc:
        paced.check("+971501110001")
    assert exc.value.reason == "gap" and exc.value.retry_at == row.next_allowed_at
    clock.advance(seconds=gap + 0.1)
    assert paced.check("+971501110001").live is True


def test_daily_cap_per_checker_then_wait_for_tomorrow(session) -> None:
    clock = FrozenClock(NOW)
    whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)
    sender = whatsapp_account(session, address="+971500000001", now=NOW)
    cfg = CheckerConfig.from_mapping({"max_checks_per_checker_per_day": 3})
    paced = _paced(session, clock, cfg=cfg)
    for i in range(3):
        assert paced.check(f"+97150111000{i}").account_id != sender.id
        clock.advance(seconds=61)
    with pytest.raises(WhatsAppCheckDeferred) as exc:
        paced.check("+971501110009")
    assert exc.value.reason == "cap_reached" and exc.value.retry_at > clock.now()
    assert session.query(WhatsAppNumberCheck).filter_by(sending_account_id=sender.id).count() == 0
    clock.advance(hours=24)
    assert paced.check("+971501110009").live is True


def test_cache_reuses_live_and_not_live_answers_until_expiry(session) -> None:
    clock = FrozenClock(NOW)
    acct = whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)
    inner = FakeWhatsAppChecker({"+971501110000": {"result": "not_found"}}, clock=clock)
    paced = _paced(session, clock, inner)
    first = paced.check("+971501110000")
    assert first.live is False and not first.cached
    clock.advance(seconds=61)
    again = paced.check("050 111 0000")  # same number, other format
    assert again.live is False and again.cached and again.account_id == acct.id
    assert inner.calls == ["+971501110000"]  # never checked twice
    row = session.query(WhatsAppNumberCheck).one()
    assert row.number_hash and "971501110000" not in row.number_hash  # hashed, never the number
    clock.advance(days=91)
    paced.check("+971501110000")
    assert len(inner.calls) == 2  # re-checked only after the 90-day expiry


def test_errors_are_never_cached_but_count_against_the_cap(session) -> None:
    clock = FrozenClock(NOW)
    whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)

    class Boom:
        name = "boom"
        calls = 0

        def check(self, number, *, account=None):  # noqa: ANN001, ANN201
            Boom.calls += 1
            raise TimeoutError("slow")

    paced = _paced(session, clock, Boom())
    res = paced.check("+971501110000")
    assert res.live is None and res.error == "TimeoutError"
    clock.advance(seconds=61)
    paced.check("+971501110000")
    assert Boom.calls == 2
    assert session.query(WhatsAppNumberCheck).filter_by(status="error").count() == 2


def test_waha_check_uses_check_number_and_is_not_configured_without_it(session, monkeypatch) -> None:
    from paralax.adapters.impl import whatsapp_check_waha as mod
    from paralax.adapters.registry import AdapterContext

    clock = FrozenClock(NOW)
    acct = whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)
    impl = mod.WahaWhatsAppChecker(
        AdapterContext(capability="whatsapp_check", implementation="waha", session=session, clock=clock)
    )
    with pytest.raises(AdapterNotConfigured):
        impl.check("+971501110000")  # no account chosen

    seen = []

    class Transport:
        def check_number(self, waha_session, phone):  # noqa: ANN001, ANN201
            seen.append((waha_session, phone))
            return phone.endswith("0")

    monkeypatch.setattr(mod.WahaWhatsAppChecker, "_transport", lambda self: Transport().check_number)
    assert impl.check("+971501110000", account=acct).live is True
    assert impl.check("+971501110001", account=acct).live is False
    assert seen[0] == ("paralax-971500000003", "+971501110000")

    class NoMethod:
        pass

    monkeypatch.undo()  # the real _transport again, with a transport that lacks check_number
    monkeypatch.setattr("paralax.adapters.registry.get_adapter", lambda *a, **k: NoMethod())
    with pytest.raises(AdapterNotConfigured):
        impl.check("+971501110000", account=acct)


def test_registry_wraps_every_checker_when_a_session_exists(session) -> None:
    from paralax.adapters.registry import get_adapter

    clock = FrozenClock(NOW)
    checker = get_adapter("whatsapp_check", "fake", session=session, clock=clock)
    assert isinstance(checker, PacedWhatsAppChecker)
    assert isinstance(get_adapter("whatsapp_check", "fake"), FakeWhatsAppChecker)
    with pytest.raises(WhatsAppCheckDeferred):
        checker.check("+971501110000")  # no checker account at all
    assert isinstance(checker.inner.check("+971501110000"), WhatsAppCheck)


def test_erasure_wipes_the_profile_name_kept_as_evidence(session) -> None:
    from paralax.services.erasure import erase

    clock = FrozenClock(NOW)
    whatsapp_account(session, address="+971500000003", roles=["check"], now=NOW)
    inner = FakeWhatsAppChecker({"+971501110000": {"result": "found", "name": "Feras Haddad"}}, clock=clock)
    _paced(session, clock, inner).check("+971501110000")
    assert session.query(WhatsAppNumberCheck).one().profile_name == "Feras Haddad"
    erase(session, phone="+971501110000", requested_by="user:test", clock=clock)
    assert session.query(WhatsAppNumberCheck).one().profile_name == ""
