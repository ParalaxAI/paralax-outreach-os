"""In-memory news search for tests and the demo.

``results`` maps a query (exact, case-insensitive) to a list of result dicts in the ``NewsResult`` shape;
the key ``"*"`` answers any query that has no entry of its own. Every query is recorded in ``queries``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from paralax.adapters.capabilities.web_search import NewsResult, parse_published


class FakeWebSearch:
    name = "fake"

    def __init__(self, results: dict[str, list[dict[str, Any]]] | None = None, *, now: Any = None) -> None:
        self.results = {k.lower(): v for k, v in (results or {}).items()}
        self.queries: list[str] = []
        self._now = now

    def search_news(
        self,
        query: str,
        *,
        country: str = "",
        language: str = "",
        count: int = 10,
        max_age_days: int | None = None,
    ) -> list[NewsResult]:
        self.queries.append(query)
        rows = self.results.get(query.lower(), self.results.get("*", []))
        now = self._now or datetime.now(UTC)
        out = []
        for r in rows[:count]:
            r = dict(r)
            r["published_at"] = parse_published(r.get("published_at"), now=now)
            out.append(NewsResult(**r))
        return out


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl(
    "web_search",
    "fake",
    lambda ctx: FakeWebSearch(ctx.config.get("results"), now=ctx.clock.now() if ctx.clock else None),
)
