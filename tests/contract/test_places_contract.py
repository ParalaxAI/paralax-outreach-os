"""Places contract: the fake and Google (respx-mocked, documented response shape) behave the same."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from paralax.adapters.capabilities.places import Circle, LatLng, Place, PlacesSearch, Rect
from paralax.adapters.contracts import check_places_page
from paralax.adapters.impl.places_fake import FakePlaces
from paralax.adapters.impl.places_google import FIELDS, URL, GooglePlaces
from paralax.orchestrator.errors import Permanent

DUBAI = Rect(low=LatLng(latitude=25.0, longitude=55.0), high=LatLng(latitude=25.3, longitude=55.4))


def _dataset() -> list[Place]:
    out = []
    for i in range(45):
        out.append(
            Place(
                id=f"ChIJplace{i:03d}",
                name=f"Dealer {i} Motors",
                address=f"{i} Sheikh Zayed Rd, Dubai",
                phone="+971 4 123 4567",
                website=f"https://dealer{i}.ae/",
                types=["car_dealer"],
                rating=4.1,
                user_rating_count=100 + i,
                location=LatLng(latitude=25.0 + 0.006 * i, longitude=55.0 + 0.008 * i),
                google_maps_uri=f"https://maps.google.com/?cid={i}",
                business_status="OPERATIONAL",
            )
        )
    return out


def _google_json(p: Place) -> dict:
    """A Place exactly as the Places API (New) returns it for our field mask."""
    return {
        "id": p.id,
        "displayName": {"text": p.name, "languageCode": "en"},
        "formattedAddress": p.address,
        "internationalPhoneNumber": p.phone,
        "websiteUri": p.website,
        "types": p.types,
        "rating": p.rating,
        "userRatingCount": p.user_rating_count,
        "location": {"latitude": p.location.latitude, "longitude": p.location.longitude},
        "googleMapsUri": p.google_maps_uri,
        "businessStatus": p.business_status,
    }


def _emulate_google(router: respx.MockRouter, data: list[Place]) -> list[dict]:
    """Serve Text Search from the dataset: rectangle restriction / circle bias, 20 per page, 60 cap."""
    seen: list[dict] = []
    oracle = FakePlaces(data)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"headers": dict(request.headers), "body": body})
        where = None
        if "locationRestriction" in body:
            r = body["locationRestriction"]["rectangle"]
            where = Rect(low=LatLng(**r["low"]), high=LatLng(**r["high"]))
        page = oracle.search(body["textQuery"], location_restriction=where, page_token=body.get("pageToken"))
        out: dict = {"places": [_google_json(p) for p in page.places]}
        if page.next_page_token:
            out["nextPageToken"] = page.next_page_token
        return httpx.Response(200, json=out if out["places"] else {})

    router.post(URL).mock(side_effect=handler)
    return seen


@pytest.fixture(params=["fake", "google"])
def places(request) -> PlacesSearch:
    data = _dataset()
    if request.param == "fake":
        yield FakePlaces(data)
        return
    with respx.mock(assert_all_called=False) as router:
        _emulate_google(router, data)
        yield GooglePlaces("test-key")


def test_satisfies_protocol(places) -> None:
    assert isinstance(places, PlacesSearch)


def test_first_page_is_capped_and_has_a_token(places) -> None:
    page = places.search("dealer", location_restriction=DUBAI)
    check_places_page(page)
    assert len(page.places) == 20 and page.next_page_token


def test_pagination_reaches_the_documented_60_cap(places) -> None:
    ids, token, pages = [], None, 0
    while True:
        page = places.search("dealer", location_restriction=DUBAI, page_token=token)
        check_places_page(page)
        ids += [p.id for p in page.places]
        pages += 1
        token = page.next_page_token
        if not token:
            break
    assert pages == 3 and len(ids) == len(set(ids)) == 45


def test_place_fields_are_normalised(places) -> None:
    p = places.search("dealer 1 motors", location_restriction=DUBAI).places[0]
    assert p.phone == "+971 4 123 4567" and p.website and p.types == ["car_dealer"]
    assert p.location is not None and p.business_status == "OPERATIONAL" and p.user_rating_count


def test_circle_results_stay_inside_the_circle(places) -> None:
    c = Circle(center=LatLng(latitude=25.0, longitude=55.0), radius_m=3000)
    page = places.search("dealer", location_restriction=c)
    assert page.places and all(p.id in {"ChIJplace000", "ChIJplace001", "ChIJplace002"} for p in page.places)


def test_tile_search_dedupes_across_cells(places) -> None:
    res = places.tile_search("dealer", bbox=DUBAI, cell_km=10)
    ids = [p.id for p in res.places]
    assert len(ids) == len(set(ids)) == 45
    assert res.cells_searched >= 4 and res.requests >= res.cells_searched


def test_empty_query_is_permanent(places) -> None:
    with pytest.raises(Permanent):
        places.search("  ")


def test_google_request_shape() -> None:
    with respx.mock() as router:
        seen = _emulate_google(router, _dataset())
        GooglePlaces("k-123", region_code="AE").search("dealer", location_restriction=DUBAI, page_token="20")  # noqa: S106 - env var name / test value
    h, body = seen[0]["headers"], seen[0]["body"]
    assert h["x-goog-api-key"] == "k-123"
    assert h["x-goog-fieldmask"] == ",".join(FIELDS) and "nextPageToken" in h["x-goog-fieldmask"]
    assert body["pageSize"] == 20 and body["languageCode"] == "en" and body["regionCode"] == "AE"
    assert body["pageToken"] == "20" and "rectangle" in body["locationRestriction"]


def test_google_circle_is_sent_as_bias_not_restriction() -> None:
    with respx.mock() as router:
        seen = _emulate_google(router, _dataset())
        GooglePlaces("k").search("dealer", location_restriction=Circle(center=DUBAI.low, radius_m=500))
    body = seen[0]["body"]
    assert "locationRestriction" not in body and body["locationBias"]["circle"]["radius"] == 500
