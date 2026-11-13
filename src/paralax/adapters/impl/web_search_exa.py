"""Exa search as the ``web_search`` capability (implementation ``exa``; the default since 13 Nov 2026, owner).

Key: ``EXA_API_KEY`` (.env only). Missing key -> ``AdapterNotConfigured`` (the registry tries the next
binding; the talking-points collector records "web_search not configured" and carries on). Brave stays
registered as an alternative (bind ``web_search`` -> ``brave``).

API (checked 2026-11-13, https://exa.ai/docs/reference/search and its OpenAPI spec):
- VERIFIED: ``POST https://api.exa.ai/search``; header ``x-api-key: <key>``; JSON body ``query`` (required),
  ``numResults`` (1-100, default 10), ``type`` (``auto`` default; ``lite``, ``deep-lite``, ``deep``),
  ``category`` (``news`` is one of the values), ``startPublishedDate`` (ISO 8601 date-time),
  ``userLocation`` (two-letter ISO country, "localizes results"), ``contents.highlights`` (boolean or
  object; off unless requested).
- VERIFIED: errors 400 (validation), 401 (missing/invalid key), 402 (out of credits / budget), 403, 429
  (rate limit), 500, 503 (over capacity: retry with backoff). ``read_request`` maps these as for the other
  adapters (401/402/403 permanent, 429/5xx retryable).
- PARTLY VERIFIED (spec summary, not verbatim): the response has ``results``; each result ``url`` and
  ``title`` (required), ``publishedDate`` (ISO 8601, e.g. ``2026-11-02T00:00:00.000Z``), ``author``,
  ``highlights`` (list of strings). Parsed defensively: a result without a URL is skipped, one without a
  readable date keeps ``published_at=None`` (and is never used as a talking point). Exa has no language
  parameter: ``language`` is recorded on the result only.

Cost and pace: Exa's changelog lists search with contents (text and highlights included, 10 results) at
USD 7 per 1,000 requests. ``cost_per_call_usd`` (binding config, default 0.007) is metered into
``adapter_calls`` for every call; ``max_calls_per_second`` (default 2) paces calls in-process.
"""

from __future__ import annotations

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

ENDPOINT = "https://api.exa.ai/search"
MAX_RESULTS = 100
DEFAULT_COST_USD = 0.007
HIGHLIGHT_CHARS = 400


class ExaNewsSearch:
    name = "exa"

    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
        clock: Clock | None = None,
        cost_per_call_usd: float = DEFAULT_COST_USD,
        max_calls_per_second: float = 2.0,
        search_type: str = "auto",
        timeout: float = 30.0,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("EXA_API_KEY is not set")
        self.meter, self.clock = meter, clock or SystemClock()
        self.cost = float(cost_per_call_usd)
        self.search_type = search_type or "auto"
        self._limit = RateLimiter(max_calls=max(1, int(max_calls_per_second)), per_seconds=1.0)
        self._c = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={"x-api-key": api_key, "Accept": "application/json", "Content-Type": "application/json"},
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
        body: dict[str, Any] = {
            "query": query,
            "numResults": max(1, min(int(count), MAX_RESULTS)),
            "type": self.search_type,
            "category": "news",
            "contents": {"highlights": {"maxCharacters": HIGHLIGHT_CHARS}},
        }
        if max_age_days and max_age_days > 0:
            start = now - timedelta(days=int(max_age_days))
            body["startPublishedDate"] = start.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        if country and len(country) == 2:
            body["userLocation"] = country.upper()

        def call() -> Any:
            self._limit.wait()
            return json_or_empty(read_request(self._c, "POST", ENDPOINT, "exa_search", json=body))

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
        highlights = it.get("highlights")
        if isinstance(highlights, list):
            desc = " ".join(str(h) for h in highlights if h)
        else:
            desc = str(it.get("summary") or it.get("text") or "")
        out.append(
            NewsResult(
                url=url,
                title=" ".join(str(it.get("title") or "").split()),
                description=" ".join(desc.split())[:600],
                published_at=parse_published(it.get("publishedDate"), now=now),
                publisher=str(urlsplit(url).hostname or "").lower().removeprefix("www."),
                language=language,
                raw_age=str(it.get("publishedDate") or ""),
            )
        )
    return out


def _factory(ctx: Any) -> ExaNewsSearch:
    cfg = ctx.config or {}
    return ExaNewsSearch(
        adapter_settings().exa_api_key.get_secret_value(),
        meter=meter_for(ctx),
        clock=ctx.clock,
        cost_per_call_usd=float(cfg.get("cost_per_call_usd", DEFAULT_COST_USD)),
        max_calls_per_second=float(cfg.get("max_calls_per_second", 2.0)),
        search_type=str(cfg.get("type", "auto")),
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("web_search", "exa", _factory)
