"""Reviews contract: fake, Apify and Outscraper (respx-mocked, documented shapes) normalise identically."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from paralax.adapters.capabilities.reviews import Review, ReviewsSource
from paralax.adapters.contracts import check_reviews
from paralax.adapters.impl.reviews_apify import URL as APIFY_URL
from paralax.adapters.impl.reviews_apify import ApifyReviews
from paralax.adapters.impl.reviews_fake import FakeReviews
from paralax.adapters.impl.reviews_outscraper import BASE as OS_BASE
from paralax.adapters.impl.reviews_outscraper import OutscraperReviews
from paralax.orchestrator.errors import Permanent, Retryable

PLACE = "ChIJN1t_tDeuEmsRUsoyG83frY4"
T0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


def _dataset() -> list[Review]:
    out = []
    for i in range(30):
        answered = i % 3 == 0
        out.append(
            Review(
                review_id=f"rv{i:02d}",
                place_id=PLACE,
                author_name=f"Reviewer {i}",
                rating=(i % 5) + 1,
                text=f"Review text {i}",
                language="en",
                published_at=T0 - timedelta(days=i),
                owner_response_text="Thanks!" if answered else None,
                owner_response_at=(T0 - timedelta(days=i) + timedelta(hours=5)) if answered else None,
                source_url=f"https://www.google.com/maps/reviews/data=rv{i}",
            )
        )
    return out


def _iso(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z") if dt else None


def _apify_item(r: Review, personal: bool) -> dict:
    item = {
        "reviewId": r.review_id,
        "placeId": r.place_id,
        "title": "Acme Motors",
        "stars": r.rating,
        "text": r.text,
        "publishedAtDate": _iso(r.published_at),
        "responseFromOwnerText": r.owner_response_text,
        "responseFromOwnerDate": _iso(r.owner_response_at),
        "reviewUrl": r.source_url,
        "originalLanguage": r.language,
        "language": "en",
        "likesCount": 0,
    }
    if personal:
        item.update(name=r.author_name, reviewerId="123", reviewerUrl="https://x")
    return item


def _outscraper_review(r: Review) -> dict:
    return {
        "review_id": r.review_id,
        "author_title": r.author_name,
        "review_text": r.text,
        "review_rating": r.rating,
        "review_timestamp": int(r.published_at.timestamp()),
        "review_datetime_utc": r.published_at.strftime("%m/%d/%Y %H:%M:%S"),
        "owner_answer": r.owner_response_text,
        "owner_answer_timestamp": int(r.owner_response_at.timestamp()) if r.owner_response_at else None,
        "review_link": r.source_url,
    }


def _mock_apify(router: respx.MockRouter, data: list[Review], seen: list) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"body": body, "params": dict(request.url.params), "headers": dict(request.headers)})
        rows = data
        if body.get("reviewsStartDate"):
            start = datetime.fromisoformat(body["reviewsStartDate"]).replace(tzinfo=UTC)
            rows = [r for r in rows if r.published_at >= start]
        rows = rows[: body["maxReviews"]]
        return httpx.Response(201, json=[_apify_item(r, body["personalData"]) for r in rows])

    router.post(APIFY_URL).mock(side_effect=handler)


def _mock_outscraper(router: respx.MockRouter, data: list[Review], seen: list) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append({"params": params, "headers": dict(request.headers)})
        rows = data
        if "cutoff" in params:
            rows = [r for r in rows if r.published_at.timestamp() >= int(params["cutoff"])]
        rows = rows[: int(params["reviewsLimit"])]
        place = {
            "name": "Acme Motors",
            "place_id": PLACE,
            "reviews_data": [_outscraper_review(r) for r in rows],
        }
        return httpx.Response(200, json={"id": "req-1", "status": "Success", "data": [place]})

    router.get(f"{OS_BASE}/maps/reviews-v3").mock(side_effect=handler)


@pytest.fixture(params=["fake", "apify", "outscraper"])
def make(request):
    """Returns a builder: make(keep_author=False) -> ReviewsSource."""
    data = _dataset()
    if request.param == "fake":
        yield lambda keep_author=False: FakeReviews({PLACE: data}, keep_author=keep_author)
        return
    with respx.mock(assert_all_called=False) as router:
        seen: list = []
        if request.param == "apify":
            _mock_apify(router, data, seen)
            yield lambda keep_author=False: ApifyReviews("tok", keep_author=keep_author)
        else:
            _mock_outscraper(router, data, seen)
            yield lambda keep_author=False: OutscraperReviews("key", keep_author=keep_author)


def test_protocol(make) -> None:
    assert isinstance(make(), ReviewsSource)


def test_fetch_is_capped_newest_first_and_minimised(make) -> None:
    got = make().fetch(PLACE, max_reviews=10)
    check_reviews(got, max_reviews=10)
    assert [r.review_id for r in got] == [f"rv{i:02d}" for i in range(10)]
    r0 = got[0]
    assert r0.place_id == PLACE and r0.owner_response_text == "Thanks!"
    assert r0.owner_response_at == T0 + timedelta(hours=5)


def test_since_filters_old_reviews(make) -> None:
    since = T0 - timedelta(days=4, hours=1)
    got = make().fetch(PLACE, max_reviews=200, since=since)
    check_reviews(got, max_reviews=200, since=since)
    assert len(got) == 5


def test_keep_author_true_keeps_names(make) -> None:
    got = make(keep_author=True).fetch(PLACE, max_reviews=3)
    check_reviews(got, max_reviews=3, keep_author=True)
    assert got[0].author_name == "Reviewer 0"


def test_empty_place_is_permanent(make) -> None:
    src = make()
    if isinstance(src, FakeReviews):
        assert src.fetch("unknown-place") == []
        return
    with pytest.raises(Permanent):
        src.fetch("  ")


# ---------------------------------------------------------------- provider-specific request shapes


def test_apify_request_shape() -> None:
    seen: list = []
    with respx.mock() as router:
        _mock_apify(router, _dataset(), seen)
        ApifyReviews("apify-tok").fetch(PLACE, max_reviews=50, since=T0 - timedelta(days=3))
    s = seen[0]
    assert s["headers"]["authorization"] == "Bearer apify-tok" and "token" not in s["params"]
    assert s["body"]["placeIds"] == [PLACE] and s["body"]["personalData"] is False
    assert s["body"]["reviewsSort"] == "newest" and s["body"]["reviewsStartDate"] == "2026-10-29"
    assert s["params"]["maxItems"] == "50" and int(s["params"]["timeout"]) < 300


def test_apify_place_url_uses_start_urls() -> None:
    seen: list = []
    with respx.mock() as router:
        _mock_apify(router, _dataset(), seen)
        ApifyReviews("t").fetch("https://maps.google.com/?cid=1", max_reviews=1)
    assert seen[0]["body"]["startUrls"] == [{"url": "https://maps.google.com/?cid=1"}]


def test_apify_408_sync_timeout_is_retryable() -> None:
    with respx.mock() as router:
        router.post(APIFY_URL).respond(408, json={"error": {"type": "run-timeout-exceeded", "message": "x"}})
        with pytest.raises(Retryable):
            ApifyReviews("t").fetch(PLACE)


def test_outscraper_request_shape() -> None:
    seen: list = []
    with respx.mock() as router:
        _mock_outscraper(router, _dataset(), seen)
        OutscraperReviews("os-key").fetch(PLACE, max_reviews=20, since=T0)
    p = seen[0]["params"]
    assert seen[0]["headers"]["x-api-key"] == "os-key"
    assert p["query"] == PLACE and p["reviewsLimit"] == "20" and p["sort"] == "newest"
    assert p["async"] == "false" and int(p["cutoff"]) == int(T0.timestamp())


def test_outscraper_pending_is_polled() -> None:
    slept: list[float] = []
    review = _outscraper_review(_dataset()[0])
    with respx.mock() as router:
        router.get(f"{OS_BASE}/maps/reviews-v3").respond(200, json={"id": "abc", "status": "Pending"})
        router.get(f"{OS_BASE}/requests/abc").mock(
            side_effect=[
                httpx.Response(200, json={"id": "abc", "status": "Pending"}),
                httpx.Response(
                    200,
                    json={
                        "id": "abc",
                        "status": "Success",
                        "data": [{"place_id": PLACE, "reviews_data": [review]}],
                    },
                ),
            ]
        )
        got = OutscraperReviews("k", sleep=slept.append, poll_every_s=5).fetch(PLACE, max_reviews=600)
    assert [r.review_id for r in got] == ["rv00"] and slept == [5, 5]


def test_outscraper_datetime_string_fallback() -> None:
    r = _outscraper_review(_dataset()[2])
    r.pop("review_timestamp")
    with respx.mock() as router:
        router.get(f"{OS_BASE}/maps/reviews-v3").respond(
            200, json={"status": "Success", "data": [{"place_id": PLACE, "reviews_data": [r]}]}
        )
        got = OutscraperReviews("k").fetch(PLACE)
    assert got[0].published_at == T0 - timedelta(days=2)


@pytest.mark.parametrize("code,exc", [(401, Permanent), (429, Retryable), (503, Retryable), (400, Permanent)])
def test_outscraper_http_errors(code, exc) -> None:
    with respx.mock() as router:
        router.get(f"{OS_BASE}/maps/reviews-v3").respond(code, json={"error": "x"})
        with pytest.raises(exc):
            OutscraperReviews("k").fetch(PLACE)
