"""The default ``listings`` implementation: sends each platform to the reader that suits it.

Routes (platform -> readers tried in order; the first one that can be built is used):
- dubicars.com: ``httpx`` (plain HTML directory, robots.txt allows it; free), then ``tinyfish``;
- booking.com, agoda.com: ``apify`` (maintained actors, cheapest per hotel), then ``tinyfish``;
- anything else (dubizzle, Houzz, Yellow Pages UAE, ...): ``tinyfish`` (a hosted browser that follows a goal).

A binding's ``config.routes`` ({platform: [impl, ...]}) overrides these. Every reader is built through the
registry, so the owner's ``listing_scraping`` switch is checked for each one, and a missing key
(``AdapterNotConfigured``) moves on to the next reader. ``used`` records which reader served each platform.
"""

from __future__ import annotations

from typing import Any

from paralax.adapters.capabilities.listings import Listing, ListingsPage, normalize_platform, on_platform
from paralax.adapters.impl._common import AdapterNotConfigured

ROUTES: dict[str, list[str]] = {
    "dubicars.com": ["httpx", "tinyfish"],
    "booking.com": ["apify", "tinyfish"],
    "agoda.com": ["apify", "tinyfish"],
    "*": ["tinyfish"],
}


class RouterListings:
    name = "router"

    def __init__(self, ctx: Any, routes: dict[str, list[str]] | None = None) -> None:
        self.ctx = ctx
        self.routes = {
            **ROUTES,
            **{(k if k == "*" else normalize_platform(k)): list(v) for k, v in (routes or {}).items()},
        }
        self._built: dict[str, Any] = {}
        self.used: dict[str, str] = {}

    def _readers(self, platform: str) -> list[str]:
        for p, names in self.routes.items():
            if p != "*" and on_platform(f"https://{platform}/", p):
                return names
        return self.routes.get("*", [])

    def _reader(self, platform: str) -> Any:
        from paralax.adapters.registry import get_adapter

        problems: list[str] = []
        for name in self._readers(platform):
            if name in ("router", "fake"):
                continue
            if name not in self._built:
                try:
                    self._built[name] = get_adapter(
                        "listings",
                        name,
                        campaign_id=self.ctx.campaign_id,
                        session=self.ctx.session,
                        job_id=self.ctx.job_id,
                        clock=self.ctx.clock,
                    )
                except AdapterNotConfigured as exc:
                    problems.append(str(exc))
                    continue
            self.used[platform] = name
            return self._built[name]
        raise AdapterNotConfigured(f"no listings reader for {platform} ({'; '.join(problems) or 'no route'})")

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
        return self._reader(p).search(p, query, location=location, page_token=page_token, limit=limit)

    def detail(self, listing_url: str) -> Listing:
        return self._reader(normalize_platform(listing_url)).detail(listing_url)


def _factory(ctx: Any) -> RouterListings:
    return RouterListings(ctx, dict((ctx.config or {}).get("routes") or {}))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("listings", "router", _factory)
