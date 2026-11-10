"""Brave Search News API as the ``web_search`` capability (implementation ``brave``).

Key: ``BRAVE_SEARCH_API_KEY`` (.env only). Missing key -> ``AdapterNotConfigured`` (the registry tries the
next binding; the talking-points collector records "web_search not configured" and carries on).

API (checked 2026-11-10, https://api-dashboard.search.brave.com/app/documentation/news-search/get-started):
- VERIFIED: ``GET https://api.search.brave.com/res/v1/news/search``; header ``X-Subscription-Token: <key>``;
  query params ``q``, ``count`` (max 50, default 20), ``offset`` (0-based page, max 9), ``freshness``
  (``pd`` | ``pw`` | ``pm`` | ``py`` | ``YYYY-MM-DDtoYYYY-MM-DD``), ``country`` (2-letter), ``search_lang``,
  ``safesearch`` (off | moderate | strict, default strict), ``extra_snippets``.
- VERIFIED (python client reference): the response has ``type`` = "news", ``query`` and ``results``
  (a list of news results).
- UNVERIFIED (doc examples / mirrors; the response-object page did not load for us): each result's
  ``url``, ``title``, ``description``, ``age`` (relative text such as "2 days ago") and ``page_age``
  (ISO timestamp), ``meta_url.hostname``. Parsed defensively: a result without a URL is skipped, a result
  without a readable date keeps ``published_at=None`` (and is never used as a talking point).
- UNVERIFIED: whether every ISO country (e.g. ``AE``) is accepted for ``country``; it is only sent when the
  binding config sets ``send_country: true``.

Cost and pace: ``cost_per_call_usd`` (binding config, default 0.005 = a paid plan's per-request price, a
Paralax starting value to recheck against the account's plan) is metered into ``adapter_calls`` for every
call; ``max_calls_per_second`` (default 1, the free plan's rate) paces calls in-process.
"""

from __future__ import annotations

import html
import re
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

from paralax.adapters.capabilities.web_search import NewsResult, parse_published
from paralax.adapters.impl._common import (
    NULL_METER,
    AdapterNotConfigured,
    Meter,
    RateLimiter,
    adapter_settings,
    json_or_empty,
    meter_for,
    read_request,
)
from paralax.core.clock import Clock, SystemClock

ENDPOINT = "https://api.search.brave.com/res/v1/news/search"
MAX_COUNT = 50
DEFAULT_COST_USD = 0.005
_TAG = re.compile(r"<[^>]+>")


def freshness_for(max_age_days: int | None, today: Any) -> str | None:
    if not max_age_days or max_age_days <= 0:
        return None
    start = today - timedelta(days=int(max_age_days))
    return f"{start.isoformat()}to{today.isoformat()}"


class BraveNewsSearch:
    name = "brave"

    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
        clock: Clock | None = None,
        cost_per_call_usd: float = DEFAULT_COST_USD,
        max_calls_per_second: float = 1.0,
        send_country: bool = False,
        timeout: float = 20.0,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("BRAVE_SEARCH_API_KEY is not set")
        self.meter, self.clock = meter, clock or SystemClock()
        self.cost = float(cost_per_call_usd)
        self.send_country = send_country
        self._limit = RateLimiter(max_calls=max(1, int(max_calls_per_second)), per_seconds=1.0)
        self._c = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={"X-Subscription-Token": api_key, "Accept": "application/json"},
        )

    def search_news(
        self,
        query: str,
        *,
        country: str = "",
        language: str = "",
        count: int = 10,
        max_age_days: int | None = None,
    ) -> list[NewsResult]:
        now = self.clock.now()
        params: dict[str, Any] = {"q": query, "count": max(1, min(int(count), MAX_COUNT))}
        fresh = freshness_for(max_age_days, now.date())
        if fresh:
            params["freshness"] = fresh
        if language:
            params["search_lang"] = language
        if country and self.send_country:
            params["country"] = country.upper()

        def call() -> Any:
            self._limit.wait()
            return json_or_empty(read_request(self._c, "GET", ENDPOINT, "brave_search", params=params))

        data = self.meter.call("web_search", self.name, call, cost_usd=self.cost, units=1)
        return parse_results(data, now=now, language=language)

    def close(self) -> None:
        self._c.close()


def parse_results(data: Any, *, now: Any, language: str = "") -> list[NewsResult]:
    items = data.get("results") if isinstance(data, dict) else None
    out: list[NewsResult] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        url = str(it.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        published = parse_published(it.get("page_age"), now=now) or parse_published(it.get("age"), now=now)
        meta = it.get("meta_url") if isinstance(it.get("meta_url"), dict) else {}
        publisher = str(meta.get("hostname") or urlsplit(url).hostname or "").lower().removeprefix("www.")
        out.append(
            NewsResult(
                url=url,
                title=_plain(it.get("title")),
                description=_plain(it.get("description")),
                published_at=published,
                publisher=publisher,
                language=language,
                raw_age=str(it.get("age") or ""),
            )
        )
    return out


def _plain(v: Any) -> str:
    """Result text may carry highlight markup (``<strong>``) and entities; keep plain text."""
    return " ".join(html.unescape(_TAG.sub("", str(v or ""))).split())


def _factory(ctx: Any) -> BraveNewsSearch:
    cfg = ctx.config or {}
    return BraveNewsSearch(
        adapter_settings().brave_search_api_key.get_secret_value(),
        meter=meter_for(ctx),
        clock=ctx.clock,
        cost_per_call_usd=float(cfg.get("cost_per_call_usd", DEFAULT_COST_USD)),
        max_calls_per_second=float(cfg.get("max_calls_per_second", 1.0)),
        send_country=bool(cfg.get("send_country", False)),
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("web_search", "brave", _factory)
