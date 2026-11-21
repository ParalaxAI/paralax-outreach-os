"""Listings contract: the fake, the httpx directory reader, the Apify and TinyFish readers (respx-mocked
HTTP in the documented shapes) and the router all return rows that pass the same checks. No live network."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx

from paralax.adapters.capabilities.listings import Listing, ListingsSource
from paralax.adapters.contracts.listings import check_listing, check_listings_page
from paralax.adapters.impl._common import AdapterAuthError, AdapterNotConfigured
from paralax.adapters.impl.listings_apify import ApifyListings, actor_url
from paralax.adapters.impl.listings_fake import FakeListings
from paralax.adapters.impl.listings_httpx import HttpxListings, json_ld_business
from paralax.adapters.impl.listings_router import RouterListings
from paralax.adapters.impl.listings_tinyfish import URL as TINYFISH_URL
from paralax.adapters.impl.listings_tinyfish import TinyFishListings, start_url
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.adapters.impl.web_fetch_httpx import PoliteFetcher
from paralax.orchestrator.errors import Permanent, Retryable

# ------------------------------------------------------------------------- fixtures (documented shapes)

DUBICARS = "https://www.dubicars.com"


def _card(cid: int, name: str, loc: str, cars: int, lat: float, lng: float, slug: str) -> str:
    url = f"{DUBICARS}/dealers/{slug}-{cid}"
    return (
        f'<div class="dealer-card"><a class="get-directions" href="https://maps.google.com/?q={lat},{lng}" '
        f'data-dealer-id="{cid}" data-dealer-name="{name}" data-dealer-location="{loc}">Get directions</a>'
        f'<a class="see-all-cars" href="{url}" data-dealer-id="{cid}" data-dealer-name="{name}" '
        f'data-dealer-location="{loc}" data-cars-count="{cars}">See all cars</a>'
        f'<button class="call-dealer" data-dealer-id="{cid}" data-dealer-name="{name}">Call</button></div>'
    )


DIRECTORY_P1 = (
    "<html><body>"
    + _card(1477, "555 Motors", "Dubai", 10, 25.173948, 55.368484, "dubai-555-motors")
    + _card(3400, "1of10 Motors &amp; Co", "Dubai", 30, 25.17, 55.37, "dubai-1of10-motors")
    + f'<a href="{DUBICARS}/dealers/dubai?page=2">2</a></body></html>'
)
DIRECTORY_P2 = "<html><body>" + _card(
    2516, "777 Cars Trading", "Dubai", 4, 25.1, 55.3, "dubai-777-cars-trading"
)
DIRECTORY_P2 += "</body></html>"
DEALER_PAGE = (
    '<html><head><script type="application/ld+json">'
    + json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "AutoDealer",
            "name": "555 Motors",
            "address": {
                "@type": "PostalAddress",
                "streetAddress": "Showroom 84, Auto Market, Dubai",
                "addressLocality": "Dubai",
                "addressCountry": "AE",
            },
            "url": f"{DUBICARS}/dealers/dubai-555-motors-1477",
            "sameAs": "https://www.555motors.ae/",
            "telephone": "+971554512254",
            "email": "someone@gmail.com",
            "geo": {"@type": "GeoCoordinates", "latitude": 25.173948, "longitude": 55.368484},
            "priceRange": "AED 29,999 - AED 595,000",
        }
    )
    + "</script></head><body>dealer</body></html>"
)

BOOKING_ITEMS = [
    {
        "order": 1,
        "url": "https://www.booking.com/hotel/ae/rove-downtown.html?aid=1",
        "name": "Rove Downtown",
        "type": "Hotel",
        "stars": 3,
        "rating": 8.7,
        "reviews": 21456,
        "price": 450.0,
        "currency": "AED",
        "address": {
            "full": "312 Al Sa'ada Street, Downtown Dubai, Dubai",
            "region": "Dubai",
            "country": "AE",
        },
        "location": {"lat": "25.1925", "lng": "55.2803"},
    },
    {"url": "https://www.booking.com/hotel/ae/no-name.html"},  # no name: dropped
    {"name": "Elsewhere", "url": "https://example.com/hotel"},  # not a booking.com page: dropped
]
AGODA_ITEMS = [
    {
        "property-id": 123,
        "name": "Ibis Al Rigga",
        "type": "Hotel",
        "star-rating": 2,
        "review-score": 7.9,
        "review-count": 3200,
        "price-per-night": 199,
        "currency": "AED",
        "area": "Deira",
        "city": "Dubai",
        "country": "United Arab Emirates",
        "latitude": 25.263,
        "longitude": 55.323,
        "url": "https://www.agoda.com/ibis-al-rigga/hotel/dubai-ae.html",
    }
]
TINYFISH_RESULT = {
    "listings": [
        {
            "name": "Studio Nest Interiors",
            "listing_url": "https://www.houzz.com/professionals/interior-designers/studio-nest-pfvwus-pf~1",
            "website": "https://studionest.ae",
            "phones": ["+971 4 555 1234", "not a number"],
            "address": "Al Quoz, Dubai",
            "city": "Dubai",
            "rating": 4.9,
            "rating_scale": 5,
            "review_count": 18,
            "category": "Interior Designers & Decorators",
        },
        {
            "name": "Houzz-only Studio",
            "listing_url": "https://www.houzz.com/professionals/interior-designers/houzz-only-pfvwus-pf~2",
            "website": "https://www.houzz.com/pro/houzz-only",  # a platform page: never the own website
        },
        {"name": "No URL Studio"},
    ],
    "next_page_url": "https://www.houzz.com/professionals/interior-designers/dubai-ae-probr0-bo~t_11785?fi=15",
}


def _tinyfish_ok(result: Any) -> dict[str, Any]:
    return {
        "run_id": "run-1",
        "status": "COMPLETED",
        "started_at": "2026-11-21T08:00:00Z",
        "finished_at": "2026-11-21T08:01:00Z",
        "num_of_steps": 14,
        "result": result,
        "error": None,
    }


# ----------------------------------------------------------------------------------------- the shared suite


def _fake() -> FakeListings:
    rows = [
        Listing(
            platform="booking.com",
            name=f"Hotel {i}",
            listing_url=f"https://www.booking.com/hotel/ae/h{i}.html",
            city="Dubai",
            rating=8.0,
            rating_scale=10,
            star_class=4,
        )
        for i in range(25)
    ]
    return FakeListings(rows, page_size=10)


@pytest.fixture(params=["fake", "httpx", "apify", "tinyfish"])
def case(request) -> Any:
    """(source, platform, query) with the HTTP behind it mocked."""
    if request.param == "fake":
        yield _fake(), "booking.com", "hotels"
        return
    if request.param == "httpx":
        pages = {
            f"{DUBICARS}/dealers/dubai": DIRECTORY_P1,
            f"{DUBICARS}/dealers/dubai?page=2": DIRECTORY_P2,
            f"{DUBICARS}/dealers/dubai-555-motors-1477": DEALER_PAGE,
        }
        yield HttpxListings(FakeWebFetcher(pages)), "dubicars.com", "used car dealers"
        return
    with respx.mock(assert_all_called=False) as router:
        if request.param == "apify":
            router.post(actor_url("voyager~booking-scraper")).respond(201, json=BOOKING_ITEMS)
            yield ApifyListings("tok"), "booking.com", "hotels"
        else:
            router.post(TINYFISH_URL).respond(200, json=_tinyfish_ok(TINYFISH_RESULT))
            yield TinyFishListings("key"), "houzz.com", "interior designers"


def test_protocol_and_first_page(case) -> None:
    source, platform, query = case
    assert isinstance(source, ListingsSource)
    page = source.search(platform, query, location="Dubai", limit=10)
    assert page.listings, "the documented sample yields listings"
    check_listings_page(page, platform=platform, limit=10)


def test_empty_query_is_permanent(case) -> None:
    source, platform, _ = case
    with pytest.raises(Permanent):
        source.search(platform, "  ", location="Dubai")


# ----------------------------------------------------------------------------------------- fake


def test_fake_pages_and_location_filter() -> None:
    src = _fake()
    seen, token = [], None
    while True:
        page = src.search("https://www.booking.com/", "hotels", location="Dubai", page_token=token, limit=10)
        seen += [li.listing_url for li in page.listings]
        token = page.next_page_token
        if not token:
            break
    assert len(seen) == 25 == len(set(seen))
    assert src.search("booking.com", "hotels", location="Sharjah").listings == []
    assert src.detail(seen[0]).listing_url == seen[0]


# ----------------------------------------------------------------------------------------- httpx (DubiCars)


def test_httpx_directory_cards_pagination_and_detail() -> None:
    pages = {
        f"{DUBICARS}/dealers/dubai": DIRECTORY_P1,
        f"{DUBICARS}/dealers/dubai?page=2": DIRECTORY_P2,
        f"{DUBICARS}/dealers/dubai-555-motors-1477": DEALER_PAGE,
    }
    fetcher = FakeWebFetcher(pages)
    src = HttpxListings(fetcher)
    p1 = src.search("dubicars.com", "used car dealers", location="Dubai")
    assert [li.name for li in p1.listings] == ["555 Motors", "1of10 Motors & Co"]  # entities unescaped
    first = p1.listings[0]
    assert first.extra == {"cars_listed": 10}
    assert first.location is not None and abs(first.location.latitude - 25.173948) < 1e-6
    assert first.phones == [] and first.website is None  # the card hides the phone
    assert p1.next_page_token == "2"  # noqa: S105 - a page number, not a secret
    p2 = src.search("dubicars.com", "used car dealers", location="Dubai", page_token=p1.next_page_token)
    assert [li.name for li in p2.listings] == ["777 Cars Trading"] and p2.next_page_token is None
    full = src.detail(first.listing_url)
    check_listing(full, platform="dubicars.com")
    assert full.phones == ["+971554512254"]
    assert full.website == "https://www.555motors.ae/"
    assert full.price_band == "AED 29,999 - AED 595,000"
    assert "gmail" not in full.model_dump_json()  # personal email in the JSON-LD is not taken (MM-040)
    assert fetcher.fetched == [
        f"{DUBICARS}/dealers/dubai",
        f"{DUBICARS}/dealers/dubai?page=2",
        first.listing_url,
    ]


def test_httpx_respects_robots_through_the_polite_fetcher() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{DUBICARS}/robots.txt").respond(200, text="User-agent: *\nDisallow: /dealers\n")
        src = HttpxListings(PoliteFetcher(sleep=lambda s: None))
        with pytest.raises(Permanent):  # RobotsDisallowed is Permanent
            src.search("dubicars.com", "used car dealers", location="Dubai")
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{DUBICARS}/robots.txt").respond(200, text="User-agent: *\nDisallow: /search\n")
        router.get(f"{DUBICARS}/dealers/sharjah").respond(200, html=DIRECTORY_P1.replace("Dubai", "Sharjah"))
        src = HttpxListings(PoliteFetcher(sleep=lambda s: None))
        page = src.search("dubicars.com", "used car dealers", location="Sharjah")
        assert [li.city for li in page.listings] == ["Sharjah", "Sharjah"]


def test_httpx_unknown_platform_and_missing_json_ld() -> None:
    src = HttpxListings(FakeWebFetcher({"https://www.example.com/x": "<html>nothing</html>"}))
    with pytest.raises(Permanent):
        src.search("booking.com", "hotels", location="Dubai")
    with pytest.raises(Permanent):
        src.detail("https://www.example.com/x")
    assert json_ld_business('<script type="application/ld+json">{not json</script>') is None


# ----------------------------------------------------------------------------------------- Apify


def test_apify_booking_request_and_parse() -> None:
    with respx.mock() as router:
        route = router.post(actor_url("voyager~booking-scraper")).respond(201, json=BOOKING_ITEMS)
        src = ApifyListings("tok")
        page = src.search("booking.com", "hotels", location="Dubai", limit=50)
        req = route.calls.last.request
        assert req.headers["Authorization"] == "Bearer tok"
        body = json.loads(req.content)
        assert body["search"] == "Dubai, United Arab Emirates" and body["maxItems"] == 50
        assert req.url.params["maxItems"] == "50"
    assert len(page.listings) == 1 and page.next_page_token is None
    li = page.listings[0]
    assert li.listing_url == "https://www.booking.com/hotel/ae/rove-downtown.html"  # tracking query dropped
    assert (li.star_class, li.rating, li.rating_scale, li.review_count) == (3, 8.7, 10.0, 21456)
    assert li.location is not None and li.price_band == "AED 450 per night"
    nxt = "x"  # noqa: S105 - a page token, not a secret
    assert src.search("booking.com", "hotels", location="Dubai", page_token=nxt).listings == []


def test_apify_agoda_parse_and_detail() -> None:
    with respx.mock() as router:
        router.post(actor_url("memo23~agoda-scraper")).respond(201, json=AGODA_ITEMS)
        src = ApifyListings("tok")
        page = src.search("agoda.com", "hotels", location="Dubai")
        check_listings_page(page, platform="agoda.com", limit=50)
        li = page.listings[0]
        assert (li.listing_id, li.star_class, li.review_count, li.city) == ("123", 2, 3200, "Dubai")
        full = src.detail(li.listing_url)
        assert full.name == "Ibis Al Rigga"


def test_apify_errors() -> None:
    with pytest.raises(AdapterNotConfigured):
        ApifyListings("")
    with respx.mock() as router:
        router.post(actor_url("voyager~booking-scraper")).respond(408, text="timeout")
        with pytest.raises(Retryable):
            ApifyListings("tok").search("booking.com", "hotels", location="Dubai")
    with pytest.raises(Permanent):
        ApifyListings("tok").search("houzz.com", "designers", location="Dubai")  # no actor


# ----------------------------------------------------------------------------------------- TinyFish


def test_tinyfish_request_shape_and_parse() -> None:
    with respx.mock() as router:
        route = router.post(TINYFISH_URL).respond(200, json=_tinyfish_ok(TINYFISH_RESULT))
        src = TinyFishListings("secret-key")
        page = src.search("houzz.com", "interior designers", location="Dubai", limit=10)
        req = route.calls.last.request
        assert req.headers["X-API-Key"] == "secret-key"
        body = json.loads(req.content)
        assert body["url"] == "https://www.houzz.com/" and "Dubai, United Arab Emirates" in body["goal"]
        assert "do not log in" in body["goal"] and body["agent_config"]["max_steps"] >= 1
        assert body["proxy_config"] == {"enabled": True, "country_code": "AE"}
    names = [li.name for li in page.listings]
    assert names == ["Studio Nest Interiors", "Houzz-only Studio"]
    assert page.listings[0].phones == ["+97145551234"] and page.listings[0].website == "https://studionest.ae"
    assert page.listings[1].website is None
    assert page.next_page_token and page.next_page_token.startswith("https://www.houzz.com/")


def test_tinyfish_next_page_starts_from_the_token_and_string_results_parse() -> None:
    token = TINYFISH_RESULT["next_page_url"]
    with respx.mock() as router:
        route = router.post(TINYFISH_URL).respond(
            200, json=_tinyfish_ok(json.dumps({"listings": [], "next_page_url": None}))
        )
        page = TinyFishListings("k").search("houzz.com", "x", location="Dubai", page_token=token)
        assert json.loads(route.calls.last.request.content)["url"] == token
    assert page.listings == [] and page.next_page_token is None


def test_tinyfish_start_urls() -> None:
    assert start_url("booking.com", "hotels", "Abu Dhabi").startswith(
        "https://www.booking.com/searchresults.html?ss=Abu+Dhabi%2C+United+Arab+Emirates"
    )
    assert start_url("yellowpages-uae.com", "Interior Designers", "Dubai").endswith("/uae/interior-designers")
    assert start_url("dubicars.com", "x", "Ras Al Khaimah").endswith("/dealers/ras-al-khaimah")


@pytest.mark.parametrize(
    ("status", "payload", "exc"),
    [
        (
            200,
            {
                "status": "FAILED",
                "error": {"code": "SITE_BLOCKED", "message": "blocked", "category": "AGENT_FAILURE"},
            },
            Permanent,
        ),
        (
            200,
            {"status": "FAILED", "error": {"code": "X", "message": "wallet", "category": "BILLING_FAILURE"}},
            AdapterAuthError,
        ),
        (
            200,
            {
                "status": "FAILED",
                "error": {"code": "INTERNAL_ERROR", "message": "x", "category": "SYSTEM_FAILURE"},
            },
            Retryable,
        ),
        (401, {"error": {"code": "INVALID_API_KEY", "message": "bad key"}}, AdapterAuthError),
        (429, {"error": {"code": "RATE_LIMIT_EXCEEDED", "message": "slow down"}}, Retryable),
    ],
)
def test_tinyfish_errors(status, payload, exc) -> None:
    with respx.mock() as router:
        router.post(TINYFISH_URL).respond(status, json=payload)
        with pytest.raises(exc):
            TinyFishListings("k").search("houzz.com", "designers", location="Dubai")


def test_tinyfish_needs_a_key_and_detail_keeps_the_url() -> None:
    with pytest.raises(AdapterNotConfigured):
        TinyFishListings("")
    url = "https://www.yellowpages-uae.com/uae/interior-designers/acme-123"
    with respx.mock() as router:
        router.post(TINYFISH_URL).respond(
            200, json=_tinyfish_ok({"name": "Acme Interiors", "phones": ["04 333 2222"], "website": None})
        )
        li = TinyFishListings("k").detail(url)
    check_listing(li, platform="yellowpages-uae.com")
    assert li.listing_url == url and li.phones == ["+97143332222"]


def test_tinyfish_meters_each_run(session, clock) -> None:
    from sqlalchemy import select

    from paralax.adapters.impl._common import Meter
    from paralax.db.models import AdapterCall

    with respx.mock() as router:
        router.post(TINYFISH_URL).respond(200, json=_tinyfish_ok(TINYFISH_RESULT))
        TinyFishListings("k", meter=Meter(session=session, clock=clock)).search(
            "houzz.com", "designers", location="Dubai"
        )
    call = session.scalars(select(AdapterCall)).one()
    assert (call.capability, call.implementation, call.ok) == ("listings", "tinyfish", True)
    assert call.cost_usd > 0


# ----------------------------------------------------------------------------------------- router + switch


class _Ctx:
    campaign_id, session, job_id, clock, config = "c1", None, None, None, {}


def test_router_sends_each_platform_to_its_reader(monkeypatch) -> None:
    built: list[str] = []
    readers = {
        "httpx": FakeListings(
            [Listing(platform="dubicars.com", name="D", listing_url=f"{DUBICARS}/dealers/d-1")]
        ),
        "apify": FakeListings(
            [Listing(platform="booking.com", name="H", listing_url="https://www.booking.com/hotel/ae/h.html")]
        ),
    }

    def get_adapter(cap: str, impl: str, **kw: Any) -> Any:
        built.append(impl)
        if impl == "tinyfish":
            raise AdapterNotConfigured("TINYFISH_API_KEY is not set")
        return readers[impl]

    monkeypatch.setattr("paralax.adapters.registry.get_adapter", get_adapter)
    router = RouterListings(_Ctx())
    assert router.search("dubicars.com", "dealers", location="").listings[0].name == "D"
    assert router.search("https://www.booking.com", "hotels", location="").listings[0].name == "H"
    assert router.used == {"dubicars.com": "httpx", "booking.com": "apify"}
    with pytest.raises(AdapterNotConfigured, match="TINYFISH_API_KEY"):
        router.search("houzz.com", "designers", location="Dubai")
    assert router.detail(f"{DUBICARS}/dealers/d-1").name == "D"
    custom = RouterListings(_Ctx(), {"booking.com": ["httpx"]})
    assert custom._readers("booking.com") == ["httpx"]


def test_registry_gates_listing_readers_on_the_owner_switch(session, clock) -> None:
    from paralax.adapters.registry import get_adapter
    from paralax.db.models import Campaign
    from paralax.services.campaign_options import listing_scraping, set_listing_scraping

    camp = Campaign(name="Hotels", status="active")
    session.add(camp)
    session.flush()
    assert listing_scraping(camp) is False  # off by default
    for impl in ("router", "httpx", "apify", "tinyfish"):
        with pytest.raises(AdapterNotConfigured, match="listing_scraping is off"):
            get_adapter("listings", impl, campaign_id=camp.id, session=session)
    with pytest.raises(AdapterNotConfigured, match="needs a campaign"):
        get_adapter("listings", "httpx", session=session)
    assert isinstance(
        get_adapter("listings", campaign_id=camp.id, session=session), FakeListings
    )  # test default
    set_listing_scraping(session, camp, True, user_id="admin-1", clock=clock)
    assert listing_scraping(camp) is True
    assert isinstance(get_adapter("listings", "httpx", campaign_id=camp.id, session=session), HttpxListings)
    assert isinstance(get_adapter("listings", "router", campaign_id=camp.id, session=session), RouterListings)


def test_httpx_transport_errors_are_retryable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with respx.mock() as router:
        router.post(TINYFISH_URL).mock(side_effect=boom)
        with pytest.raises(Retryable):
            TinyFishListings("k").search("houzz.com", "designers", location="Dubai")
