"""Contact Finder locked rules (CF-005/A5, CF-025/F4, CF-040, CF-044/D3, CF-045/D2): enforced in the engine
AND again in persist, so neither a bad agent output nor a stale row can break them."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.email_verifier import Verification
from paralax.adapters.impl.whatsapp_check_fake import FakeWhatsAppChecker
from paralax.agents.base import AgentResult
from paralax.agents.contact_finder.engine import Candidate, CompanyInfo, Env, Finder, PersonInfo
from paralax.agents.contact_finder.persist import persist
from paralax.agents.contact_finder.rules import Source
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import ContactPoint, Person
from paralax.domain.suppression import suppress
from tests.agents.contact_finder import world

pytestmark = pytest.mark.guardrail

D = EffectiveDefaults(agent="contact_finder", base=dict(KnowledgeBase.load("contact_finder").defaults))
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
COMPANY = CompanyInfo(
    id="co", name="Dune Line Motors", domain="duneline.example", listed_phones=["+971501110000"]
)


def _env(**kw) -> Env:  # noqa: ANN003
    def verify(email: str) -> Verification:
        return Verification(email=email, status="valid", provider="neverbounce", checked_at=NOW)

    return Env(
        now=NOW,
        d=D,
        verify=verify,
        wa_check=FakeWhatsAppChecker(kw.pop("wa", {})).check,
        wa_impl="fake",
        **kw,
    )


def _named(**kw) -> PersonInfo:  # noqa: ANN003
    return PersonInfo(id="p-feras", full_name="Feras Haddad", company=COMPANY, **kw)


def _cand(cid: str, channel: str, value: str, src: Source, **kw) -> Candidate:  # noqa: ANN003
    return Candidate(id=cid, channel=channel, value=value, source=src, collected_at=NOW, **kw)


# ------------------------------------------------------------------------------- CF-044: no source


def test_no_source_or_no_date_is_never_verified_or_stored() -> None:
    f = Finder(_env(wa={"+971521230005": {"result": "found", "name": "Feras Haddad"}}))
    p = _named(primary_channel="whatsapp", channel_plan=["whatsapp", "email"])
    recs = f.run_person(
        p,
        [
            _cand("C1", "whatsapp", "+971521230005", Source(type="")),
            _cand(
                "C2",
                "email",
                "feras@duneline.example",
                Source(type="vendor", vendor="x"),
                collected_null=True,
            ),
        ],
    )
    given = [r for r in recs if r["id"] in ("C1", "C2")]
    assert len(given) == 2
    for r in given:
        assert (r["verification"], r["reason"], r["stored"]) == ("unverified", "no_source", False)
    assert f.env.calls == []  # no lookup for a detail of unknown provenance


def test_persist_downgrades_a_verified_record_without_source(session, clock) -> None:
    w = world.build(session)
    bad = {
        "id": "X",
        "for": w["person"].id,
        "assigned_to": "company_contact",
        "channel": "whatsapp",
        "value_normalized": "+971509990000",
        "source": "",
        "collected_at": None,
        "verification": "verified",
        "stored": True,
    }
    out = {"decision": "found", "campaign_company_id": w["cc"].id, "contact_points": {"X": bad}}
    persist(session, AgentResult(output=out), campaign_id=w["campaign"].id, clock=clock)
    cp = session.scalars(select(ContactPoint).where(ContactPoint.value_normalized == "+971509990000")).one()
    assert cp.verification == "unverified"


# ------------------------------------------------------------------------------- CF-005 / A5: role addresses


@pytest.mark.parametrize("company_contact", [True, False])
def test_role_address_verified_only_for_the_company_contact(company_contact: bool) -> None:
    p = PersonInfo(
        id="p",
        full_name="" if company_contact else "Sana Malik",
        is_company_contact=company_contact,
        company=COMPANY,
    )
    src = Source(type="company_website", url="https://duneline.example/contact")
    r = Finder(_env()).run_person(p, [_cand("C1", "email", "info@duneline.example", src)])[0]
    if company_contact:
        assert r["verification"] == "verified"
    else:
        assert (r["verification"], r["reason"]) == ("risky", "role_address_named_person")


# ------------------------------------------------------------------------------- CF-045 / CF-040


def test_suppressed_numbers_are_never_looked_up_or_stored() -> None:
    wa = FakeWhatsAppChecker({"+971501230020": {"result": "found", "name": "Feras Haddad"}})
    env = Env(now=NOW, d=D, wa_check=wa.check, wa_impl="fake", suppressed=lambda ch, v: v == "+971501230020")
    f = Finder(env)
    recs = f.run_person(
        _named(primary_channel="whatsapp"),
        [_cand("C1", "whatsapp", "050 123 0020", Source(type="vendor", vendor="lusha"))],
    )
    assert recs == [] and wa.calls == [] and f.run_log_reasons == {"C1": "suppressed"}


def test_suppressed_or_erased_are_never_re_added_live(session, clock) -> None:
    w = world.build(session)
    suppress(session, type="phone", value=world.WA_SITE, reason="dnc_list", source="fixture")
    adapters = world.fakes(clock)
    res = world.run(session, clock, w, adapters)
    assert world.WA_SITE not in adapters["whatsapp_check"].calls
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    wa = session.scalars(select(ContactPoint).where(ContactPoint.value_normalized == world.WA_SITE)).one()
    assert wa.verification != "verified"

    # a forged record for the suppressed number is refused by persist too
    forged = {
        "id": "F",
        "for": w["person"].id,
        "assigned_to": "company_contact",
        "channel": "whatsapp",
        "value_normalized": world.WA_SITE,
        "source": "https://x",
        "collected_at": NOW.isoformat(),
        "verification": "verified",
        "stored": True,
    }
    out = {"decision": "found", "campaign_company_id": w["cc"].id, "contact_points": {"F": forged}}
    ret = persist(session, AgentResult(output=out), campaign_id=w["campaign"].id, clock=clock)
    assert ret["refused"] == [{"id": "F", "reason": "suppressed"}]

    # an erased person gets nothing new
    from paralax.services.erasure import erase

    erase(session, person_id=w["person"].id, requested_by="user:test", clock=clock)
    res2 = world.run(session, clock, w, world.fakes(clock))
    assert res2.output["contact_points"] == {} and res2.output["skipped"]
    before = session.scalars(select(ContactPoint)).all()
    forged["value_normalized"] = "+971507770000"
    ret = persist(session, AgentResult(output=out), campaign_id=w["campaign"].id, clock=clock)
    assert ret["refused"] == [{"id": "F", "reason": "erased_or_missing_person"}]
    assert len(session.scalars(select(ContactPoint)).all()) == len(before)
    assert session.get(Person, w["person"].id).erased_at is not None


# ------------------------------------------------------------------------------- CF-025 (owner F4)


def test_business_named_whatsapp_stays_with_the_person_unless_it_is_the_listed_number() -> None:
    wa = {
        "+971521230005": {"result": "found", "name": "Dune Line Motors", "is_business": True},
        "+971501110000": {"result": "found", "name": "Dune Line Motors", "is_business": True},
    }
    f = Finder(_env(wa=wa))
    p = _named(primary_channel="whatsapp")
    own = f.run_person(p, [_cand("C1", "whatsapp", "+971521230005", Source(type="vendor", vendor="lusha"))])[
        0
    ]
    assert own["assigned_to"] == "p-feras" and own["verification"] == "verified" and own["confidence"] == 0.75
    listed = f.run_person(
        p, [_cand("C2", "whatsapp", "+971501110000", Source(type="vendor", vendor="lusha"))]
    )[0]
    assert listed["assigned_to"] == "company_contact"
    shared = f.run_person(
        p,
        [
            _cand(
                "C3",
                "whatsapp",
                "+971529990000",
                Source(type="vendor", vendor="lusha"),
                seen_for_people=["p-a", "p-b", "p-c"],
            )
        ],
    )[0]
    assert shared["assigned_to"] == "company_contact"
