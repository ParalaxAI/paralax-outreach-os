"""Free company discovery from OpenStreetMap (owner, 10 Nov 2026): query -> tags, only contactable businesses,
emirate in the address, one request per tag group, disk cache, the Market Mapper's contract."""

from __future__ import annotations

import json

import httpx
import pytest

from paralax.adapters import registry
from paralax.adapters.capabilities.places import Circle, LatLng, PlacesSearch, Rect
from paralax.adapters.impl import places_osm as osm
from paralax.orchestrator.errors import Retryable

ELEMENTS = {
    "elements": [
        {
            "type": "node",
            "id": 1,
            "lat": 25.2,
            "lon": 55.27,
            "tags": {
                "name": "Al Khoory Motors",
                "shop": "car",
                "phone": "+971 4 123 4567;+971 4 999 0000",
                "website": "alkhoory.example",
                "addr:street": "Sheikh Zayed Rd",
                "addr:housenumber": "12",
            },
        },
        {
            "type": "way",
            "id": 2,
            "center": {"lat": 25.34, "lon": 55.40},
            "tags": {"name": "Sharjah Auto Hub", "shop": "car", "contact:website": "https://hub.example"},
        },
        {
            "type": "node",
            "id": 3,
            "lat": 25.2,
            "lon": 55.3,
            "tags": {"name": "No Contact Cars", "shop": "car"},
        },
        {"type": "node", "id": 4, "lat": 25.2, "lon": 55.3, "tags": {"shop": "car", "phone": "+971 4 1"}},
    ]
}


def _client(calls: list) -> osm.OsmPlaces:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=ELEMENTS)

    return osm.OsmPlaces(transport=httpx.MockTransport(handler), cache_dir=None)


def test_industry_words_map_to_osm_tags() -> None:
    assert osm.filters_for("Used car dealers") == ["shop=car", "amenity=car_dealer"]
    assert osm.filters_for("dental clinics")[0].startswith("amenity=clinic")
    assert osm.filters_for("real estate brokers") == ["office=estate_agent"]
    assert osm.filters_for("yoga studios") == ["~name=studios|yoga"]  # unmapped: name match on the words
    assert osm.filters_for("") == []


def test_only_named_and_contactable_businesses_come_back_with_an_emirate() -> None:
    calls: list = []
    o = _client(calls)
    page = o.search("used car dealers")
    assert [p.name for p in page.places] == ["Al Khoory Motors", "Sharjah Auto Hub"]
    a, b = page.places
    assert a.phone == "+971 4 123 4567" and a.website == "https://alkhoory.example"
    assert a.address == "12 Sheikh Zayed Rd, Dubai, United Arab Emirates"
    assert b.website == "https://hub.example" and "Sharjah" in b.address and b.phone is None
    assert a.id == "osm:node/1" and b.id == "osm:way/2" and a.business_status == "OPERATIONAL"
    assert len(calls) == 1 and b"shop" in calls[0].content
    assert "ParalaxResearchBot" in calls[0].headers["user-agent"]


def test_one_request_per_tag_group_then_cells_come_from_the_cache() -> None:
    calls: list = []
    o = _client(calls)
    dubai = Rect(low=LatLng(latitude=25.0, longitude=55.0), high=LatLng(latitude=25.3, longitude=55.35))
    assert len(o.search("used car dealers", location_restriction=dubai).places) == 1
    sharjah = Rect(low=LatLng(latitude=25.3, longitude=55.35), high=LatLng(latitude=25.5, longitude=55.5))
    assert [p.name for p in o.search("used car dealers", location_restriction=sharjah).places] == [
        "Sharjah Auto Hub"
    ]
    circle = Circle(center=LatLng(latitude=25.2, longitude=55.27), radius_m=2000)
    assert len(o.search("used car dealers", location_restriction=circle).places) == 1
    assert o.search("used car dealers", page_token="more").places == []  # noqa: S106
    assert len(calls) == 1
    t = o.tile_search("used car dealers", bbox=dubai)
    assert len(t.places) == 1 and t.requests == 0


def test_disk_cache_survives_a_new_adapter(tmp_path) -> None:
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json=ELEMENTS)

    first = osm.OsmPlaces(transport=httpx.MockTransport(handler), cache_dir=tmp_path)
    assert len(first.search("used car dealers").places) == 2
    second = osm.OsmPlaces(transport=httpx.MockTransport(handler), cache_dir=tmp_path)
    assert len(second.search("used car dealers").places) == 2
    assert len(calls) == 1
    (tmp_path / next(iter(p.name for p in tmp_path.iterdir()))).write_text(
        json.dumps({"at": 0, "places": []}), encoding="utf-8"
    )  # an old cache is refetched
    third = osm.OsmPlaces(transport=httpx.MockTransport(handler), cache_dir=tmp_path)
    assert len(third.search("used car dealers").places) == 2 and len(calls) == 2


def test_busy_servers_are_retried_then_reported_as_retryable() -> None:
    o = osm.OsmPlaces(
        transport=httpx.MockTransport(lambda r: httpx.Response(429, text="busy")),
        cache_dir=None,
        retry_pause_s=0,
    )
    with pytest.raises(Retryable):
        o.search("used car dealers")


def test_a_busy_server_answering_200_without_json_falls_over_to_the_next() -> None:
    """Live campaign 7 Dec 2026: Overpass answered 200 with an empty body and the mapping job crashed with
    JSONDecodeError on every try instead of asking the second server."""
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(200, text="")
        return httpx.Response(200, json=ELEMENTS)

    o = osm.OsmPlaces(transport=httpx.MockTransport(handler), cache_dir=None, retry_pause_s=0)
    assert len(o.search("used car dealers").places) == 2
    assert calls[0] != calls[1]

    for body in ("", "<html>rate limited</html>"):
        o = osm.OsmPlaces(
            transport=httpx.MockTransport(lambda r, b=body: httpx.Response(200, text=b)),
            cache_dir=None,
            retry_pause_s=0,
        )
        with pytest.raises(Retryable):
            o.search("used car dealers")


def test_is_a_places_search_unbilled_and_the_default_binding() -> None:
    o = _client([])
    assert isinstance(o, PlacesSearch) and getattr(o, "sku", None) is None
    assert o.details("osm:node/1") if o.search("used car dealers") else False
    assert registry.DEFAULTS["places"] == "osm"
    assert "osm" in registry.implementations("places")


def test_car_dealer_searches_drop_rental_parts_and_repair_businesses() -> None:
    els = {
        "elements": [
            {
                "type": "node",
                "id": 10,
                "lat": 25.2,
                "lon": 55.27,
                "tags": {"name": "Europcar Rent a Car", "shop": "car", "phone": "+971 4 1"},
            },
            {
                "type": "node",
                "id": 11,
                "lat": 25.2,
                "lon": 55.27,
                "tags": {"name": "Homsi Used Auto Spare Parts", "shop": "car", "phone": "+971 4 2"},
            },
            {
                "type": "node",
                "id": 12,
                "lat": 25.2,
                "lon": 55.27,
                "tags": {"name": "Prime Motors", "shop": "car", "phone": "+971 4 3"},
            },
        ]
    }
    o = osm.OsmPlaces(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=els)), cache_dir=None)
    assert [p.name for p in o.search("used car dealers").places] == ["Prime Motors"]


@pytest.mark.parametrize(
    "name,dealer",
    [
        ("Europcar", False),
        ("Hertz Dubai Mall", False),
        ("Sixt", False),
        ("Al Saqer Used Cars", True),
        ("ARMotors", True),
        ("Exotic Cars", True),
    ],
)
def test_rental_brands_are_not_dealers(name: str, dealer: bool) -> None:
    from paralax.adapters.impl.places_osm import NOT_DEALERS

    assert (NOT_DEALERS.search(name) is None) is dealer
