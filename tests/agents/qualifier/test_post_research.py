"""The Qualifier runs after the Proxy Researcher (owner, 14 Nov 2026): the findings source, the listing-page
fallback for companies with no website, and the size report."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from paralax.agents.qualifier.signals import ListingPages, ProxyFindings, SourceEnv
from paralax.db.models import Campaign, CampaignCompany, Company, Finding, Industry
from paralax.services.size_report import size_distribution

NOW = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)


def _env(session: Any, company: dict[str, Any], **kw: Any) -> SourceEnv:
    return SourceEnv(
        company=company,
        inp={},
        today=NOW.date(),
        now_iso=NOW.isoformat(),
        adapters=kw.pop("adapters", {}),
        run_log=[],
        languages=("en", "ar"),
        session=session,
        campaign_id=kw.pop("campaign_id", None),
    )


def _finding(company_id: str, metric: str, text: str, **kw: Any) -> Finding:
    return Finding(
        company_id=company_id,
        kind=kw.pop("kind", "measured"),
        method="whatsapp_enquiry",
        metric_key=metric,
        text=text,
        value_num=kw.pop("value_num", None),
        observed_at=NOW,
        source_url="https://evidence.example.test/x",
        **kw,
    )


def test_measured_problem_findings_become_observations(session) -> None:
    c = Company(name="Falcons GT Motors", country="AE")
    session.add(c)
    session.flush()
    session.add_all(
        [
            _finding(
                c.id, "first_human_reply_working_minutes", "Our enquiry got a human reply after 750 minutes."
            ),
            _finding(c.id, "google_rating", "Rated 4.6 on Google."),  # context, not evidence of the problem
            _finding(c.id, "google_review_count", "395 Google reviews.", value_num=395),
            _finding(c.id, "reply_handler", "An estimate.", kind="estimate"),  # only measured counts
        ]
    )
    session.flush()
    got = ProxyFindings().collect(_env(session, {"id": c.id}))
    kinds = sorted(s["signal_type"] for s in got.signals)
    assert kinds == ["review_count", "website_observation"]
    obs = next(s for s in got.signals if s["signal_type"] == "website_observation")
    assert "750 minutes" in obs["excerpt"] and obs["finding_id"]
    assert obs["source_url"] == "https://evidence.example.test/x"


def test_findings_of_another_company_or_campaign_are_not_read(session) -> None:
    a, b = Company(name="A Motors", country="AE"), Company(name="B Motors", country="AE")
    session.add_all([a, b])
    session.flush()
    session.add(_finding(b.id, "reply_handler", "B's enquiry was answered by a bot."))
    session.flush()
    assert ProxyFindings().collect(_env(session, {"id": a.id})).signals == []


class _Page:
    def __init__(self, url: str, text: str) -> None:
        self.url, self.final_url, self.text, self.status = url, url, text, 200


class _Fetcher:
    def __init__(self) -> None:
        self.fetched: list[str] = []

    def fetch(self, url: str) -> _Page:
        self.fetched.append(url)
        return _Page(url, "Al Noor Motors: 3 showrooms in Dubai. WhatsApp us.")


def test_listing_pages_are_read_only_when_there_is_no_own_website(session) -> None:
    fetcher = _Fetcher()
    company = {
        "id": "c1",
        "name": "Al Noor Motors",
        "website": None,
        "listing_urls": [
            "https://www.facebook.com/alnoormotors",
            "https://maps.google.com/?cid=1",  # a map link is not a page worth reading
            "https://dubicars.com/dealer/al-noor",
            "https://dubizzle.com/dealer/al-noor",  # beyond the 2-page limit
        ],
    }
    got = ListingPages().collect(_env(session, company, adapters={"web_fetch": fetcher}))
    assert [p["kind"] for p in got.pages] == ["listing", "listing"]
    assert fetcher.fetched == ["https://www.facebook.com/alnoormotors", "https://dubicars.com/dealer/al-noor"]

    # with its own website there is nothing to fall back on
    own = ListingPages().collect(_env(session, {**company, "website": "https://alnoor.ae"}, adapters={}))
    assert own.pages == [] and own.notes == []


def test_no_website_and_no_listing_says_so(session) -> None:
    got = ListingPages().collect(_env(session, {"id": "c", "website": None, "listing_urls": []}))
    assert got.pages == [] and "no own website" in got.notes[0]


def test_size_report_gives_the_spread_and_how_many_count_as_big(session) -> None:
    camp = Campaign(name="t", owner_user_id=None)
    session.add(camp)
    session.flush()
    ind = Industry(campaign_id=camp.id, name="Used car dealers")
    session.add(ind)
    session.flush()
    for i, listings in enumerate([10, 40, 120, 300, None]):
        company = Company(
            name=f"D{i}",
            country="AE",
            size_signals={"signals": [{"kind": "listings", "value": listings}]} if listings else {},
        )
        session.add(company)
        session.flush()
        session.add(
            CampaignCompany(campaign_id=camp.id, company_id=company.id, industry_id=ind.id, status="mapped")
        )
    session.flush()
    rep = size_distribution(session, camp.id, thresholds={"listings": {"big": 100}})
    assert rep["companies"] == 5
    e = rep["kinds"]["listings"]
    assert (e["n"], e["min"], e["max"]) == (4, 10.0, 300.0)
    assert e["big_at"] == 100 and e["counted_big"] == 2
    assert size_distribution(session, camp.id)["kinds"]["listings"].get("big_at") is None


def test_an_excluded_company_is_not_released_for_research(session) -> None:
    from paralax.db.models import Brief
    from paralax.services.research_plans import early_exclusion

    camp = Campaign(name="t")
    session.add(camp)
    session.flush()
    brief = Brief(
        campaign_id=camp.id,
        version=1,
        direction="x",
        offer="y",
        geography="Dubai",
        goal_number=1,
        goal_metric="m",
        goal_date=NOW.date(),
        limits={"do_not_target": ["Blocked Motors"], "existing_clients": ["Client Cars"]},
    )
    session.add(brief)
    session.flush()
    camp.approved_brief_id = brief.id
    rows = {}
    for name in ("Blocked Motors LLC", "Client Cars", "Fresh Motors"):
        co = Company(name=name, country="AE")
        session.add(co)
        session.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=co.id, status="mapped")
        session.add(cc)
        session.flush()
        rows[name] = cc
    assert early_exclusion(session, rows["Blocked Motors LLC"]) == "do_not_target"
    assert early_exclusion(session, rows["Client Cars"]) == "existing_client"
    assert early_exclusion(session, rows["Fresh Motors"]) is None
