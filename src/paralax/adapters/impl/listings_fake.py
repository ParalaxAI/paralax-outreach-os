"""In-memory listing platforms for tests and the demo.

``listings`` are the rows a search can return (filtered by platform and by location against the row's city or
address); ``details`` maps a listing URL to its fuller detail row (a search row is returned when there is
none). Pages hold ``page_size`` rows; the page token is the offset.
"""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.listings import (
    Listing,
    ListingsPage,
    finalize_page,
    normalize_platform,
)
from paralax.orchestrator.errors import Permanent


class FakeListings:
    name = "fake"

    def __init__(
        self,
        listings: list[Listing] | None = None,
        *,
        details: dict[str, Listing] | None = None,
        page_size: int = 20,
        failing_platforms: set[str] | None = None,
    ) -> None:
        self.listings = list(listings or [])
        self.details = dict(details or {})
        self.page_size = page_size
        self.failing = {normalize_platform(p) for p in failing_platforms or set()}
        self.requests: list[dict[str, Any]] = []
        self.detail_requests: list[str] = []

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
        self.requests.append({"platform": p, "query": query, "location": location, "page_token": page_token})
        if p in self.failing:
            raise Permanent(f"listings: {p} refused the request (fake)")
        where = (location or "").casefold()
        hits = [
            li
            for li in self.listings
            if li.platform == p and (not where or where in f"{li.city} {li.address}".casefold())
        ]
        start = int(page_token or 0)
        size = max(1, min(self.page_size, int(limit)))
        chunk = finalize_page(hits[start : start + size], limit=size)
        nxt = start + size
        return ListingsPage(listings=chunk, next_page_token=str(nxt) if nxt < len(hits) else None)

    def detail(self, listing_url: str) -> Listing:
        self.detail_requests.append(listing_url)
        if listing_url in self.details:
            return self.details[listing_url]
        hit = next((li for li in self.listings if li.listing_url == listing_url), None)
        if hit is None:
            raise Permanent(f"listings: no listing at {listing_url[:200]}")
        return hit


def _factory(ctx: Any) -> FakeListings:
    rows = [Listing.model_validate(x) for x in ctx.config.get("listings") or []]
    return FakeListings(rows)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("listings", "fake", _factory)
