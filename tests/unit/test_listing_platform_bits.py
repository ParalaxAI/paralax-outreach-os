"""Small pieces of the listing-platform feature: OSM tags for the new industries, the activity lines for the
``listings`` capability, the owner switch, and the Market Mapper's industry tables."""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.listings import Listing
from paralax.adapters.impl import places_osm as osm
from paralax.adapters.impl.listings_fake import FakeListings


def test_osm_tags_for_hotels_and_interior_designers() -> None:
    hotel = ["tourism=hotel|apartment|motel|guest_house|hostel"]
    assert osm.filters_for("hotel") == hotel
    assert osm.filters_for("hotel apartments") == hotel
    assert osm.filters_for("resort") == hotel
    interior = ["office=interior_design", "craft=interior_decorator", "shop=interior_decoration"]
    assert osm.filters_for("interior design") == interior
    assert osm.filters_for("interior designers") == interior
    assert osm.filters_for("interior fit-out") == interior
    q = osm.overpass_query(interior)
    assert '["craft"="interior_decorator"]' in q and '["shop"="interior_decoration"]' in q


def test_osm_place_types_include_craft() -> None:
    el = {
        "type": "node",
        "id": 7,
        "lat": 25.15,
        "lon": 55.23,
        "tags": {"name": "Nest Interiors", "craft": "interior_decorator", "phone": "+971 4 555 1234"},
    }
    p = osm.to_place(el)
    assert p is not None and "craft=interior_decorator" in p.types


class _Rec:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, str]] = []

    def line(self, action: str, text: str, url: str) -> None:
        self.lines.append((action, text, url))


def test_activity_lines_for_listings() -> None:
    from paralax.services.activity import ActivityAdapters

    url = "https://www.booking.com/hotel/ae/rove.html"
    src = FakeListings([Listing(platform="booking.com", name="Rove", listing_url=url, city="Dubai")])
    rec = _Rec()
    wrapped = ActivityAdapters({"listings": src}, rec)["listings"]  # type: ignore[arg-type]
    wrapped.search("booking.com", "hotels", location="Dubai")
    wrapped.detail(url)
    assert rec.lines[0] == ("search", "Reading booking.com listings for “hotels in Dubai”", "")
    assert rec.lines[1] == ("read", "Reading a booking.com listing", url)


def test_listing_switch_is_off_by_default_and_logged(session, clock) -> None:
    from sqlalchemy import select

    from paralax.db.models import Campaign, Event
    from paralax.services.campaign_options import (
        DEFAULT_OPTIONS,
        listing_scraping,
        option,
        set_listing_scraping,
        set_options,
    )

    camp = Campaign(name="Interior designers", status="active")
    session.add(camp)
    session.flush()
    assert "listing_scraping" not in DEFAULT_OPTIONS  # the pinned owner-switch set is unchanged
    assert listing_scraping(camp) is False and option(camp, "listing_scraping") is False
    set_listing_scraping(session, camp, True, user_id="admin-1", clock=clock)
    assert option(camp, "listing_scraping") is True
    set_options(session, camp, {"review_scraping": False}, user_id="admin-1", clock=clock)
    assert listing_scraping(camp) is True  # saving the other switches keeps it
    ev = session.scalars(select(Event).where(Event.type == "campaign.options_changed")).first()
    assert ev is not None and ev.payload["changes"]["listing_scraping"] == {"from": False, "to": True}


def test_market_mapper_tables_cover_the_new_industries() -> None:
    from paralax.agents.knowledge import KnowledgeBase

    d: dict[str, Any] = KnowledgeBase.load("market_mapper").defaults
    for ind in ("hotels", "interior_designers"):
        assert ind in d["places"]["type_map"] and ind in d["dedupe"]["generic_tokens"]
        assert d["listing_platforms"][ind]
    assert [p["platform"] for p in d["listing_platforms"]["hotels"]] == ["booking.com", "agoda.com"]
    assert d["listing_platforms"]["used_car_dealers"][0]["platform"] == "dubicars.com"
    for p in ("booking.com", "agoda.com", "houzz.com", "yellowpages-uae.com", "dubicars.com"):
        assert p in d["dedupe"]["platform_domains"]  # never a company's own website (MM-029)
    kb = KnowledgeBase.load("market_mapper")
    assert {f"MM-0{n}" for n in range(41, 47)} <= {r.id for r in kb.rules}
