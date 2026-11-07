"""Google Maps reviews via the Apify actor ``compass/google-maps-reviews-scraper``.

Docs (checked 2026-11-08):
- Endpoint: https://docs.apify.com/api/v2/act-run-sync-get-dataset-items-post
  ``POST https://api.apify.com/v2/acts/compass~google-maps-reviews-scraper/run-sync-get-dataset-items``.
  The JSON body is the actor INPUT; the response (201) is the dataset items array. The run is limited to
  **300 s**; longer runs return **408** (mapped to Retryable; switch to the async run endpoint if it recurs).
  ``maxItems`` caps the items we are charged for; ``clean=true`` drops empty items.
- Auth: https://docs.apify.com/platform/integrations/api - the ``Authorization: Bearer <token>`` header is
  recommended over the ``token`` query parameter (keeps the token out of URLs and logs).
- Actor input/output: https://apify.com/compass/google-maps-reviews-scraper/input-schema
  input ``placeIds`` | ``startUrls``, ``maxReviews``, ``reviewsSort`` ("newest"), ``reviewsStartDate``
  (absolute date), ``language``, ``personalData`` (reviewer name/id/url/photo; we send False by default);
  output ``reviewId``, ``placeId``, ``name``, ``stars``, ``text``, ``publishedAtDate`` (ISO),
  ``responseFromOwnerText``, ``responseFromOwnerDate``, ``reviewUrl``, ``language``/``originalLanguage``.
- Pricing (actor page): pay per event, **"from USD 0.30 / 1,000 scraped reviews"** (plan dependent). We meter
  USD 0.0005 per review returned as a conservative estimate.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from paralax.adapters.capabilities.reviews import Review, finalize, is_place_url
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

ACTOR = "compass~google-maps-reviews-scraper"
URL = f"https://api.apify.com/v2/acts/{ACTOR}/run-sync-get-dataset-items"
USD_PER_REVIEW = 0.0005
RUN_TIMEOUT_S = 290  # below the 300 s sync limit


def _dt(s: Any) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_item(it: dict[str, Any], *, place_id: str, keep_author: bool) -> Review | None:
    published = _dt(it.get("publishedAtDate"))
    stars = it.get("stars") or it.get("rating")
    rid = it.get("reviewId")
    if not rid or published is None or not stars:
        return None
    return Review(
        review_id=str(rid),
        place_id=str(it.get("placeId") or place_id),
        author_name=(it.get("name") or None) if keep_author else None,
        rating=int(stars),
        text=it.get("text") or "",
        language=it.get("originalLanguage") or it.get("language") or None,
        published_at=published,
        owner_response_text=it.get("responseFromOwnerText") or None,
        owner_response_at=_dt(it.get("responseFromOwnerDate")),
        source_url=it.get("reviewUrl") or it.get("url") or "",
    )


class ApifyReviews:
    name = "apify"

    def __init__(
        self,
        token: str,
        *,
        keep_author: bool = False,
        language: str = "en",
        timeout: float = 320.0,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not token:
            raise AdapterNotConfigured("APIFY_API_TOKEN is not set")
        self.keep_author, self.language, self.meter = keep_author, language, meter
        self._client = httpx.Client(
            timeout=timeout, transport=transport, headers={"Authorization": f"Bearer {token}"}
        )

    def fetch(
        self, place_id_or_url: str, *, max_reviews: int = 200, since: datetime | None = None
    ) -> list[Review]:
        target = place_id_or_url.strip()
        if not target:
            raise Permanent("reviews: empty place id")
        body: dict[str, Any] = {
            "maxReviews": max_reviews,
            "reviewsSort": "newest",
            "language": self.language,
            "personalData": self.keep_author,
        }
        if is_place_url(target):
            body["startUrls"] = [{"url": target}]
        else:
            body["placeIds"] = [target]
        if since is not None:
            body["reviewsStartDate"] = since.date().isoformat()
        params = {"timeout": RUN_TIMEOUT_S, "maxItems": max_reviews, "clean": "true", "format": "json"}

        def call() -> list[Review]:
            r = read_request(self._client, "POST", URL, "apify", params=params, json=body)
            items = json_or_empty(r)
            if not isinstance(items, list):
                raise Permanent("apify: unexpected response (not a list of dataset items)")
            out = [
                rv
                for it in items
                if isinstance(it, dict)
                and (rv := parse_item(it, place_id=target, keep_author=self.keep_author))
            ]
            return finalize(out, max_reviews=max_reviews, since=since)

        return self.meter.call(
            "reviews", self.name, call, cost_usd=USD_PER_REVIEW * max_reviews, units=max_reviews
        )

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> ApifyReviews:
    tok = adapter_settings().apify_api_token.get_secret_value()
    return ApifyReviews(tok, keep_author=bool(ctx.config.get("keep_author", False)), meter=meter_for(ctx))


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("reviews", "apify", _factory)
