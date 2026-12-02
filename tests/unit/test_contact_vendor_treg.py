"""Treg as the Contact Finder's paid vendor (owner, 2 Dec 2026, a capped trial): request shape from Treg's
docs, what is kept and dropped, the real price metered, errors, and the trial's hard cap."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from paralax.adapters.capabilities.contact_vendor import VendorQuery
from paralax.adapters.impl._common import Meter
from paralax.adapters.impl.contact_vendor_treg import TregContactVendor
from paralax.core.clock import FrozenClock
from paralax.orchestrator.errors import Permanent, Retryable
from paralax.services.treg_trial import TrialPerson, run_trial

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
LI = "https://www.linkedin.com/in/feras-h"


def _vendor(handler, **kw) -> tuple[TregContactVendor, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)

    v = TregContactVendor("tok", transport=httpx.MockTransport(wrapped), clock=FrozenClock(NOW), **kw)
    return v, seen


def _answer(req: httpx.Request) -> httpx.Response:
    if req.url.path.endswith("treg.people.email.find"):
        return httpx.Response(
            200,
            json={
                "output": {"email": "Feras@AcmeMotors.ae", "first_name": "Feras", "home_city": "x"},
                "_treg": {
                    "served_by": "hunter",
                    "tried": ["hunter"],
                    "charged_micro": 40000,
                    "verification": {"verdict": "valid", "checked": True},
                    "domain_match": True,
                },
            },
        )
    return httpx.Response(
        200,
        json={
            "output": {"phones": [{"number": "050 123 4567"}]},
            "_treg": {"served_by": "pdl", "charged_micro": 90000, "verification": {"verdict": "live"}},
        },
    )


def test_request_shape_and_what_comes_back() -> None:
    v, seen = _vendor(_answer)
    q = VendorQuery(
        person_name="Feras H", company_domain="acmemotors.ae", linkedin_url=LI, channels=["email", "whatsapp"]
    )
    assert v.estimate_cost_usd(q, tier="basic") == 0.30  # two lookups at the $0.15 ceiling
    rev = v.reveal(q, tier="basic")
    assert [str(r.url) for r in seen] == [
        "https://treg.to/call/treg.people.email.find",
        "https://treg.to/call/treg.people.phone.find",
    ]
    for r in seen:
        assert r.headers["X-Treg-Token"] == "tok"
        assert r.headers["X-Treg-Route-Verify"] == "true"
        assert r.headers["X-Treg-Route-Max-Cost"] == "0.15"
        assert json.loads(r.content) == {"linkedin_url": LI}  # the LinkedIn link wins when we have it
    assert [(d.channel, d.value) for d in rev.details] == [
        ("email", "feras@acmemotors.ae"),
        ("whatsapp", "+971501234567"),
    ]
    assert rev.cost_usd == pytest.approx(0.13) and rev.vendor == "treg"
    assert "home_city" not in rev.model_dump_json()  # only the contact leaves the adapter (CF-038)


def test_name_and_domain_when_there_is_no_linkedin_link_and_nothing_without_either() -> None:
    v, seen = _vendor(_answer)
    v.reveal(
        VendorQuery(person_name="Feras H", company_domain="AcmeMotors.ae", channels=["email"]), tier="basic"
    )
    assert json.loads(seen[0].content) == {"full_name": "Feras H", "domain": "acmemotors.ae"}
    company_only = VendorQuery(company_domain="acmemotors.ae", channels=["email"])
    assert v.estimate_cost_usd(company_only, tier="basic") == 0.0
    assert v.reveal(company_only, tier="basic").details == [] and len(seen) == 1  # nothing called


@pytest.mark.parametrize(
    ("meta", "why"),
    [
        ({"verification": {"verdict": "invalid"}}, "invalid"),
        ({"domain_match": False}, "former employer"),
    ],
)
def test_bad_emails_are_dropped(meta, why) -> None:
    def handler(req):
        return httpx.Response(
            200, json={"output": {"email": "f@old.com"}, "_treg": {"charged_micro": 1, **meta}}
        )

    v, _ = _vendor(handler)
    rev = v.reveal(VendorQuery(linkedin_url=LI, channels=["email"]), tier="basic")
    assert rev.details == [] and why in v.last_trace[0]["why"]


def test_a_dead_line_is_dropped() -> None:
    def handler(req):
        body = {"output": {"phone": "+971501234567"}, "_treg": {"verification": {"verdict": "dead"}}}
        return httpx.Response(200, json=body)

    v, _ = _vendor(handler)
    assert v.reveal(VendorQuery(linkedin_url=LI, channels=["phone"]), tier="basic").details == []


def test_premium_tier_allows_a_higher_ceiling() -> None:
    v, seen = _vendor(_answer)
    v.reveal(VendorQuery(linkedin_url=LI, channels=["email"]), tier="premium")
    assert seen[0].headers["X-Treg-Route-Max-Cost"] == "0.40"


@pytest.mark.parametrize(
    ("status", "exc"), [(402, Permanent), (401, Permanent), (429, Retryable), (503, Retryable)]
)
def test_errors(status, exc) -> None:
    v, _ = _vendor(lambda r: httpx.Response(status, json={"error": "x"}))
    with pytest.raises(exc):
        v.reveal(VendorQuery(linkedin_url=LI, channels=["email"]), tier="basic")


def test_the_real_price_is_metered(session, clock) -> None:
    from sqlalchemy import select

    from paralax.db.models import AdapterCall

    v, _ = _vendor(_answer, meter=Meter(session=session, clock=clock))
    v.reveal(VendorQuery(linkedin_url=LI, channels=["email", "phone"]), tier="basic")
    session.flush()
    costs = sorted(c.cost_usd for c in session.scalars(select(AdapterCall)))
    assert costs == [pytest.approx(0.04), pytest.approx(0.09)]  # charged, not the $0.15 ceiling


def test_the_trial_stops_before_the_cap() -> None:
    v, seen = _vendor(_answer)
    people = [TrialPerson(full_name=f"P{i}", company_domain="acmemotors.ae") for i in range(10)]
    people.append(TrialPerson(full_name="No domain"))
    res = run_trial(v, people, max_usd=0.70, channels=["email", "phone"], now=NOW)
    # each lookup pair can cost up to $0.30 and really costs $0.13: 0.13*4 = 0.52, a 5th could reach 0.82
    assert res.looked_up == 4 and res.spent_usd == pytest.approx(0.52) and res.spent_usd <= 0.70
    assert res.skipped_cap == 6 and res.skipped_no_input == 1
    assert res.emails == 4 and res.mobiles == 4 and res.providers == {"hunter": 4, "pdl": 4}
    assert len(seen) == 8
