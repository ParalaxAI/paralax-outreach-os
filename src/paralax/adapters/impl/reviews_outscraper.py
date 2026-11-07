"""Google Maps reviews via Outscraper ``/maps/reviews-v3``.

Docs (checked 2026-11-08): https://app.outscraper.com/api-docs (renders client-side; the request format below
was confirmed from Outscraper's official Python SDK, which is generated from the same API:
https://github.com/outscraper/outscraper-python/blob/master/outscraper/client.py and ``transport.py``).
- ``GET https://api.app.outscraper.com/maps/reviews-v3`` with header ``X-API-KEY``.
- Query params: ``query`` (place id, Maps URL or name), ``reviewsLimit``, ``limit`` (places per query; 1),
  ``sort`` ("newest"), ``cutoff`` (unix timestamp: oldest review to return), ``ignoreEmpty``, ``language``,
  ``async`` (false = wait for the result).
- The SDK forces async for ``reviewsLimit`` > 499 or 0. An async/pending answer has
  ``status: "Pending"`` and an ``id``; it is polled at ``GET /requests/{id}`` (the SDK polls every 5 s
  for up to an hour). We do the same, with a smaller budget.
- Response: ``{"id", "status", "data": [ place, ... ]}``; each place has ``place_id``/``google_id`` and
  ``reviews_data``: ``review_id``, ``author_title``, ``review_text``, ``review_rating``, ``review_timestamp``
  (unix) / ``review_datetime_utc`` ("MM/DD/YYYY HH:MM:SS"), ``owner_answer``, ``owner_answer_timestamp``,
  ``review_link``. Field names come from Outscraper's published examples (the interactive reference could not
  be fetched), so the parser accepts both the timestamp and the datetime-string forms.
- Pricing: https://outscraper.com/pricing/ - Google Maps Reviews: **first 500 reviews free, then USD 3 per
  1,000 (501-100,000 tier)**. We meter USD 0.003 per requested review (upper bound).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from paralax.adapters.capabilities.reviews import Review, finalize
from paralax.adapters.impl._common import (
    NULL_METER,
    AdapterNotConfigured,
    Meter,
    adapter_settings,
    json_or_empty,
    meter_for,
    read_request,
)
from paralax.orchestrator.errors import Permanent, Retryable

BASE = "https://api.app.outscraper.com"
USD_PER_REVIEW = 0.003


def _ts(v: Any) -> datetime | None:
    if v in (None, "", 0):
        return None
    try:
        return datetime.fromtimestamp(int(v), UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def _dt_str(v: Any) -> datetime | None:
    if not v:
        return None
    for fmt in ("%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(v), fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def parse_review(
    rv: dict[str, Any], *, place_id: str, keep_author: bool, language: str | None
) -> Review | None:
    published = _ts(rv.get("review_timestamp")) or _dt_str(rv.get("review_datetime_utc"))
    rating = rv.get("review_rating")
    rid = rv.get("review_id")
    if not rid or published is None or not rating:
        return None
    return Review(
        review_id=str(rid),
        place_id=place_id,
        author_name=(rv.get("author_title") or None) if keep_author else None,
        rating=int(rating),
        text=rv.get("review_text") or "",
        language=rv.get("review_language") or language,
        published_at=published,
        owner_response_text=rv.get("owner_answer") or None,
        owner_response_at=_ts(rv.get("owner_answer_timestamp"))
        or _dt_str(rv.get("owner_answer_timestamp_datetime_utc")),
        source_url=rv.get("review_link") or "",
    )


class OutscraperReviews:
    name = "outscraper"

    def __init__(
        self,
        api_key: str,
        *,
        keep_author: bool = False,
        language: str = "en",
        timeout: float = 120.0,
        poll_every_s: float = 5.0,
        max_wait_s: float = 600.0,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("OUTSCRAPER_API_KEY is not set")
        self.keep_author, self.language, self.meter = keep_author, language, meter
        self.poll_every_s, self.max_wait_s, self._sleep = poll_every_s, max_wait_s, sleep
        self._client = httpx.Client(
            base_url=BASE, timeout=timeout, transport=transport, headers={"X-API-KEY": api_key}
        )

    def _wait(self, payload: dict[str, Any]) -> dict[str, Any]:
        waited = 0.0
        while payload.get("status") == "Pending":
            rid = payload.get("id")
            if not rid:
                raise Retryable("outscraper: pending result without a request id")
            if waited >= self.max_wait_s:
                raise Retryable(f"outscraper: request {rid} still pending after {waited:.0f}s")
            self._sleep(self.poll_every_s)
            waited += self.poll_every_s
            payload = json_or_empty(read_request(self._client, "GET", f"/requests/{rid}", "outscraper"))
        return payload

    def fetch(
        self, place_id_or_url: str, *, max_reviews: int = 200, since: datetime | None = None
    ) -> list[Review]:
        target = place_id_or_url.strip()
        if not target:
            raise Permanent("reviews: empty place id")
        params: dict[str, Any] = {
            "query": target,
            "reviewsLimit": max_reviews,
            "limit": 1,
            "sort": "newest",
            "ignoreEmpty": "false",
            "language": self.language,
            "async": "false",
        }
        if since is not None:
            params["cutoff"] = int(since.timestamp())

        def call() -> list[Review]:
            payload = json_or_empty(
                read_request(self._client, "GET", "/maps/reviews-v3", "outscraper", params=params)
            )
            if isinstance(payload, dict) and payload.get("error"):
                raise Permanent(f"outscraper: {str(payload.get('errorMessage') or payload['error'])[:200]}")
            if isinstance(payload, dict):
                payload = self._wait(payload)
                data = payload.get("data") or []
            else:
                data = payload
            out: list[Review] = []
            for place in data:
                if isinstance(place, list):  # one list per query in some responses
                    places = place
                else:
                    places = [place]
                for pl in places:
                    if not isinstance(pl, dict):
                        continue
                    pid = str(pl.get("place_id") or pl.get("google_id") or target)
                    for rv in pl.get("reviews_data") or []:
                        r = parse_review(
                            rv, place_id=pid, keep_author=self.keep_author, language=self.language
                        )
                        if r:
                            out.append(r)
            return finalize(out, max_reviews=max_reviews, since=since)

        return self.meter.call(
            "reviews", self.name, call, cost_usd=USD_PER_REVIEW * max_reviews, units=max_reviews
        )

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> OutscraperReviews:
    key = adapter_settings().outscraper_api_key.get_secret_value()
    return OutscraperReviews(
        key, keep_author=bool(ctx.config.get("keep_author", False)), meter=meter_for(ctx)
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("reviews", "outscraper", _factory)
