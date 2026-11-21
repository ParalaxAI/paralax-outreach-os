"""Hotel listing platforms (booking.com, Agoda) through Apify actors, run synchronously like reviews_apify.py.

Docs (checked 2026-11-21):
- Endpoint: https://docs.apify.com/api/v2/act-run-sync-get-dataset-items-post
  ``POST https://api.apify.com/v2/acts/<actor>/run-sync-get-dataset-items``; the JSON body is the actor INPUT,
  the response is the dataset items array. Runs are limited to 300 s (408 -> Retryable). ``maxItems`` caps
  the items we pay for. Auth: ``Authorization: Bearer <APIFY_API_TOKEN>`` (same token as the reviews).
- booking.com: ``voyager/booking-scraper`` (Apify's own maintained actor), https://apify.com/voyager/booking-scraper
  input ``search`` (destination) | ``startUrls``, ``maxItems``, ``currency``, ``language``, ``sortBy``,
  ``starsCountFilter``, ``propertyType``; output ``name``, ``url``, ``type``, ``stars``, ``rating`` (0-10),
  ``reviews`` (count), ``price``, ``currency``, ``address`` {``full``, ``street``, ``region``, ``country``},
  ``location`` {``lat``, ``lng``}, ``description``. Pricing: pay per result, "from USD 2.00 / 1,000"
  (pages also show USD 5.00 / 1,000); we meter USD 0.005 per requested result (the higher figure).
- agoda.com: ``memo23/agoda-scraper``, https://apify.com/memo23/agoda-scraper
  input ``location`` | ``startUrls``, ``maxItems``, ``currency``, ``includeDetails``; output ``property-id``,
  ``name``, ``type``, ``star-rating``, ``review-score`` (0-10), ``review-count``, ``price-per-night``,
  ``currency``, ``area``, ``city``, ``country``, ``latitude``, ``longitude``, ``url``. Pricing:
  "from USD 1.00 / 1,000 results"; metered at USD 0.005 per requested result too (conservative).
- Neither platform shows a hotel's phone number or own website (booking.com hides them), so these rows carry
  no contacts: the Market Mapper matches them to map listings (OpenStreetMap / Google) by name and place.

The actors are configurable per binding (``config.actors`` = {platform: "owner~actor"}). One search call
is one actor run; there is no page token (``limit`` results in one go).
"""

from __future__ import annotations

from typing import Any

import httpx

from paralax.adapters.capabilities.listings import (
    Listing,
    ListingsPage,
    clean_phones,
    finalize_page,
    is_http_url,
    normalize_platform,
    on_platform,
    own_website,
    to_float,
    to_int,
)
from paralax.adapters.capabilities.places import LatLng
from paralax.adapters.impl._common import (
    NULL_METER,
    AdapterNotConfigured,
    Meter,
    adapter_settings,
    json_or_empty,
    meter_for,
    read_request,
)
from paralax.orchestrator.errors import Permanent

BASE = "https://api.apify.com/v2/acts"
ACTORS: dict[str, str] = {
    "booking.com": "voyager~booking-scraper",
    "agoda.com": "memo23~agoda-scraper",
}
USD_PER_RESULT = 0.005
RUN_TIMEOUT_S = 290  # below the 300 s sync limit
MAX_ITEMS = 200  # one sync run must finish inside 300 s


def actor_url(actor: str) -> str:
    return f"{BASE}/{actor}/run-sync-get-dataset-items"


def _get(it: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        v = it.get(k)
        if v not in (None, ""):
            return v
    return None


def _latlng(lat: Any, lng: Any) -> LatLng | None:
    a, b = to_float(lat), to_float(lng)
    if a is None or b is None or not (-90 <= a <= 90 and -180 <= b <= 180):
        return None
    return LatLng(latitude=a, longitude=b)


def _price(amount: Any, currency: Any, unit: str = "per night") -> str | None:
    a = to_float(amount)
    if a is None:
        return None
    return f"{currency or ''} {a:,.0f} {unit}".strip()


def parse_booking(it: dict[str, Any]) -> Listing | None:
    name, url = str(it.get("name") or "").strip(), it.get("url")
    if not name or not is_http_url(url) or not on_platform(str(url), "booking.com"):
        return None
    raw_addr = it.get("address")
    addr = raw_addr if isinstance(raw_addr, dict) else {"full": raw_addr if isinstance(raw_addr, str) else ""}
    loc = it.get("location") if isinstance(it.get("location"), dict) else {}
    stars = to_float(it.get("stars"))
    return Listing(
        platform="booking.com",
        name=name[:300],
        listing_url=str(url).split("?", 1)[0],
        listing_id=str(_get(it, "hotelId", "id") or "")[:100],
        website=own_website(_get(it, "website"), "booking.com"),
        phones=clean_phones(_get(it, "phone", "phones")),
        address=str(addr.get("full") or "")[:500],
        city=str(addr.get("region") or "")[:100],
        country=str(addr.get("country") or "")[:100],
        location=_latlng(loc.get("lat"), loc.get("lng")),
        rating=to_float(it.get("rating")),
        rating_scale=10.0,
        review_count=to_int(it.get("reviews")),
        star_class=stars if stars is not None and 0 < stars <= 5 else None,
        price_band=_price(it.get("price"), it.get("currency")),
        category=str(it.get("type") or "")[:100],
    )


def parse_agoda(it: dict[str, Any]) -> Listing | None:
    name, url = str(it.get("name") or "").strip(), it.get("url")
    if not name or not is_http_url(url) or not on_platform(str(url), "agoda.com"):
        return None
    stars = to_float(_get(it, "star-rating", "starRating"))
    area, city = str(_get(it, "area") or ""), str(_get(it, "city") or "")
    country = str(_get(it, "country") or "")
    return Listing(
        platform="agoda.com",
        name=name[:300],
        listing_url=str(url).split("?", 1)[0],
        listing_id=str(_get(it, "property-id", "propertyId", "hotelId") or "")[:100],
        address=", ".join(x for x in (area, city, country) if x)[:500],
        city=city[:100],
        country=country[:100],
        location=_latlng(_get(it, "latitude", "lat"), _get(it, "longitude", "lng")),
        rating=to_float(_get(it, "review-score", "reviewScore")),
        rating_scale=10.0,
        review_count=to_int(_get(it, "review-count", "reviewCount")),
        star_class=stars if stars is not None and 0 < stars <= 5 else None,
        price_band=_price(_get(it, "price-per-night", "pricePerNight"), it.get("currency")),
        category=str(it.get("type") or "")[:100],
    )


PARSERS = {"booking.com": parse_booking, "agoda.com": parse_agoda}


def search_input(platform: str, location: str, limit: int) -> dict[str, Any]:
    place = f"{location}, United Arab Emirates"
    if platform == "booking.com":
        return {"search": place, "maxItems": limit, "currency": "AED", "language": "en-gb"}
    return {"location": place, "maxItems": limit, "currency": "AED"}


def detail_input(platform: str, url: str) -> dict[str, Any]:
    body: dict[str, Any] = {"startUrls": [{"url": url}], "maxItems": 1}
    if platform == "agoda.com":
        body["includeDetails"] = True
    return body


class ApifyListings:
    name = "apify"

    def __init__(
        self,
        token: str,
        *,
        actors: dict[str, str] | None = None,
        timeout: float = 320.0,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not token:
            raise AdapterNotConfigured("APIFY_API_TOKEN is not set")
        self.actors = {**ACTORS, **{normalize_platform(k): v for k, v in (actors or {}).items()}}
        self.meter = meter
        self._client = httpx.Client(
            timeout=timeout, transport=transport, headers={"Authorization": f"Bearer {token}"}
        )

    def _actor(self, platform: str) -> str:
        actor = self.actors.get(platform)
        if not actor or platform not in PARSERS:
            raise Permanent(f"apify listings: no actor for {platform}")
        return actor

    def _run(self, platform: str, body: dict[str, Any], max_items: int) -> list[Listing]:
        actor = self._actor(platform)
        params = {"timeout": RUN_TIMEOUT_S, "maxItems": max_items, "clean": "true", "format": "json"}

        def call() -> list[Listing]:
            r = read_request(self._client, "POST", actor_url(actor), "apify", params=params, json=body)
            items = json_or_empty(r)
            if not isinstance(items, list):
                raise Permanent("apify: unexpected response (not a list of dataset items)")
            parse = PARSERS[platform]
            return [li for it in items if isinstance(it, dict) and (li := parse(it))]

        return self.meter.call(
            "listings", self.name, call, cost_usd=USD_PER_RESULT * max_items, units=max_items
        )

    def search(
        self,
        platform: str,
        query: str,
        *,
        location: str,
        page_token: str | None = None,
        limit: int = 50,
    ) -> ListingsPage:
        p = normalize_platform(platform)
        if not p or not query.strip():
            raise Permanent("listings: platform and query are required")
        if page_token:  # one actor run returns everything asked for: there is no second page
            return ListingsPage()
        n = max(1, min(int(limit), MAX_ITEMS))
        rows = self._run(p, search_input(p, location, n), n)
        return ListingsPage(listings=finalize_page(rows, limit=n), next_page_token=None)

    def detail(self, listing_url: str) -> Listing:
        if not is_http_url(listing_url):
            raise Permanent("listings: detail needs an http(s) listing URL")
        p = next((x for x in PARSERS if on_platform(listing_url, x)), normalize_platform(listing_url))
        rows = self._run(p, detail_input(p, listing_url), 1)
        if not rows:
            raise Permanent(f"apify: nothing readable at {listing_url[:200]}")
        return rows[0]

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> ApifyListings:
    tok = adapter_settings().apify_api_token.get_secret_value()
    return ApifyListings(tok, actors=dict((ctx.config or {}).get("actors") or {}), meter=meter_for(ctx))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("listings", "apify", _factory)
