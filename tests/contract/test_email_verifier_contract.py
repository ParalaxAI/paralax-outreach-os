"""Email verifier contract: fake, NeverBounce and ZeroBounce map to the same statuses."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx
import pytest
import respx

from paralax.adapters.capabilities.email_verifier import (
    EmailVerifier,
    Verification,
    contact_point_verification,
    is_verified,
)
from paralax.adapters.contracts import check_verification
from paralax.adapters.impl._common import AdapterAuthError, RateLimiter
from paralax.adapters.impl.email_verifier_fake import FakeEmailVerifier
from paralax.adapters.impl.email_verifier_neverbounce import URL as NB_URL
from paralax.adapters.impl.email_verifier_neverbounce import NeverBounceVerifier
from paralax.adapters.impl.email_verifier_zerobounce import URL as ZB_URL
from paralax.adapters.impl.email_verifier_zerobounce import ZeroBounceVerifier, map_status
from paralax.core.clock import FrozenClock
from paralax.orchestrator.errors import Permanent, Retryable

CASES = {  # email -> expected normalised status
    "feras@acmemotors.ae": "valid",
    "nobody@acmemotors.ae": "invalid",
    "anyone@catchall.ae": "catch_all",
    "slow@greylist.ae": "unknown",
    "temp@mailinator.com": "disposable",
}
NB = {  # documented NeverBounce result codes
    "valid": "valid",
    "invalid": "invalid",
    "catch_all": "catchall",
    "unknown": "unknown",
    "disposable": "disposable",
}
ZB = {  # documented ZeroBounce status / sub_status
    "valid": ("valid", ""),
    "invalid": ("invalid", "mailbox_not_found"),
    "catch_all": ("catch-all", ""),
    "unknown": ("unknown", "timeout_exceeded"),
    "disposable": ("do_not_mail", "disposable"),
}
CLOCK = FrozenClock(datetime(2026, 11, 9, 8, 0, tzinfo=UTC))


def _nb_handler(request: httpx.Request) -> httpx.Response:
    email = request.url.params["email"]
    return httpx.Response(
        200,
        json={
            "status": "success",
            "result": NB[CASES[email]],
            "flags": ["has_dns", "has_dns_mx"],
            "suggested_correction": "",
            "execution_time": 285,
        },
    )


def _zb_handler(request: httpx.Request) -> httpx.Response:
    email = request.url.params["email"]
    status, sub = ZB[CASES[email]]
    return httpx.Response(
        200,
        json={
            "address": email,
            "status": status,
            "sub_status": sub,
            "free_email": False,
            "did_you_mean": None,
            "domain": email.split("@")[1],
            "processed_at": "2026-11-09 08:00:00.000",
        },
    )


@pytest.fixture(params=["fake", "neverbounce", "zerobounce"])
def verifier(request) -> EmailVerifier:
    if request.param == "fake":
        yield FakeEmailVerifier(CASES, clock=CLOCK)
        return
    with respx.mock(assert_all_called=False) as router:
        router.get(NB_URL).mock(side_effect=_nb_handler)
        router.get(ZB_URL).mock(side_effect=_zb_handler)
        cls = NeverBounceVerifier if request.param == "neverbounce" else ZeroBounceVerifier
        yield cls("secret_key_123", clock=CLOCK)


def test_protocol(verifier) -> None:
    assert isinstance(verifier, EmailVerifier)


@pytest.mark.parametrize("email,expected", list(CASES.items()))
def test_status_mapping(verifier, email, expected) -> None:
    v = verifier.verify(email.upper())
    check_verification(v, email)
    assert v.status == expected
    assert is_verified(v) is (expected == "valid")


def test_not_an_email_is_permanent(verifier) -> None:
    with pytest.raises(Permanent):
        verifier.verify("not-an-email")


# ---------------------------------------------------------------- is_verified policy


def _v(status: str, **kw) -> Verification:
    return Verification(email="a@b.ae", status=status, checked_at=CLOCK.now(), **kw)


def test_is_verified_is_strict_by_default() -> None:
    assert is_verified(_v("valid"))
    assert is_verified(_v("valid", role_account=True))  # a valid info@ mailbox stays valid
    for s in ("invalid", "catch_all", "unknown", "disposable", "role"):
        assert not is_verified(_v(s))
    assert is_verified(_v("catch_all"), accept_catch_all=True)
    assert is_verified(_v("role"), accept_role=True)
    assert contact_point_verification(_v("valid")) == "verified"
    assert contact_point_verification(_v("invalid")) == "failed"
    assert contact_point_verification(_v("catch_all")) == "risky"


# ---------------------------------------------------------------- provider specifics


def test_neverbounce_role_flag_and_request(caplog) -> None:
    caplog.set_level(logging.INFO, logger="httpx")
    with respx.mock() as router:
        route = router.get(NB_URL).respond(
            200,
            json={
                "status": "success",
                "result": "valid",
                "flags": ["role_account"],
                "suggested_correction": "",
            },
        )
        v = NeverBounceVerifier("secret_nb_key", clock=CLOCK).verify("info@acme.ae")
    assert v.status == "valid" and v.role_account
    params = route.calls[0].request.url.params
    assert params["key"] == "secret_nb_key" and params["email"] == "info@acme.ae"
    assert "key=***" in caplog.text and "secret_nb_key" not in caplog.text  # httpx request line redacted


@pytest.mark.parametrize(
    "status,exc",
    [("auth_failure", AdapterAuthError), ("throttle_triggered", Retryable), ("temp_unavail", Retryable)],
)
def test_neverbounce_error_statuses(status, exc) -> None:
    with respx.mock() as router:
        router.get(NB_URL).respond(200, json={"status": status, "message": "x"})
        with pytest.raises(exc):
            NeverBounceVerifier("k").verify("a@b.ae")


def test_zerobounce_error_body_is_checked() -> None:
    with respx.mock() as router:
        router.get(ZB_URL).respond(200, json={"error": "Invalid API Key or your account ran out of credits"})
        with pytest.raises(AdapterAuthError):
            ZeroBounceVerifier("k").verify("a@b.ae")


def test_zerobounce_429_is_retryable() -> None:
    with respx.mock() as router:
        router.get(ZB_URL).respond(429)
        with pytest.raises(Retryable):
            ZeroBounceVerifier("k").verify("a@b.ae")


def test_zerobounce_status_table() -> None:
    assert map_status("do_not_mail", "role_based") == "role"
    assert map_status("do_not_mail", "toxic") == "invalid"
    assert map_status("spamtrap", "") == "invalid"
    assert map_status("abuse", "") == "invalid"


def test_rate_limiter_paces_calls() -> None:
    t = [0.0]
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        t[0] += s

    lim = RateLimiter(2, 1.0, sleep=sleep, monotonic=lambda: t[0])
    for _ in range(5):
        lim.wait()
    assert len(slept) == 2 and all(abs(s - 1.0) < 1e-9 for s in slept)
