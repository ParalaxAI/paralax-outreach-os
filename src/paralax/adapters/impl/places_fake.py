"""In-memory places source for tests and the demo. Mimics Google's caps: 20 per page, 60 per query."""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.places import (
    PAGE_SIZE_MAX,
    RESULTS_PER_QUERY_MAX,
    Circle,
    Place,
    PlacesPage,
    Rect,
    TileSearchResult,
    haversine_m,
    tile_search,
)
from paralax.orchestrator.errors import Permanent


class FakePlaces:
    name = "fake"

    def __init__(self, places: list[Place] | None = None) -> None:
        self.places = list(places or [])
        self.requests: list[dict[str, Any]] = []

    def _matches(self, p: Place, query: str, where: Circle | Rect | None) -> bool:
        words = [w for w in query.lower().split() if w not in {"in", "near", "the"}]
        hay = " ".join([p.name, p.address, *p.types]).lower()
        if words and not any(w in hay for w in words):
            return False
        if where is None:
            return True
        if p.location is None:
            return False
        if isinstance(where, Rect):
            return where.contains(p.location)
        return haversine_m(where.center, p.location) <= where.radius_m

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
        if not query.strip():
            raise Permanent("places: empty query")
        self.requests.append({"query": query, "where": location_restriction, "page_token": page_token})
        hits = [p for p in self.places if self._matches(p, query, location_restriction)]
        hits = hits[:RESULTS_PER_QUERY_MAX]
        start = int(page_token or 0)
        chunk = hits[start : start + PAGE_SIZE_MAX]
        nxt = start + PAGE_SIZE_MAX
        return PlacesPage(places=chunk, next_page_token=str(nxt) if nxt < len(hits) else None)

    def tile_search(self, query: str, *, bbox: Rect, cell_km: float = 5.0) -> TileSearchResult:
        return tile_search(self, query, bbox=bbox, cell_km=cell_km)

    def details(self, place_id: str) -> Place:
        for p in self.places:
            if p.id == place_id:
                return p
        raise Permanent(f"places: unknown place id {place_id!r}")


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("places", "fake", lambda ctx: FakePlaces(ctx.config.get("places")))
