"""Places capability: find companies (name, address, phone, website) in an area.

Supplies the company LIST only.

Reviews come from the ``reviews`` capability (Places returns at most 5 reviews per place).

``tile_search`` is shared by every implementation: it splits a bounding box into cells (about ``cell_km``
wide), searches each cell (following page tokens), splits a cell into four when it hits the per-query
result cap, and dedupes by place id.
"""

from __future__ import annotations

import math
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

# Per-query caps of Google Places Text Search (New); see impl/places_google.py for the source.
PAGE_SIZE_MAX = 20
RESULTS_PER_QUERY_MAX = 60


class LatLng(BaseModel):
    latitude: float
    longitude: float


class Circle(BaseModel):
    center: LatLng
    radius_m: float = Field(gt=0, le=50_000)


class Rect(BaseModel):
    """low = south-west corner, high = north-east corner."""

    low: LatLng
    high: LatLng

    def contains(self, p: LatLng) -> bool:
        return (
            self.low.latitude <= p.latitude <= self.high.latitude
            and self.low.longitude <= p.longitude <= self.high.longitude
        )


class Place(BaseModel):
    id: str
    name: str
    address: str = ""
    phone: str | None = None  # international format as the provider gives it, e.g. "+971 4 123 4567"
    website: str | None = None
    types: list[str] = Field(default_factory=list)
    rating: float | None = None
    user_rating_count: int | None = None
    location: LatLng | None = None
    google_maps_uri: str | None = None
    business_status: str | None = None  # OPERATIONAL | CLOSED_TEMPORARILY | CLOSED_PERMANENTLY
    # Filled by details(): up to 5 reviews from the official API (reviews.Review objects; no author names).
    reviews: list[Any] = Field(default_factory=list)


class PlacesPage(BaseModel):
    places: list[Place] = Field(default_factory=list)
    next_page_token: str | None = None


class TileSearchResult(BaseModel):
    places: list[Place] = Field(default_factory=list)
    cells_searched: int = 0
    requests: int = 0
    saturated_cells: int = 0  # cells still at the result cap at the smallest allowed size (coverage gap)


@runtime_checkable
class PlacesSearch(Protocol):
    def search(
        self,
        query: str,
        *,
        location_restriction: Circle | Rect | None = None,
        language: str = "en",
        page_token: str | None = None,
    ) -> PlacesPage: ...

    def tile_search(self, query: str, *, bbox: Rect, cell_km: float = 5.0) -> TileSearchResult: ...

    def details(self, place_id: str) -> Place:
        """One place with rating, rating count and up to 5 official reviews (Place Details)."""
        ...


def haversine_m(a: LatLng, b: LatLng) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(a.latitude), math.radians(b.latitude)
    dp, dl = p2 - p1, math.radians(b.longitude - a.longitude)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def split_bbox(bbox: Rect, cell_km: float) -> list[Rect]:
    """Cells of roughly ``cell_km`` x ``cell_km`` covering ``bbox`` (edges shared; dedupe handles overlap)."""
    if cell_km <= 0:
        raise ValueError("cell_km must be positive")
    lat0, lat1 = bbox.low.latitude, bbox.high.latitude
    lng0, lng1 = bbox.low.longitude, bbox.high.longitude
    if lat1 <= lat0 or lng1 <= lng0:
        raise ValueError("bbox: low must be south-west of high")
    mid_lat = math.radians((lat0 + lat1) / 2)
    dlat = cell_km / 110.574
    dlng = cell_km / (111.320 * max(math.cos(mid_lat), 1e-6))
    rows = max(1, math.ceil((lat1 - lat0) / dlat))
    cols = max(1, math.ceil((lng1 - lng0) / dlng))
    step_lat, step_lng = (lat1 - lat0) / rows, (lng1 - lng0) / cols
    cells = []
    for i in range(rows):
        for j in range(cols):
            cells.append(
                Rect(
                    low=LatLng(latitude=lat0 + i * step_lat, longitude=lng0 + j * step_lng),
                    high=LatLng(latitude=lat0 + (i + 1) * step_lat, longitude=lng0 + (j + 1) * step_lng),
                )
            )
    return cells


def quarter(cell: Rect) -> list[Rect]:
    mlat = (cell.low.latitude + cell.high.latitude) / 2
    mlng = (cell.low.longitude + cell.high.longitude) / 2
    lo, hi = cell.low, cell.high
    return [
        Rect(low=lo, high=LatLng(latitude=mlat, longitude=mlng)),
        Rect(
            low=LatLng(latitude=lo.latitude, longitude=mlng),
            high=LatLng(latitude=mlat, longitude=hi.longitude),
        ),
        Rect(
            low=LatLng(latitude=mlat, longitude=lo.longitude),
            high=LatLng(latitude=hi.latitude, longitude=mlng),
        ),
        Rect(low=LatLng(latitude=mlat, longitude=mlng), high=hi),
    ]


def tile_search(
    searcher: PlacesSearch,
    query: str,
    *,
    bbox: Rect,
    cell_km: float = 5.0,
    language: str = "en",
    max_depth: int = 2,
    max_requests: int = 500,
) -> TileSearchResult:
    """Search every cell; a cell that returns the full per-query cap is split into 4 (up to ``max_depth``)."""
    seen: dict[str, Place] = {}
    out = TileSearchResult()
    stack: list[tuple[Rect, int]] = [(c, 0) for c in reversed(split_bbox(bbox, cell_km))]
    while stack and out.requests < max_requests:
        cell, depth = stack.pop()
        out.cells_searched += 1
        got, token = 0, None
        while out.requests < max_requests:
            page = searcher.search(query, location_restriction=cell, language=language, page_token=token)
            out.requests += 1
            got += len(page.places)
            for p in page.places:
                seen.setdefault(p.id, p)
            token = page.next_page_token
            if not token:
                break
        if got >= RESULTS_PER_QUERY_MAX:
            if depth < max_depth:
                stack.extend((c, depth + 1) for c in reversed(quarter(cell)))
            else:
                out.saturated_cells += 1
    out.places = list(seen.values())
    return out
