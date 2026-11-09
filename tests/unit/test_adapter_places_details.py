"""Places: official details with up to 5 reviews (no author names), per-call field masks and includedType."""

from __future__ import annotations

import json

import httpx
import respx

from paralax.adapters.impl.places_google import DETAILS_FIELDS, IDS_ONLY_FIELDS, GooglePlaces

DETAILS = {
    "id": "pl1",
    "displayName": {"text": "Acme Motors"},
    "rating": 3.9,
    "userRatingCount": 412,
    "googleMapsUri": "https://maps.google.com/?cid=1",
    "reviews": [
        {
            "name": f"places/pl1/reviews/r{i}",
            "rating": 2 + (i % 3),
            "publishTime": "2026-10-0%dT10:00:00Z" % (i + 1),
            "originalText": {"text": f"review {i}", "languageCode": "en"},
            "authorAttribution": {"displayName": "Someone Real"},
        }
        for i in range(6)
    ],
}


@respx.mock
def test_details_returns_rating_count_and_at_most_five_reviews_without_authors() -> None:
    route = respx.get("https://places.googleapis.com/v1/places/pl1").mock(
        return_value=httpx.Response(200, json=DETAILS)
    )
    p = GooglePlaces("k").details("pl1")
    assert route.called
    assert route.calls.last.request.headers["X-Goog-FieldMask"] == ",".join(DETAILS_FIELDS)
    assert p.rating == 3.9 and p.user_rating_count == 412
    assert len(p.reviews) == 5
    assert all(r.author_name is None for r in p.reviews)
    assert p.reviews[0].published_at.tzinfo is not None


@respx.mock
def test_search_per_call_mask_and_included_type() -> None:
    route = respx.post("https://places.googleapis.com/v1/places:searchText").mock(
        return_value=httpx.Response(200, json={"places": [{"id": "a"}, {"id": "b"}]})
    )
    page = GooglePlaces("k").search("car dealers dubai", fields=IDS_ONLY_FIELDS, included_type="car_dealer")
    req = route.calls.last.request
    assert req.headers["X-Goog-FieldMask"] == "places.id,nextPageToken"
    assert json.loads(req.content)["includedType"] == "car_dealer"
    assert [p.id for p in page.places] == ["a", "b"]
