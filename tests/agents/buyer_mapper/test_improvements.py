"""Buyer Mapper improvements (14 Nov 2026): the owner's list seeds people, wider UAE dealer titles, a
marketplace fallback when there is no website, a dropped-titles log, and the coverage report."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from paralax.agents.buyer_mapper import engine as E
from paralax.agents.buyer_mapper import research as RS
from paralax.agents.buyer_mapper import roles as R
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import Campaign, CampaignCompany, Company, Lead, Person
from paralax.services.buyer_coverage import buyer_coverage

D = EffectiveDefaults(agent="buyer_mapper", base=dict(KnowledgeBase.load("buyer_mapper").defaults))
TODAY = date(2026, 11, 14)
VERSION = {"playbook": "1.7", "defaults_sha256": "x"}
CO = E.CompanyIn(id="co", name="Dune Line Motors", website="https://duneline.example", priority=2, phones=[])


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.linkedin.com/in/feras-al-khan-1a2b3c", "Feras Al Khan"),
        ("linkedin.com/in/omar-saleh", "Omar Saleh"),
        ("https://ae.linkedin.com/in/anita-d-souza-12345/", "Anita D Souza"),
        ("https://www.linkedin.com/in/ahmed", ""),  # one word: not a name we can stand behind
        ("https://www.linkedin.com/in/12345678", ""),
        ("https://www.linkedin.com/company/falcons-gt", ""),  # a company page is not a person
        ("https://example.com/in/omar-saleh", ""),
    ],
)
def test_a_name_is_read_from_a_profile_link_only_when_it_is_plain(url: str, expected: str) -> None:
    assert RS.name_from_profile_url(url) == expected


def _company(sources: list[dict[str, Any]], website: str | None = None) -> Any:
    return SimpleNamespace(
        id="c1", name="Falcons GT", website=website, normalized_domain=None, sources=sources
    )


def test_owner_list_row_seeds_a_person_with_the_owners_title() -> None:
    out = RS.Collected()
    env = E.Env(today=TODAY, d=D)
    company = _company(
        [
            {
                "type": "owner_import",
                "linkedin": "https://www.linkedin.com/in/feras-khan-9f8e7d",
                "designation": "Sales Manager",
            },
            {"type": "owner_import", "linkedin": "", "designation": "Owner"},  # a title alone: nobody to name
            {"type": "owner_import", "linkedin": "https://www.linkedin.com/in/ahmed", "designation": "GM"},
            {"type": "google_maps", "url": "https://maps.example/x"},
        ]
    )
    RS._seeded(company, out, env)  # noqa: SLF001
    assert len(out.observations) == 1
    o = out.observations[0]
    assert (o.name, o.title, o.seeded) == ("Feras Khan", "Sales Manager", True)
    assert o.sources[0].type == "linkedin_profile"
    assert "1 person(s) seeded, 2 row(s) without a usable profile link" in out.notes[0]


def test_a_seeded_person_is_held_for_a_human_to_confirm_the_name() -> None:
    src = E.Src(
        sid="s1",
        type="linkedin_profile",
        url="https://www.linkedin.com/in/feras-khan-9f8e7d",
        company_link=True,
        current=True,
        company="Dune Line Motors",
        observed_at=TODAY.isoformat(),
        read=True,
    )
    seeded = E.Obs(id="seed1", name="Feras Khan", title="Sales Manager", sources=[src], seeded=True)
    res = E.map_company(CO, [seeded], {"function": "sales"}, E.Env(today=TODAY, d=D), version=VERSION)
    [row] = res["people"]
    assert "name_from_profile_link" in row["flags"] and row["decision"] == "escalate"
    assert res["handed_over"] == []  # held until a human confirms the name


def test_uae_dealer_titles_are_now_read_as_roles() -> None:
    for title in ("Showroom Incharge", "Sales Head", "Business Development Manager", "Branch In-Charge"):
        tr = R.read_title(title, "sales", D)
        assert tr.roles, title
    assert R.has_manager_term("Showroom Incharge", D) and R.has_manager_term("Branch in-charge", D)
    assert R.read_title("مسؤول المعرض", "sales", D).roles
    assert R.read_title("رئيس المبيعات", "sales", D).roles
    # front-line staff are still not mapped
    assert R.read_title("Sales Executive", "sales", D).individual_contributor


def test_dropped_titles_are_listed() -> None:
    src = E.Src(
        sid="s1",
        type="company_website",
        url="https://duneline.example/team",
        company_link=True,
        current=True,
        observed_at=TODAY.isoformat(),
    )
    obs = [E.Obs(id="w1", name="Sara Noor", title="Chief Gardener", sources=[src])]
    res = E.map_company(CO, obs, {"function": "sales"}, E.Env(today=TODAY, d=D), version=VERSION)
    assert res["people"] == []
    assert res["dropped_titles"] == [{"person": "w1", "title": "Chief Gardener", "reason": "irrelevant_role"}]


class _Page:
    def __init__(self, url: str) -> None:
        self.url = self.final_url = url
        self.text, self.status = "Al Noor Motors dealer page. Contact: Omar Saleh, Sales Manager", 200


class _Fetcher:
    def __init__(self) -> None:
        self.fetched: list[str] = []

    def fetch(self, url: str) -> _Page:
        self.fetched.append(url)
        return _Page(url)


def test_no_website_reads_only_known_marketplace_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RS, "SLEEP", lambda _s: None)
    fetcher = _Fetcher()
    seen: dict[str, Any] = {}

    def fake_extract(*a: Any, **kw: Any) -> None:
        seen["pages"] = [p.url for p in a[5]]
        seen["src_type"] = kw["src_type"]

    monkeypatch.setattr(RS, "_extract", fake_extract)
    company = _company(
        [
            {"kind": "listing", "url": "https://www.facebook.com/alnoor"},  # not a marketplace: not read
            {"kind": "listing", "url": "https://dubicars.com/dealer/al-noor"},
            {"kind": "listing", "url": "https://dubizzle.com/dealer/al-noor"},
            {"kind": "listing", "url": "https://bayut.com/x"},  # beyond the 2-page limit
        ]
    )
    ctx = SimpleNamespace(adapters={"web_fetch": fetcher})
    RS._listings(ctx, company, {"function": "sales"}, E.Env(today=TODAY, d=D), RS.Collected())  # noqa: SLF001
    assert fetcher.fetched == ["https://dubicars.com/dealer/al-noor", "https://dubizzle.com/dealer/al-noor"]
    assert seen["src_type"] == "marketplace_profile"


def test_no_website_and_no_marketplace_page_says_so() -> None:
    out = RS.Collected()
    RS._listings(  # noqa: SLF001
        SimpleNamespace(adapters={}),
        _company([{"kind": "listing", "url": "https://www.instagram.com/alnoor"}]),
        {},
        E.Env(today=TODAY, d=D),
        out,
    )
    assert out.notes == ["no own website and no marketplace page recorded"]


def test_coverage_counts_named_people_company_contacts_and_unmapped(session) -> None:
    camp = Campaign(name="t")
    session.add(camp)
    session.flush()

    def target(name: str, people: list[tuple[str, bool, int]]) -> None:
        co = Company(name=name, country="AE")
        session.add(co)
        session.flush()
        cc = CampaignCompany(
            campaign_id=camp.id, company_id=co.id, status="qualified", in_approved_target_list=True
        )
        session.add(cc)
        session.flush()
        for full, is_contact, wave in people:
            p = Person(company_id=co.id, full_name=full, is_company_contact=is_contact)
            session.add(p)
            session.flush()
            session.add(
                Lead(
                    campaign_id=camp.id,
                    campaign_company_id=cc.id,
                    person_id=p.id,
                    state="new",
                    wave=wave,
                )
            )
            session.flush()

    target("Named One", [("Omar Saleh", False, 1), ("Sara Noor", False, 2)])
    target("Named Two", [("Khalid Aziz", False, 1)])
    target("Contact Only", [("Falcons team", True, 1)])
    target("Not Mapped", [])
    rep = buyer_coverage(session, camp.id)
    assert (rep["target_companies"], rep["with_named_person"]) == (4, 2)
    assert (rep["company_contact_only"], rep["not_mapped_yet"]) == (1, 1)
    assert rep["named_people"] == 3 and rep["people_per_company"] == 1.5
    assert rep["by_wave"] == {1: 2, 2: 1} and rep["named_share"] == 0.5
    assert rep["company_contact_only_names"] == ["Contact Only"] and rep["not_mapped_names"] == ["Not Mapped"]
