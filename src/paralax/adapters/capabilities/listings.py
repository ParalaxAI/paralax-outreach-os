"""Listings capability: read a listing PLATFORM (many businesses of one kind in one place) for companies.

A listing platform is a site where many businesses of one kind are listed together: DubiCars' dealer
directory, booking.com and Agoda for hotels, Houzz or Yellow Pages UAE for interior designers. One sweep of a
platform finds many companies at once, which is cheaper than finding them one by one (owner, 21 Nov 2026).

- ``search(platform, query, location=...)`` returns one page of ``Listing`` rows for businesses of a
  kind in an area (e.g. platform "booking.com", query "hotels", location "Dubai"). Follow ``next_page_token``.
- ``detail(listing_url)`` reads one listing page and returns the same row, fuller (a dealer's phone and own
  website on its DubiCars page, for example).

Rules every implementation keeps (``adapters/contracts/listings.py`` checks them):
- ``platform`` is the platform's bare domain ("booking.com"), and ``listing_url`` is a page ON the platform.
- ``website`` is the business's OWN website only when the platform shows one; a platform URL is never put
  there (the Market Mapper also refuses platform domains as a company's own website, MM-029).
- ``phones`` are E.164 strings; numbers that do not parse are dropped.
- Business information only (MM-040): no reviewer names, no personal emails, no people.
- Read only: no login, no booking, no form other than a platform's own public search box.

Most of these platforms forbid automated collection in their terms of use, so every real implementation is
gated per campaign by the owner's ``listing_scraping`` switch (``adapters/registry.py``).
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from paralax.adapters.capabilities.places import LatLng
from paralax.domain.normalize import normalize_domain, normalize_phone

PAGE_LIMIT_MAX = 200  # listings per search call (one Apify run, one TinyFish run or one directory page)


class Listing(BaseModel):
    platform: str  # bare domain, e.g. "booking.com"
    name: str
    listing_url: str  # the business's page on the platform
    listing_id: str = ""  # the platform's own id when it shows one
    website: str | None = None  # the business's OWN website, if the platform shows it
    phones: list[str] = Field(default_factory=list)  # E.164
    address: str = ""
    city: str = ""
    country: str = ""
    location: LatLng | None = None
    rating: float | None = None
    rating_scale: float | None = None  # 10 on booking.com and Agoda, 5 on most others
    review_count: int | None = None
    star_class: float | None = None  # hotels: official star rating (0 to 5)
    rooms: int | None = None  # hotels: number of rooms, when shown
    price_band: str | None = None  # e.g. "AED 450-900 per night", "AED 29,999 - AED 595,000"
    category: str = ""  # the platform's own category, e.g. "Hotel", "Apartment", "Used car dealer"
    extra: dict[str, Any] = Field(default_factory=dict)  # other business facts (e.g. {"cars_listed": 30})


class ListingsPage(BaseModel):
    listings: list[Listing] = Field(default_factory=list)
    next_page_token: str | None = None


@runtime_checkable
class ListingsSource(Protocol):
    def search(
        self,
        platform: str,
        query: str,
        *,
        location: str,
        page_token: str | None = None,
        limit: int = 50,
    ) -> ListingsPage:
        """One page of businesses matching ``query`` in ``location`` (an emirate or city) on ``platform``."""
        ...

    def detail(self, listing_url: str) -> Listing:
        """One listing page, read in full."""
        ...


# ----------------------------------------------------------------------------------------- helpers


def normalize_platform(platform: str) -> str:
    """'https://www.booking.com/' or 'Booking.com' -> 'booking.com'."""
    return normalize_domain(platform)


def on_platform(url: str, platform: str) -> bool:
    """True when ``url`` is a page on ``platform`` (sub-domains included, e.g. dubai.dubizzle.com)."""
    host = normalize_domain(url)
    p = normalize_platform(platform)
    return bool(host and p) and (host == p or host.endswith("." + p))


def platform_of(url: str, platforms: list[str] | tuple[str, ...] = ()) -> str:
    """The platform a listing URL belongs to: the first of ``platforms`` it is on, else its bare domain."""
    for p in platforms:
        if on_platform(url, p):
            return normalize_platform(p)
    return normalize_domain(url)


def is_http_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def clean_phones(raw: Any, region: str = "AE") -> list[str]:
    """E.164 numbers from a string, a list of strings or None (unparseable numbers are dropped)."""
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    out: list[str] = []
    for r in items:
        if not r or not isinstance(r, (str, int)):
            continue
        e164 = normalize_phone(str(r), region)
        if e164 and e164 not in out:
            out.append(e164)
    return out


def own_website(raw: Any, platform: str) -> str | None:
    """The business's own site, or None when ``raw`` is empty, not a URL, or a page on the platform."""
    if not is_http_url(raw):
        return None
    url = str(raw).strip()
    return None if on_platform(url, platform) else url


def to_float(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip().split()[0])
    except (ValueError, IndexError):
        return None


def to_int(v: Any) -> int | None:
    f = to_float(v)
    return int(f) if f is not None and f >= 0 else None


def finalize_page(listings: list[Listing], *, limit: int) -> list[Listing]:
    """Dedupe by listing URL (first wins) and apply the limit. Every implementation ends with this."""
    seen: dict[str, Listing] = {}
    for li in listings:
        seen.setdefault(li.listing_url, li)
    return list(seen.values())[: max(0, min(int(limit), PAGE_LIMIT_MAX))]
