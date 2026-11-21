"""Contract checks for the ``listings`` capability (fake, httpx, Apify, TinyFish, router).

Every implementation returns pages and detail rows that pass these checks: the platform is the bare domain,
each listing URL is a page ON that platform and unique in the page, a platform URL is never the business's own
website, phones are E.164 and the numeric facts are in range.
"""

from __future__ import annotations

import re

from paralax.adapters.capabilities.listings import (
    PAGE_LIMIT_MAX,
    Listing,
    ListingsPage,
    normalize_platform,
    on_platform,
)

_E164 = re.compile(r"^\+[1-9]\d{6,14}$")


def check_listing(li: Listing, *, platform: str) -> None:
    assert isinstance(li, Listing)
    p = normalize_platform(platform)
    assert li.platform == p, f"platform is the bare domain ({li.platform!r} != {p!r})"
    assert li.name.strip(), "every listing has a name"
    assert on_platform(li.listing_url, p), "the listing URL is a page on the platform"
    assert li.website is None or not on_platform(li.website, p), "a platform page is never the own website"
    assert all(_E164.match(x) for x in li.phones), "phones are E.164"
    assert len(li.phones) == len(set(li.phones)), "no duplicate phones"
    if li.rating is not None:
        assert li.rating >= 0
        assert li.rating_scale is None or li.rating <= li.rating_scale
    assert li.review_count is None or li.review_count >= 0
    assert li.star_class is None or 0 <= li.star_class <= 5
    assert li.rooms is None or li.rooms >= 0
    assert li.location is None or (-90 <= li.location.latitude <= 90 and -180 <= li.location.longitude <= 180)


def check_listings_page(page: ListingsPage, *, platform: str, limit: int) -> None:
    assert isinstance(page, ListingsPage)
    assert len(page.listings) <= min(limit, PAGE_LIMIT_MAX), "no more than the limit"
    urls = [li.listing_url for li in page.listings]
    assert len(urls) == len(set(urls)), "duplicate listing URLs in a page"
    for li in page.listings:
        check_listing(li, platform=platform)
    assert page.next_page_token is None or (isinstance(page.next_page_token, str) and page.next_page_token)
