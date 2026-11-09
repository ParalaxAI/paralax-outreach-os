"""Google Places API (New): Text Search.

Docs: https://developers.google.com/maps/documentation/places/web-service/text-search (checked 2026-11-08)
- ``POST https://places.googleapis.com/v1/places:searchText``; headers ``X-Goog-Api-Key`` and
  ``X-Goog-FieldMask`` (required: there is no default field list; a missing mask is an error).
- ``pageSize`` 1..20 (default 20, larger values are capped at 20; replaces the deprecated ``maxResultCount``).
- At most **60 results per query across all pages** (3 pages of 20). ``nextPageToken`` is returned when more
  results exist; send it as ``pageToken`` with every other parameter unchanged, or the API returns
  INVALID_ARGUMENT. We include ``nextPageToken`` in the field mask, as every official pagination example does.
- ``locationRestriction`` accepts a **rectangle only**. A circle is allowed only as ``locationBias``
  (radius 0..50,000 m). So a ``Circle`` is sent as ``locationBias`` and results outside the circle are dropped
  here, which makes it behave as a restriction.
- ``languageCode`` defaults to ``en``; ``regionCode`` (CLDR, 2 letters) is optional.

Pricing: https://developers.google.com/maps/billing-and-pricing/pricing (checked 2026-11-08).
The SKU is set by the most expensive field in the mask. ``internationalPhoneNumber``, ``websiteUri``,
``rating`` and ``userRatingCount`` are Enterprise fields, so the default mask bills
**"Places API Text Search Enterprise":
USD 35.00 per 1,000 requests (0-100k tier), 1,000 free requests per month**.
Pro is USD 32.00/1,000 (5,000 free); IDs Only is free. We meter list price per request (the free
monthly cap is not subtracted).
"""

from __future__ import annotations

from typing import Any

import httpx

from paralax.adapters.capabilities.places import (
    PAGE_SIZE_MAX,
    Circle,
    LatLng,
    Place,
    PlacesPage,
    Rect,
    TileSearchResult,
    haversine_m,
    tile_search,
)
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

URL = "https://places.googleapis.com/v1/places:searchText"
DETAILS_URL = "https://places.googleapis.com/v1/places/{place_id}"
# Place Details (New): GET with a field mask WITHOUT the "places." prefix. `reviews` returns at most 5
# (Google's cap) and has no owner-reply field, so owner-response metrics still need the reviews scraper.
# Requesting `reviews` bills a higher Place Details tier: the per-request cost below is an ESTIMATE to
# confirm on https://developers.google.com/maps/billing-and-pricing/pricing before relying on it.
DETAILS_FIELDS = ("id", "displayName", "rating", "userRatingCount", "googleMapsUri", "reviews")
DETAILS_USD_PER_REQUEST_ESTIMATE = 25.00 / 1000
# Cheapest discovery: IDs only (free) when the caller only needs place ids for later details calls.
IDS_ONLY_FIELDS = ("places.id", "nextPageToken")

FIELDS = (
    "places.id",
    "places.displayName",
    "places.formattedAddress",
    "places.internationalPhoneNumber",
    "places.websiteUri",
    "places.types",
    "places.rating",
    "places.userRatingCount",
    "places.location",
    "places.googleMapsUri",
    "places.businessStatus",
    "nextPageToken",
)
ENTERPRISE_FIELDS = {
    "places.internationalPhoneNumber",
    "places.websiteUri",
    "places.rating",
    "places.userRatingCount",
}
PRO_FIELDS = {
    "places.displayName",
    "places.formattedAddress",
    "places.types",
    "places.location",
    "places.googleMapsUri",
    "places.businessStatus",
}
USD_PER_REQUEST = {"enterprise": 35.00 / 1000, "pro": 32.00 / 1000, "ids_only": 0.0}


def sku_for(fields: tuple[str, ...]) -> str:
    fs = set(fields)
    if fs & ENTERPRISE_FIELDS:
        return "enterprise"
    if fs & PRO_FIELDS:
        return "pro"
    return "ids_only"


def _rect_json(r: Rect) -> dict[str, Any]:
    return {
        "rectangle": {
            "low": {"latitude": r.low.latitude, "longitude": r.low.longitude},
            "high": {"latitude": r.high.latitude, "longitude": r.high.longitude},
        }
    }


def parse_place(p: dict[str, Any]) -> Place:
    loc = p.get("location") or None
    return Place(
        id=p["id"],
        name=((p.get("displayName") or {}).get("text") or "").strip(),
        address=p.get("formattedAddress") or "",
        phone=p.get("internationalPhoneNumber") or None,
        website=p.get("websiteUri") or None,
        types=list(p.get("types") or []),
        rating=p.get("rating"),
        user_rating_count=p.get("userRatingCount"),
        location=LatLng(latitude=loc["latitude"], longitude=loc["longitude"]) if loc else None,
        google_maps_uri=p.get("googleMapsUri") or None,
        business_status=p.get("businessStatus") or None,
    )


class GooglePlaces:
    name = "google"

    def __init__(
        self,
        api_key: str,
        *,
        region_code: str | None = None,
        fields: tuple[str, ...] = FIELDS,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("GOOGLE_PLACES_API_KEY is not set")
        if "nextPageToken" not in fields:
            fields = (*fields, "nextPageToken")
        self.fields, self.region_code, self.meter = fields, region_code, meter
        self.sku = sku_for(fields)
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": ",".join(fields)},
        )

    @property
    def cost_per_request_usd(self) -> float:
        return USD_PER_REQUEST[self.sku]

    def search(
        self,
        query: str,
        *,
        location_restriction: Circle | Rect | None = None,
        language: str = "en",
        page_token: str | None = None,
        fields: tuple[str, ...] | None = None,
        included_type: str | None = None,
    ) -> PlacesPage:
        """``fields`` overrides the field mask for this call (and so the billed SKU); ``included_type`` is a
        Places type (e.g. "car_dealer") that narrows a category search."""
        if not query.strip():
            raise Permanent("places: empty query")
        mask = tuple(fields) if fields else self.fields
        if "nextPageToken" not in mask:
            mask = (*mask, "nextPageToken")
        body: dict[str, Any] = {"textQuery": query, "pageSize": PAGE_SIZE_MAX, "languageCode": language}
        if included_type:
            body["includedType"] = included_type
        if self.region_code:
            body["regionCode"] = self.region_code
        if isinstance(location_restriction, Rect):
            body["locationRestriction"] = _rect_json(location_restriction)
        elif isinstance(location_restriction, Circle):
            c = location_restriction
            body["locationBias"] = {
                "circle": {
                    "center": {"latitude": c.center.latitude, "longitude": c.center.longitude},
                    "radius": c.radius_m,
                }
            }
        if page_token:
            body["pageToken"] = page_token

        def call() -> PlacesPage:
            r = read_request(
                self._client,
                "POST",
                URL,
                "google_places",
                json=body,
                headers={"X-Goog-FieldMask": ",".join(mask)},
            )
            data = json_or_empty(r)
            places = [parse_place(p) for p in data.get("places") or [] if p.get("id")]
            if isinstance(location_restriction, Circle):
                c = location_restriction
                places = [
                    p for p in places if p.location is None or haversine_m(c.center, p.location) <= c.radius_m
                ]
            return PlacesPage(places=places, next_page_token=data.get("nextPageToken") or None)

        return self.meter.call("places", self.name, call, cost_usd=USD_PER_REQUEST[sku_for(mask)], units=1)

    def details(self, place_id: str) -> Place:
        if not place_id.strip():
            raise Permanent("places: empty place id")
        from paralax.adapters.capabilities.reviews import Review

        def call() -> Place:
            r = read_request(
                self._client,
                "GET",
                DETAILS_URL.format(place_id=place_id),
                "google_places",
                headers={"X-Goog-FieldMask": ",".join(DETAILS_FIELDS)},
            )
            data = json_or_empty(r)
            place = parse_place({**data, "id": data.get("id") or place_id})
            reviews = []
            for i, rv in enumerate((data.get("reviews") or [])[:5]):
                rating, published = rv.get("rating"), rv.get("publishTime")
                if not rating or not published:
                    continue
                text = rv.get("originalText") or rv.get("text") or {}
                reviews.append(
                    Review(
                        review_id=rv.get("name") or f"{place_id}:{i}",
                        place_id=place_id,
                        author_name=None,
                        rating=int(rating),
                        text=text.get("text", ""),
                        language=text.get("languageCode"),
                        published_at=published,
                        source_url=place.google_maps_uri or "",
                    )
                )
            return place.model_copy(update={"reviews": reviews})

        return self.meter.call("places", self.name, call, cost_usd=DETAILS_USD_PER_REQUEST_ESTIMATE, units=1)

    def tile_search(self, query: str, *, bbox: Rect, cell_km: float = 5.0) -> TileSearchResult:
        return tile_search(self, query, bbox=bbox, cell_km=cell_km)

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> GooglePlaces:
    key = adapter_settings().google_places_api_key.get_secret_value()
    return GooglePlaces(key, region_code=ctx.config.get("region_code"), meter=meter_for(ctx))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("places", "google", _factory)
