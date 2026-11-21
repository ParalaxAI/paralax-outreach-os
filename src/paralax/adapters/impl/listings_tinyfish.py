"""Listing platforms read by TinyFish's web agent (a hosted browser that follows a plain-English goal).

Used for platforms that need a real browser (JavaScript, bot checks) and as the fallback for any platform
without a dedicated reader (the ``router`` implementation decides).

Docs (checked 2026-11-21):
- Endpoint: https://docs.tinyfish.ai/api-reference/automation/run-browser-automation-synchronously
  ``POST https://agent.tinyfish.ai/v1/automation/run``; JSON body: ``url`` (start page, required), ``goal``
  (natural-language task, required), ``browser_profile`` ("lite" | "stealth"), ``agent_config``
  (``max_steps`` 1-500, default 150; ``max_duration_seconds``), ``proxy_config`` (``enabled``,
  ``country_code``). The sync call waits for the run (stops after 10 minutes) and returns ``run_id``,
  ``status`` ("COMPLETED" | "FAILED"), ``num_of_steps``, ``result`` (object) and ``error`` (``code``,
  ``message``, ``category``: SYSTEM_FAILURE | AGENT_FAILURE | BILLING_FAILURE | UNKNOWN, ``retry_after``).
- Auth: ``X-API-Key: <key>`` header (https://docs.tinyfish.ai/agent-api/reference). HTTP 401 bad key,
  402/403 wallet or credits, 429 rate limit.
- Pricing (https://tinyfish.ai/pricing, as captured 12 Nov 2026): pay as you go from a wallet, about
  **USD 0.016 per agent step**; failed runs reportedly cost nothing. The step count is only known after the
  run, so the meter books ``EXPECTED_STEPS`` x the step price per call (an estimate; the TinyFish dashboard
  has the exact spend).

Key: ``TINYFISH_API_KEY`` (``.env``). Missing -> ``AdapterNotConfigured`` (the registry tries the next one).
The goal tells the agent to read only the result list, never log in, never book and never fill in any form
other than the platform's own public search box.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, quote_plus

import httpx
from pydantic import SecretStr

from paralax.adapters.capabilities.listings import (
    Listing,
    ListingsPage,
    clean_phones,
    finalize_page,
    is_http_url,
    normalize_platform,
    on_platform,
    own_website,
    to_float,
    to_int,
)
from paralax.adapters.impl._common import (
    NULL_METER,
    AdapterAuthError,
    AdapterNotConfigured,
    AdapterSettings,
    Meter,
    json_or_empty,
    meter_for,
    read_request,
)
from paralax.orchestrator.errors import Permanent, Retryable

URL = "https://agent.tinyfish.ai/v1/automation/run"
USD_PER_STEP = 0.016
EXPECTED_STEPS = 25  # metering estimate per run (a results page is usually read in 10-30 steps)
MAX_STEPS = 60
TIMEOUT_S = 620.0  # the sync endpoint stops after 10 minutes

# Start pages that are already a result list where the URL shape is known; anything else starts on the
# platform's home page and the goal asks the agent to use the site's own search box.
SEARCH_URLS: dict[str, str] = {
    "booking.com": "https://www.booking.com/searchresults.html?ss={place_plus}&lang=en-gb",
    "yellowpages-uae.com": "https://www.yellowpages-uae.com/uae/{query_slug}",
    "dubicars.com": "https://www.dubicars.com/dealers/{location_slug}",
}

FIELDS = (
    '"name", "listing_url" (the full URL of the business\'s own page on this site), "listing_id", "website" '
    '(the business\'s OWN website only if the page shows one, never a link on this site), "phones" (list), '
    '"address", "city", "rating", "rating_scale" (e.g. 10 or 5), "review_count", "star_class" (hotels: '
    'official stars 0-5), "rooms", "price_band" (as shown), "category"'
)


class _Keys(AdapterSettings):
    tinyfish_api_key: SecretStr = SecretStr("")


def _slug(text: str) -> str:
    return "-".join("".join(ch if ch.isalnum() else " " for ch in text.casefold()).split())


def start_url(platform: str, query: str, location: str, overrides: dict[str, str] | None = None) -> str:
    tpl = {**SEARCH_URLS, **(overrides or {})}.get(platform)
    if not tpl:
        return f"https://www.{platform}/"
    place = f"{location}, United Arab Emirates"
    return tpl.format(
        place=quote(place),
        place_plus=quote_plus(place),
        query=quote(query),
        query_slug=_slug(query),
        location_slug=_slug(location),
    )


def search_goal(platform: str, query: str, location: str) -> str:
    return (
        f"You are reading {platform}, a site that lists many businesses. Find the businesses that match "
        f"'{query}' in {location}, United Arab Emirates. If this page is not already a list of results, type "
        "that search into the site's own public search box (that is the only form you may use). "
        "Read ONLY the "
        "visible list of results on the current results page: do not open each result, do not log in, do not "
        "book, accept nothing, fill in nothing else. Return JSON exactly like "
        f'{{"listings": [{{{FIELDS}}}], "next_page_url": "<the URL of the next results page, or null>"}}. '
        "Use null for anything the page does not show. Never guess or invent values."
    )


def detail_goal(platform: str) -> str:
    return (
        f"This is one business's page on {platform}. Read this page only (do not log in, book or fill in any "
        f"form) and return JSON exactly like {{{FIELDS}}}. Use null for anything the page does not show. "
        "Never guess or invent values."
    )


def _result_obj(result: Any) -> Any:
    if isinstance(result, str):
        try:
            return json.loads(result)
        except ValueError:
            return {}
    return result if result is not None else {}


def parse_item(it: dict[str, Any], *, platform: str, base_url: str = "") -> Listing | None:
    name = str(it.get("name") or "").strip()
    url = it.get("listing_url") or it.get("url") or base_url
    if not name or not is_http_url(url) or not on_platform(str(url), platform):
        return None
    rating, scale = to_float(it.get("rating")), to_float(it.get("rating_scale"))
    stars = to_float(it.get("star_class"))
    return Listing(
        platform=platform,
        name=name[:300],
        listing_url=str(url).strip(),
        listing_id=str(it.get("listing_id") or "")[:100],
        website=own_website(it.get("website"), platform),
        phones=clean_phones(it.get("phones") or it.get("phone")),
        address=str(it.get("address") or "")[:500],
        city=str(it.get("city") or "")[:100],
        rating=rating,
        rating_scale=scale or (10.0 if rating is not None and rating > 5 else None),
        review_count=to_int(it.get("review_count")),
        star_class=stars if stars is not None and 0 <= stars <= 5 else None,
        rooms=to_int(it.get("rooms")),
        price_band=(str(it["price_band"])[:100] if it.get("price_band") else None),
        category=str(it.get("category") or "")[:100],
    )


class TinyFishListings:
    name = "tinyfish"

    def __init__(
        self,
        api_key: str,
        *,
        browser_profile: str = "stealth",
        proxy_country: str | None = "AE",
        max_steps: int = MAX_STEPS,
        search_urls: dict[str, str] | None = None,
        timeout: float = TIMEOUT_S,
        transport: httpx.BaseTransport | None = None,
        meter: Meter = NULL_METER,
    ) -> None:
        if not api_key:
            raise AdapterNotConfigured("TINYFISH_API_KEY is not set")
        self.browser_profile, self.proxy_country, self.max_steps = browser_profile, proxy_country, max_steps
        self.search_urls = dict(search_urls or {})
        self.meter = meter
        self._client = httpx.Client(
            timeout=timeout, transport=transport, headers={"X-API-Key": api_key, "Accept": "application/json"}
        )

    def _run(self, url: str, goal: str) -> Any:
        body: dict[str, Any] = {
            "url": url,
            "goal": goal,
            "browser_profile": self.browser_profile,
            "agent_config": {"max_steps": int(self.max_steps)},
        }
        if self.proxy_country:
            body["proxy_config"] = {"enabled": True, "country_code": self.proxy_country}

        def call() -> Any:
            data = json_or_empty(read_request(self._client, "POST", URL, "tinyfish", json=body))
            if not isinstance(data, dict):
                raise Permanent("tinyfish: unexpected response (not an object)")
            if data.get("status") == "COMPLETED":
                return _result_obj(data.get("result"))
            err = data.get("error") or {}
            code, cat = str(err.get("code") or ""), str(err.get("category") or "")
            run_id = data.get("run_id") or "?"
            msg = f"tinyfish: run {run_id} {code or 'failed'}: {str(err.get('message'))[:200]}"
            if cat == "BILLING_FAILURE" or code in ("INSUFFICIENT_CREDITS", "FREE_ALLOWANCE_EXHAUSTED"):
                raise AdapterAuthError(msg)
            if cat == "SYSTEM_FAILURE" or code in ("RATE_LIMIT_EXCEEDED", "SERVICE_BUSY", "TIMEOUT"):
                raise Retryable(msg)
            raise Permanent(msg)  # SITE_BLOCKED, TASK_FAILED, MAX_STEPS_EXCEEDED ...: retrying won't help

        return self.meter.call("listings", self.name, call, cost_usd=USD_PER_STEP * EXPECTED_STEPS, units=1)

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
        url = page_token if is_http_url(page_token) else start_url(p, query, location, self.search_urls)
        res = self._run(str(url), search_goal(p, query, location))
        items = res.get("listings") if isinstance(res, dict) else res
        rows = [li for it in items or [] if isinstance(it, dict) and (li := parse_item(it, platform=p))]
        nxt = res.get("next_page_url") if isinstance(res, dict) else None
        nxt = str(nxt) if is_http_url(nxt) and on_platform(str(nxt), p) and nxt != url else None
        return ListingsPage(listings=finalize_page(rows, limit=limit), next_page_token=nxt)

    def detail(self, listing_url: str) -> Listing:
        if not is_http_url(listing_url):
            raise Permanent("listings: detail needs an http(s) listing URL")
        p = normalize_platform(listing_url)
        res = self._run(listing_url, detail_goal(p))
        li = parse_item(res if isinstance(res, dict) else {}, platform=p, base_url=listing_url)
        if li is None:
            raise Permanent(f"tinyfish: nothing readable at {listing_url[:200]}")
        return li.model_copy(update={"listing_url": listing_url})

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> TinyFishListings:
    cfg = ctx.config or {}
    key = _Keys().tinyfish_api_key.get_secret_value()
    return TinyFishListings(
        key,
        browser_profile=str(cfg.get("browser_profile", "stealth")),
        proxy_country=cfg.get("proxy_country", "AE"),
        max_steps=int(cfg.get("max_steps", MAX_STEPS)),
        search_urls=dict(cfg.get("search_urls") or {}),
        meter=meter_for(ctx),
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("listings", "tinyfish", _factory)
