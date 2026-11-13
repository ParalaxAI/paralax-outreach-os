"""Talking points (owner task, 10 Nov): news search, the company's news page, LinkedIn posts via the budgeted
reader; every point has a URL and a date, >90 days is stale (never a hook), sensitive items are dropped,
nothing found is recorded with reasons, and the LinkedIn read cap holds. Test data only (fixture / .example).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.web_fetch import Page
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.unipile import (
    UnipileClient,
    UnipileProfileReader,
    parse_profile,
    profile_identifier,
)
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.adapters.impl.web_search_brave import BraveNewsSearch
from paralax.adapters.impl.web_search_fake import FakeWebSearch
from paralax.db.models import AccountAction, AdapterCall, Event, Finding
from paralax.talking_points import collect_talking_points
from paralax.talking_points.dates import find_date
from paralax.talking_points.website_news import news_links, parse_listing, post_date
from tests.agents.person_profiler import world

SITE = "https://dunelinemotors.example/"
NEWS = "https://dunelinemotors.example/news"


def _d(clock, days: int) -> str:
    return (clock.now() - timedelta(days=days)).date().isoformat()


def _findings(session, w, method: str = "talking_points") -> list[Finding]:
    return list(
        session.scalars(
            select(Finding).where(Finding.company_id == w["company"].id, Finding.method == method)
        )
    )


def _events(session, type_: str) -> list[Event]:
    return list(session.scalars(select(Event).where(Event.type == type_)))


def _no_site() -> FakeWebFetcher:
    return FakeWebFetcher({})


def _quiet(**kw):
    """Adapters for one source under test; the others answer with nothing."""
    out = {"web_search": FakeWebSearch({}), "web_fetch": _no_site()}
    out.update(kw)
    return out


def _run(session, clock, w, adapters, **kw):
    return collect_talking_points(session, w["cc"].id, clock=clock, adapters=adapters, **kw)


# ------------------------------------------------------------------------------------------- news search


def test_news_search_points_are_cited_dated_and_attributed(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    search = FakeWebSearch(
        {
            '"Dune Line Motors"': [
                {
                    "url": "https://www.gulfnews.example/dune-line-new-service-centre",
                    "title": "Dune Line Motors opens a service centre in Al Quoz",
                    "description": "The dealer adds 12 service bays.",
                    "published_at": _d(clock, 10),
                    "publisher": "gulfnews.example",
                },
                {  # no date: never a talking point
                    "url": "https://www.gulfnews.example/dune-line-undated",
                    "title": "Dune Line Motors in the news",
                    "published_at": None,
                },
                {  # not about this company
                    "url": "https://www.gulfnews.example/other-dealer",
                    "title": "Another dealer expands in Sharjah",
                    "published_at": _d(clock, 3),
                },
                {"url": "", "title": "Dune Line Motors without a link", "published_at": _d(clock, 2)},
            ],
            '"Khalid Al Mansoori" "Dune Line Motors"': [
                {
                    "url": "https://www.motortrade.example/khalid-al-mansoori-panel",
                    "title": "Khalid Al Mansoori of Dune Line Motors on a dealer panel about online leads",
                    "published_at": _d(clock, 25),
                }
            ],
        },
        now=clock.now(),
    )
    res = _run(session, clock, w, _quiet(web_search=search))
    assert res["reasons"]["web_search"] == "ok"
    assert search.queries[0] == '"Dune Line Motors"'
    rows = {f.source_url: f for f in _findings(session, w)}
    assert set(rows) == {
        "https://www.gulfnews.example/dune-line-new-service-centre",
        "https://www.motortrade.example/khalid-al-mansoori-panel",
    }
    co = rows["https://www.gulfnews.example/dune-line-new-service-centre"]
    assert co.kind == "hook" and co.person_id is None
    assert co.extra["source_type"] == "press_trade_media" and co.extra["source"] == "web_search"
    assert co.observed_at.date().isoformat() == _d(clock, 10) == co.extra["published_at"]
    person = rows["https://www.motortrade.example/khalid-al-mansoori-panel"]
    assert person.person_id == w["owner"].id and person.kind == "hook"
    assert res["dropped"]["undated"] == 1 and res["dropped"]["no_url"] == 1
    assert res["dropped"]["not_about_company"] == 1


def test_no_point_without_url_and_date(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    search = FakeWebSearch(
        {
            "*": [
                {"url": "", "title": "Dune Line Motors", "published_at": _d(clock, 1)},
                {"url": "https://x.example/a", "title": "Dune Line Motors news", "published_at": None},
            ]
        },
        now=clock.now(),
    )
    _run(session, clock, w, _quiet(web_search=search))
    assert _findings(session, w) == []
    assert all(f.source_url and f.observed_at for f in session.scalars(select(Finding)))


def test_stale_points_are_public_facts_never_hooks(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    search = FakeWebSearch(
        {
            '"Dune Line Motors"': [
                {
                    "url": "https://www.gulfnews.example/dune-line-old-award",
                    "title": "Dune Line Motors wins a dealer award in Dubai",
                    "published_at": _d(clock, 120),
                },
                {
                    "url": "https://www.gulfnews.example/dune-line-ancient",
                    "title": "Dune Line Motors founded a branch in Ajman",
                    "published_at": _d(clock, 900),
                },
            ]
        },
        now=clock.now(),
    )
    res = _run(session, clock, w, _quiet(web_search=search))
    (row,) = _findings(session, w)
    assert row.kind == "public_fact" and row.extra["stale"] is True and row.confidence < 0.9
    assert row.stale_after < clock.now()
    assert res["dropped"]["too_old"] == 1 and res["hooks"] == 0 and res["stale"] == 1
    # the Person Profiler reads it and excludes it as old: never a hook
    reader, _fake = world.reader(session, clock, w)
    out = world.run(session, clock, w, {"linkedin_profile": reader}).output
    for card in out["cards"].values():
        assert all(h["source_url"] != row.source_url for h in card["hooks"])
    none = [e for e in _events(session, "talking_points.none_found") if e.entity_type == "company"]
    assert none and "older than 90 days" in none[0].payload["summary"]


def test_sensitive_and_personal_items_are_dropped(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    search = FakeWebSearch(
        {
            "*": [
                {
                    "url": "https://www.gulfnews.example/dune-line-court",
                    "title": "Dune Line Motors owner in court over a lawsuit",
                    "published_at": _d(clock, 5),
                },
                {
                    "url": "https://www.gulfnews.example/dune-line-wedding",
                    "title": "Khalid Al Mansoori of Dune Line Motors celebrates his wedding",
                    "published_at": _d(clock, 6),
                },
            ]
        },
        now=clock.now(),
    )
    res = _run(session, clock, w, _quiet(web_search=search))
    assert _findings(session, w) == []
    assert res["dropped"]["sensitive_or_personal"] >= 2


def test_daily_search_cap_is_respected(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    for _ in range(3):
        session.add(AdapterCall(capability="web_search", implementation="brave", started_at=clock.now()))
    session.flush()
    search = FakeWebSearch({}, now=clock.now())
    res = _run(
        session, clock, w, _quiet(web_search=search), config={"web_search": {"max_queries_per_day": 3}}
    )
    assert search.queries == [] and res["reasons"]["web_search"] == "daily_query_cap_reached"


# ------------------------------------------------------------------------------------------- website


HOME = """<html><body><nav><a href="/">Home</a><a href="/news">News</a><a href="/cars">Cars</a></nav>
<main><h1>Dune Line Motors</h1></main></body></html>"""
LISTING = """<html><body><nav><ul><li><a href="/news">News</a></li></ul></nav>
<section class="news-list">
  <article><h2><a href="/news/second-showroom">Second showroom opens in Al Quoz</a></h2>
    <time datetime="{d1}">recently</time><p>Twelve new staff for weekend enquiries.</p></article>
  <article><h3><a href="/news/weekend-hours">Weekend opening hours extended to 10pm</a></h3>
    <span class="date">{d2}</span></article>
  <div class="post-item"><a href="/news/portal-listing">Now listed on two car portals</a></div>
  <article><h2><a href="/news/old-launch">Launch of our certified pre-owned programme</a></h2>
    <time datetime="{old}"></time></article>
</section></body></html>"""
POST = """<html><head><meta property="article:published_time" content="{d3}T09:00:00+04:00"></head>
<body><h1>Now listed on two car portals</h1></body></html>"""


def _site(clock) -> FakeWebFetcher:
    d2 = clock.now() - timedelta(days=30)
    return FakeWebFetcher(
        {
            SITE: HOME,
            NEWS: LISTING.format(d1=_d(clock, 8), d2=d2.strftime("%d %B %Y"), old=_d(clock, 200)),
            "https://dunelinemotors.example/news/portal-listing": POST.format(d3=_d(clock, 15)),
        },
        clock=clock,
    )


def test_website_news_page_parse_with_dates(clock) -> None:
    fetcher = _site(clock)
    home = fetcher.fetch(SITE)
    assert news_links(home, ["news", "blog", "press"]) == [NEWS]
    posts = parse_listing(fetcher.fetch(NEWS))
    by_url = {p.url.rsplit("/", 1)[-1]: p for p in posts}
    assert set(by_url) == {"second-showroom", "weekend-hours", "portal-listing", "old-launch"}
    assert by_url["second-showroom"].published.isoformat() == _d(clock, 8)
    assert by_url["second-showroom"].title == "Second showroom opens in Al Quoz"
    assert by_url["weekend-hours"].published.isoformat() == _d(clock, 30)
    assert by_url["portal-listing"].published is None
    post = fetcher.fetch("https://dunelinemotors.example/news/portal-listing")
    assert post_date(post).isoformat() == _d(clock, 15)


def test_website_points_are_stored_with_dates_and_stale_rule(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    w["company"].website = SITE
    res = _run(session, clock, w, _quiet(web_fetch=_site(clock)))
    assert res["reasons"]["website"] == "ok"
    rows = {f.source_url.rsplit("/", 1)[-1]: f for f in _findings(session, w)}
    assert {k: r.kind for k, r in rows.items()} == {
        "second-showroom": "hook",
        "weekend-hours": "hook",
        "portal-listing": "hook",  # dated from the post page's article:published_time
        "old-launch": "public_fact",  # 200 days: stale, never a hook
    }
    assert all(r.extra["source_type"] == "company_website" for r in rows.values())
    assert rows["portal-listing"].extra["published_at"] == _d(clock, 15)


def test_find_date_formats() -> None:
    assert find_date("Posted 2026-10-12 by admin").isoformat() == "2026-10-12"
    assert find_date("12 October 2026").isoformat() == "2026-10-12"
    assert find_date("Oct 12, 2026").isoformat() == "2026-10-12"
    assert find_date("12/10/2026").isoformat() == "2026-10-12"  # day first (UAE)
    assert find_date("10/25/2026").isoformat() == "2026-10-25"  # only valid month first
    assert find_date("no date here") is None


def test_listing_without_dates_is_never_a_point(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    w["company"].website = SITE
    fetcher = FakeWebFetcher(
        {SITE: HOME, NEWS: '<article><h2><a href="/news/x">A post with no date at all</a></h2></article>'},
        clock=clock,
    )
    res = _run(session, clock, w, _quiet(web_fetch=fetcher))
    assert _findings(session, w) == [] and res["reasons"]["website"] == "no_dated_posts"


# ------------------------------------------------------------------------------------------- LinkedIn


def test_linkedin_posts_via_the_budgeted_reader_and_reused_by_the_profiler(session, clock) -> None:
    w = world.build(session, clock)
    reader, fake = world.reader(session, clock, w)
    res = _run(session, clock, w, _quiet(linkedin_profile=reader))
    assert res["reasons"]["linkedin"] == "ok" and res["linkedin_reads"] == 1
    assert fake.calls == [(w["account"].id, world.OWNER_URL)]
    rows = [f for f in _findings(session, w) if f.person_id == w["owner"].id]
    texts = {f.source_url.rsplit("_", 1)[-1]: f for f in rows}
    assert "weekend" in texts and texts["weekend"].kind == "hook"
    assert texts["weekend"].extra["source_type"] == "own_professional_post"
    assert "grad" not in texts and "ramadan" not in texts  # personal / religious: never stored (PP-007)
    reads = list(session.scalars(select(AccountAction).where(AccountAction.kind == "profile_read")))
    assert len(reads) == 1 and reads[0].agent == "person_profiler" and reads[0].reason
    cache = w["owner"].card["linkedin_read"]
    assert all("son" not in p["text"] for p in cache["profile"]["posts"])
    # the Person Profiler reuses the read: no second read of the 50, and the post is a hook on the card
    out = world.run(session, clock, w, {"linkedin_profile": reader}).output
    assert len(fake.calls) == 1
    card = out["cards"][w["owner"].id]
    assert any("weekend" in h["source_url"] for h in card["hooks"])
    assert any(r["action"] == "linkedin_read_reused" for r in out["run_log"])


def test_linkedin_read_cap_is_respected(session, clock) -> None:
    w = world.build(session, clock)
    for _ in range(50):
        session.add(
            AccountAction(
                sending_account_id=w["account"].id,
                kind="profile_read",
                status="done",
                agent="buyer_mapper",
                occurred_at=clock.now(),
            )
        )
    session.flush()
    reader, fake = world.reader(session, clock, w)
    res = _run(session, clock, w, _quiet(linkedin_profile=reader))
    assert fake.calls == []  # the 51st read never reaches the provider
    assert res["reasons"]["linkedin"] == "daily_read_cap_reached"


def test_linkedin_people_per_company_cap_and_switch(session, clock) -> None:
    w = world.build(session, clock)
    w["manager"].profile_url = "https://www.linkedin.com/in/fixture-sara"
    reader, fake = world.reader(session, clock, w)
    _run(
        session, clock, w, _quiet(linkedin_profile=reader), config={"linkedin": {"max_people_per_company": 1}}
    )
    assert len(fake.calls) == 1
    w["campaign"].options = {"linkedin_profile_reading": False}
    session.flush()
    reader2, fake2 = world.reader(session, clock, w)
    res = _run(session, clock, w, _quiet(linkedin_profile=reader2), force=True)
    assert fake2.calls == [] and res["reasons"]["linkedin"] == "linkedin_profile_reading_off"


def test_a_raw_reader_is_refused(session, clock) -> None:
    w = world.build(session, clock)
    _reader, fake = world.reader(session, clock, w)
    res = _run(session, clock, w, _quiet(linkedin_profile=fake))
    assert fake.calls == [] and res["reasons"]["linkedin"] == "reader_not_budgeted"


# ------------------------------------------------------------------------------------------- nothing found


def test_nothing_found_records_why(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    res = _run(session, clock, w, _quiet())
    assert res["none_found"] is True and res["stored"] == 0
    (company,) = [e for e in _events(session, "talking_points.none_found") if e.entity_type == "company"]
    assert company.payload["reasons"] == {
        "web_search": "no_results",
        "website": "homepage_unreachable",
        "linkedin": "linkedin_profile_reading_off",
    }
    assert "LinkedIn profile reading is off" in company.payload["summary"]
    people = {e.entity_id for e in _events(session, "talking_points.none_found") if e.entity_type == "person"}
    assert people == {w["owner"].id, w["manager"].id}
    (done,) = _events(session, "talking_points.collected")
    assert done.payload["stored"] == 0


def test_web_search_not_configured_is_a_reason_not_a_failure(session, clock, monkeypatch) -> None:
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
    from paralax.adapters.registry import get_adapter

    with pytest.raises(AdapterNotConfigured):
        get_adapter("web_search", "brave")
    w = world.build(session, clock, reading=False)
    res = _run(session, clock, w, {"web_fetch": _no_site()}, config={})
    assert res["reasons"]["web_search"] in ("no_results", "not_configured")


def test_rerun_is_idempotent_and_refresh_window_skips(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    search = FakeWebSearch(
        {
            "*": [
                {
                    "url": "https://www.gulfnews.example/dl",
                    "title": "Dune Line Motors adds 3 brands",
                    "published_at": _d(clock, 4),
                }
            ]
        },
        now=clock.now(),
    )
    _run(session, clock, w, _quiet(web_search=search))
    assert _run(session, clock, w, _quiet(web_search=search))["skipped"] == "collected_recently"
    _run(session, clock, w, _quiet(web_search=search), force=True)
    assert len(_findings(session, w)) == 1


def test_not_approved_company_is_skipped(session, clock) -> None:
    w = world.build(session, clock, approved=False)
    search = FakeWebSearch({}, now=clock.now())
    assert _run(session, clock, w, _quiet(web_search=search))["skipped"] == "not_on_approved_target_list"
    assert search.queries == []


def test_job_handler(session, clock) -> None:
    from paralax.core.config import Settings
    from paralax.orchestrator.handlers import JobContext, get_handler
    from paralax.orchestrator.queue import enqueue
    from paralax.orchestrator.talking_points import JOB_KIND

    w = world.build(session, clock, reading=False)
    job = enqueue(
        session, kind=JOB_KIND, payload={"campaign_id": w["campaign"].id}, idempotency_key="tp:1", clock=clock
    )
    ctx = JobContext(session=session, clock=clock, settings=Settings(), worker_id="t")
    out = get_handler(JOB_KIND)(ctx, job)
    assert w["cc"].id in out["companies"]
    assert _events(session, "talking_points.collected")


# ------------------------------------------------------------------------------------------- real adapters


def test_unipile_profile_reader_request_shapes() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/posts"):
            return httpx.Response(
                200,
                json={
                    "object": "PostList",
                    "items": [
                        {
                            "share_url": "https://www.linkedin.com/posts/fixture-khalid_x",
                            "parsed_datetime": "2026-11-01T10:00:00.000Z",
                            "text": "We now answer every enquiry within 5 minutes",
                            "is_repost": False,
                        },
                        {"share_url": "https://www.linkedin.com/posts/r", "text": "x", "is_repost": True},
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "object": "UserProfile",
                "provider_id": "ACoFIXTURE",
                "public_identifier": "fixture-khalid",
                "first_name": "Khalid",
                "last_name": "Al Mansoori",
                "headline": "Owner at Dune Line Motors",
                "work_experience": [
                    {"position": "Owner", "company": "Dune Line Motors", "start": "3/2014", "end": None},
                    {"position": "Analyst", "company": "Fixture Bank", "start": "2010", "end": "2014"},
                ],
            },
        )

    client = UnipileClient("api1.unipile.com:13111", "k", transport=httpx.MockTransport(handler))
    out = UnipileProfileReader(client).read_profile("acc-1", "https://www.linkedin.com/in/fixture-khalid/")
    user, posts = seen
    assert user.url.path == "/api/v1/users/fixture-khalid"
    assert user.url.params["account_id"] == "acc-1" and user.url.params["notify"] == "false"
    assert posts.url.path == "/api/v1/users/ACoFIXTURE/posts" and posts.url.params["limit"] == "10"
    assert out["name"] == "Khalid Al Mansoori"
    assert out["current_positions"] == [
        {
            "company": "Dune Line Motors",
            "title": "Owner",
            "start": "2014-03",
            "end": "",
            "current": True,
            "company_id": "",
        }
    ]
    assert out["posts"][0]["date"].startswith("2026-11-01") and out["posts"][1]["kind"] == "reshare"
    assert profile_identifier("ACoFIXTURE") == "ACoFIXTURE"
    assert parse_profile({})["posts"] == []


def test_unipile_profile_reader_is_registered_behind_the_budget(session, clock, monkeypatch) -> None:
    from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
    from paralax.adapters.registry import get_adapter, implementations

    assert "unipile" in implementations("linkedin_profile")
    monkeypatch.setenv("UNIPILE_DSN", "api1.unipile.com:13111")
    monkeypatch.setenv("UNIPILE_API_KEY", "k")
    w = world.build(session, clock)
    r = get_adapter("linkedin_profile", "unipile", session=session, campaign_id=w["campaign"].id, clock=clock)
    assert isinstance(r, BudgetedProfileReader) and isinstance(r.inner, UnipileProfileReader)


def test_brave_news_request_shape_and_parse(clock) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "type": "news",
                "results": [
                    {
                        "url": "https://www.gulfnews.example/a",
                        "title": "Dune Line <strong>Motors</strong> expands",
                        "description": "New &amp; bigger",
                        "page_age": "2026-11-02T08:00:00",
                        "age": "1 week ago",
                        "meta_url": {"hostname": "www.gulfnews.example"},
                    },
                    {"url": "https://x.example/b", "title": "Undated", "age": ""},
                    {"title": "no url"},
                ],
            },
        )

    s = BraveNewsSearch("key-1", transport=httpx.MockTransport(handler), clock=clock)
    res = s.search_news('"Dune Line Motors"', language="en", count=5, max_age_days=30)
    (req,) = seen
    assert str(req.url).startswith("https://api.search.brave.com/res/v1/news/search")
    assert req.headers["X-Subscription-Token"] == "key-1"
    assert req.url.params["q"] == '"Dune Line Motors"' and req.url.params["count"] == "5"
    assert req.url.params["freshness"] == f"{_d(clock, 30)}to{clock.now().date().isoformat()}"
    assert "country" not in req.url.params
    assert [r.url for r in res] == ["https://www.gulfnews.example/a", "https://x.example/b"]
    assert res[0].title == "Dune Line Motors expands" and res[0].description == "New & bigger"
    assert res[0].published_at == datetime(2026, 11, 2, 8, 0, tzinfo=UTC)
    assert res[0].publisher == "gulfnews.example" and res[1].published_at is None


def test_brave_missing_key_is_not_configured() -> None:
    with pytest.raises(AdapterNotConfigured):
        BraveNewsSearch("")


def test_page_model_unused_guard() -> None:
    p = Page(url=SITE, status=200, final_url=SITE, html="", fetched_at=datetime.now(UTC))
    assert parse_listing(p) == [] and post_date(p) is None


def test_exa_news_request_shape_and_parse(clock) -> None:
    """Exa is the default web search (owner, 13 Nov 2026): POST /search, x-api-key, news category."""
    import json as _json

    from paralax.adapters.impl.web_search_exa import ExaNewsSearch

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "requestId": "r1",
                "results": [
                    {
                        "url": "https://www.gulfnews.example/a",
                        "title": "Dune Line  Motors expands",
                        "publishedDate": "2026-11-02T00:00:00.000Z",
                        "highlights": ["Opens a second", "showroom in Al Quoz."],
                    },
                    {"url": "https://x.example/b", "title": "Undated"},
                    {"title": "no url"},
                ],
            },
        )

    s = ExaNewsSearch("key-1", transport=httpx.MockTransport(handler), clock=clock)
    res = s.search_news('"Dune Line Motors"', country="ae", language="en", count=5, max_age_days=30)
    (req,) = seen
    assert req.method == "POST" and str(req.url) == "https://api.exa.ai/search"
    assert req.headers["x-api-key"] == "key-1"
    body = _json.loads(req.content)
    assert body["query"] == '"Dune Line Motors"' and body["numResults"] == 5
    assert body["category"] == "news" and body["type"] == "auto" and body["userLocation"] == "AE"
    assert body["startPublishedDate"].startswith(_d(clock, 30)) and body["startPublishedDate"].endswith("Z")
    assert body["contents"]["highlights"]
    assert [r.url for r in res] == ["https://www.gulfnews.example/a", "https://x.example/b"]
    assert res[0].title == "Dune Line Motors expands"
    assert res[0].description == "Opens a second showroom in Al Quoz."
    assert res[0].published_at == datetime(2026, 11, 2, 0, 0, tzinfo=UTC)
    assert res[0].publisher == "gulfnews.example" and res[1].published_at is None


def test_exa_missing_key_is_not_configured_and_is_the_default() -> None:
    from paralax.adapters import registry
    from paralax.adapters.impl.web_search_exa import ExaNewsSearch

    with pytest.raises(AdapterNotConfigured):
        ExaNewsSearch("")
    assert registry.DEFAULTS["web_search"] == "exa"
    assert {"exa", "brave"} <= set(registry.implementations("web_search"))


def test_exa_out_of_credits_is_permanent_and_rate_limit_retryable(clock) -> None:
    from paralax.adapters.impl.web_search_exa import ExaNewsSearch
    from paralax.orchestrator.errors import Permanent, Retryable

    for status, err in ((402, Permanent), (401, Permanent), (429, Retryable), (503, Retryable)):
        s = ExaNewsSearch(
            "k", transport=httpx.MockTransport(lambda r, st=status: httpx.Response(st, json={})), clock=clock
        )
        with pytest.raises(err):
            s.search_news("x")
