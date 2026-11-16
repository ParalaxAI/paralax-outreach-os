"""Contact Finder improvements (14 Nov 2026): a recent LinkedIn read is reused, unavailable channels are
flagged, and the coverage report says what is in the way."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.agents.contact_finder.engine import Candidate, CompanyInfo, Env, Finder, PersonInfo
from paralax.agents.contact_finder.rules import Source
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.core.clock import FrozenClock
from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Lead, Person
from paralax.orchestrator import whatsapp_checks as wc
from paralax.services import contact_coverage as cov
from paralax.services.contact_coverage import contact_coverage, reason_words

D = EffectiveDefaults(agent="contact_finder", base=dict(KnowledgeBase.load("contact_finder").defaults))
NOW = datetime(2026, 11, 16, 9, 0, tzinfo=UTC)
URL = "https://www.linkedin.com/in/omar-saleh"


def _person() -> PersonInfo:
    return PersonInfo(
        id="p1",
        full_name="Omar Saleh",
        channel_plan=["linkedin"],
        primary_channel="linkedin",
        company=CompanyInfo(id="c1", name="Dune Line Motors"),
    )


def _candidate(**existing) -> Candidate:
    return Candidate(
        id="cp1",
        channel="linkedin",
        value=URL,
        source=Source(type="linkedin", url=URL),
        collected_at=NOW - timedelta(days=30),
        for_id="p1",
        existing=existing,
        db_id="cp1",
    )


def _prior(days_ago: int, **kw):
    return {
        "verification": "verified",
        "verified_at": NOW - timedelta(days=days_ago),
        "verifier": "unipile_li",
        "provider_ref": "ACoAAbc",
        "verifier_status_fields": {"current_match": True, "days_since_visible_activity": 12},
        **kw,
    }


# ---------------------------------------------------------------------------- reuse of a recent read


def test_a_recent_verified_read_is_reused_without_a_new_lookup() -> None:
    reads: list[str] = []

    def reader(url: str):
        reads.append(url)
        raise AssertionError("the profile must not be read again")

    finder = Finder(Env(now=NOW, d=D, li_readers=[("unipile", reader)]))
    rec = finder._linkedin(_person(), _candidate(**_prior(5)))  # noqa: SLF001
    assert reads == []
    assert rec["verification"] == "verified" and rec["reason"] == "reused_recent_read"
    assert rec["provider_ref"] == "ACoAAbc" and rec["verifier"] == "unipile_li"
    assert rec["verified_at"].startswith("2026-11-11")  # the date of the real read, not today
    assert rec["verifier_status_fields"]["current_match"] is True


@pytest.mark.parametrize(
    "existing",
    [
        _prior(20),  # too old
        _prior(5, provider_ref=""),  # sends need the provider id
        _prior(5, verification="unverified"),
        {},
    ],
)
def test_an_old_or_incomplete_read_is_not_reused(existing) -> None:
    finder = Finder(Env(now=NOW, d=D, li_block="switch_off"))  # no reader may run: it must reach the block
    rec = finder._linkedin(_person(), _candidate(**existing))  # noqa: SLF001
    assert rec["verification"] == "unverified" and rec["reason"] == "switch_off"


# ---------------------------------------------------------------------------- unavailable channels


def test_no_email_verifier_and_no_whatsapp_checker_are_flagged() -> None:
    finder = Finder(Env(now=NOW, d=D))
    source = Source(type="company_website", url="https://dune.example/contact")
    email = Candidate(
        id="e1", channel="email", value="info@dune.example", source=source, collected_at=NOW, for_id="p1"
    )
    wa = Candidate(
        id="w1", channel="whatsapp", value="+971501230004", source=source, collected_at=NOW, for_id="p1"
    )
    person = PersonInfo(
        id="p1",
        is_company_contact=True,
        channel_plan=["email", "whatsapp"],
        primary_channel="email",
        company=CompanyInfo(id="c1", name="Dune Line Motors", domain="dune.example"),
    )
    finder.run_person(person, [email, wa])
    assert {"email_verifier_unavailable", "whatsapp_check_unavailable"} <= set(finder.flags)
    reasons = {r["channel"]: r["reason"] for r in finder.records}
    assert reasons["email"] == "verifier_unavailable" and reasons["whatsapp"] == "wa_check_unavailable"


# ---------------------------------------------------------------------------- the coverage report


def test_reasons_are_in_plain_words() -> None:
    assert reason_words("verifier_unavailable") == "no email verifier is connected"
    assert reason_words("wa_check_deferred:cap_reached") == "today's WhatsApp check limit is used up"
    assert reason_words("") == "not checked yet"
    assert reason_words("something_new") == "something new"


def _approved_company(session, camp: Campaign, name: str) -> CampaignCompany:
    co = Company(name=name, country="AE")
    session.add(co)
    session.flush()
    cc = CampaignCompany(
        campaign_id=camp.id, company_id=co.id, status="qualified", in_approved_target_list=True
    )
    session.add(cc)
    session.flush()
    person = Person(company_id=co.id, full_name=f"{name} team", is_company_contact=True)
    session.add(person)
    session.flush()
    session.add(Lead(campaign_id=camp.id, campaign_company_id=cc.id, person_id=person.id, state="new"))
    session.flush()
    return cc


def _cp(session, cc, channel: str, value: str, verification: str, reason: str = "") -> None:
    session.add(
        ContactPoint(
            company_id=cc.company_id,
            channel=channel,
            value_normalized=value,
            source="https://x.example",
            verification=verification,
            details={"reason": reason} if reason else {},
        )
    )
    session.flush()


def test_coverage_counts_states_and_explains_what_is_pending(session) -> None:
    camp = Campaign(name="t")
    session.add(camp)
    session.flush()
    a = _approved_company(session, camp, "Alpha Motors")
    b = _approved_company(session, camp, "Beta Motors")
    c = _approved_company(session, camp, "Gamma Motors")
    _cp(session, a, "whatsapp", "+971500000001", "verified")
    _cp(session, a, "email", "info@alpha.example", "unverified", "verifier_unavailable")
    _cp(session, b, "whatsapp", "+971500000002", "unverified", "wa_check_deferred:cap_reached")
    _cp(session, b, "email", "info@beta.example", "unverified", "verifier_unavailable")
    _cp(session, c, "whatsapp", "+971500000003", "unverified")  # never checked
    rep = contact_coverage(session, camp.id, clock=FrozenClock(NOW))

    assert rep["approved_companies"] == 3
    wa, email = rep["channels"]["whatsapp"], rep["channels"]["email"]
    assert (wa["verified"], wa["pending"], wa["none"]) == (1, 2, 0)
    assert wa["pending_reasons"] == {"today's WhatsApp check limit is used up": 1, "not checked yet": 1}
    assert (email["verified"], email["pending"], email["none"]) == (0, 2, 1)
    assert email["pending_reasons"] == {"no email verifier is connected": 2}
    by_name = {x["company"]: x["channels"] for x in rep["companies"]}
    assert by_name["Alpha Motors"]["whatsapp"] == {"state": "verified", "why": ""}
    assert by_name["Gamma Motors"]["email"]["state"] == "none"
    q = rep["whatsapp_queue"]
    assert q["numbers_waiting"] == 2 and q["checkers"] == 0
    assert "no WhatsApp number is available to check them" in q["text"]
    assert session.scalars(select(Campaign)).all() == [camp]  # read-only


def test_the_queue_says_how_many_days_the_waiting_numbers_will_take(session, monkeypatch) -> None:
    class _Cfg:
        cap = 50

    monkeypatch.setattr(wc, "checker_config", lambda: _Cfg())
    monkeypatch.setattr(wc, "checker_candidates", lambda s, n, c: [object()])
    monkeypatch.setattr(wc, "checks_today", lambda s, a, n: 40)
    # 120 waiting, 10 checks left today, 50 a day: 110 are over, so 3 more days after today
    q = cov.whatsapp_queue(session, 120, NOW)
    assert (q["checks_left_today"], q["days_to_clear"]) == (10, 3)
    assert "10 checks are left today (40 of 50 used)" in q["text"] and "3 more day(s)" in q["text"]
    assert cov.whatsapp_queue(session, 8, NOW)["text"].endswith("all can be checked today.")
