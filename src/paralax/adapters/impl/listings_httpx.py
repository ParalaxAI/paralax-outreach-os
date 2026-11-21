"""Server-rendered business directories read with our own polite fetcher (no browser, no paid service).

For directory pages that are plain HTML and that robots.txt allows (checked 2026-11-21):
- DubiCars dealer directory: ``https://www.dubicars.com/dealers/<emirate>?page=N`` (16 dealers a page;
  robots.txt disallows /search, /api, /ajax and some query strings, not /dealers or ``?page=``). Each card
  carries the dealer's name, emirate, the number of cars listed and the map position; the dealer page
  carries a schema.org ``AutoDealer`` JSON-LD block with the phone, the dealer's own website (``sameAs``),
  the street address and the price range.

Every request goes through ``web_fetch``'s ``PoliteFetcher`` (robots.txt honoured, at least 2 s between
requests to one host, GET only, no cookies, no login). ``detail`` reads any page's schema.org JSON-LD
(LocalBusiness, AutoDealer, Hotel, ...), so it also works on other directories' listing pages. Personal data
is not taken: an email in the JSON-LD is ignored (MM-040).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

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
from paralax.adapters.capabilities.places import LatLng
from paralax.adapters.capabilities.web_fetch import WebFetcher
from paralax.orchestrator.errors import Permanent

_LATLNG = re.compile(r"[?&]q=(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class Directory:
    platform: str
    first_page: str  # format keys: location_slug
    next_page: str  # format keys: location_slug, page
    card_link: re.Pattern[str]  # a business's page on the platform
    id_attr: str  # the attribute that ties a card's links together
    name_attr: str
    location_attr: str
    extra_attrs: dict[str, str] = field(default_factory=dict)  # attribute -> Listing.extra key
    category: str = ""


DIRECTORIES: dict[str, Directory] = {
    "dubicars.com": Directory(
        platform="dubicars.com",
        first_page="https://www.dubicars.com/dealers/{location_slug}",
        next_page="https://www.dubicars.com/dealers/{location_slug}?page={page}",
        card_link=re.compile(r"^https://www\.dubicars\.com/dealers/[a-z0-9-]+-\d+$"),
        id_attr="data-dealer-id",
        name_attr="data-dealer-name",
        location_attr="data-dealer-location",
        extra_attrs={"data-cars-count": "cars_listed"},
        category="Car dealer",
    ),
}


def slug(text: str) -> str:
    return "-".join("".join(ch if ch.isalnum() else " " for ch in (text or "").casefold()).split())


class _Cards(HTMLParser):
    """Anchors and buttons of a directory page, grouped by the card id attribute."""

    def __init__(self, d: Directory) -> None:
        super().__init__(convert_charrefs=True)
        self.d = d
        self.cards: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        href = a.get("href", "")
        if tag == "a" and href:
            self.hrefs.append(href)
        cid = a.get(self.d.id_attr)
        if not cid:
            return
        card = self.cards.get(cid)
        if card is None:
            card = self.cards[cid] = {"id": cid}
            self.order.append(cid)
        for k in (self.d.name_attr, self.d.location_attr, *self.d.extra_attrs):
            if a.get(k) and k not in card:
                card[k] = a[k]
        if href and self.d.card_link.match(href):
            card.setdefault("url", href)
        m = _LATLNG.search(href)
        if m:
            card.setdefault("latlng", (float(m.group(1)), float(m.group(2))))


class _JsonLd(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._in = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("type", "").strip().lower() == "application/ld+json":
            self._in = True
            self.blocks.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in = False

    def handle_data(self, data: str) -> None:
        if self._in and self.blocks:
            self.blocks[-1] += data


def _walk(obj: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(obj, list):
        for x in obj:
            out += _walk(x)
    elif isinstance(obj, dict):
        out.append(obj)
        out += _walk(obj.get("@graph") or [])
    return out


def json_ld_business(html: str) -> dict[str, Any] | None:
    """The first schema.org object on the page that looks like a business (a name plus an address/phone)."""
    p = _JsonLd()
    p.feed(html or "")
    for raw in p.blocks:
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        for obj in _walk(data):
            if obj.get("name") and (obj.get("telephone") or obj.get("address")):
                return obj
    return None


def _text(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("name") or v.get("ratingValue") or "")
    if isinstance(v, list):
        return _text(v[0]) if v else ""
    return str(v or "")


def listing_from_json_ld(obj: dict[str, Any], *, platform: str, url: str) -> Listing:
    addr = obj.get("address") if isinstance(obj.get("address"), dict) else {}
    parts = [addr.get(k) for k in ("streetAddress", "addressLocality", "addressRegion")]
    address = ", ".join(str(x) for x in parts if x) or (
        obj.get("address") if isinstance(obj.get("address"), str) else ""
    )
    same = obj.get("sameAs")
    sites = [same] if isinstance(same, str) else [x for x in same or [] if isinstance(x, str)]
    website = next((w for x in sites if (w := own_website(x, platform))), None)
    geo = obj.get("geo") if isinstance(obj.get("geo"), dict) else {}
    lat, lng = to_float(geo.get("latitude")), to_float(geo.get("longitude"))
    agg = obj.get("aggregateRating") if isinstance(obj.get("aggregateRating"), dict) else {}
    stars = to_float(_text(obj.get("starRating")))
    return Listing(
        platform=platform,
        name=str(obj.get("name"))[:300],
        listing_url=url,
        website=website,
        phones=clean_phones(obj.get("telephone")),
        address=str(address)[:500],
        city=str(addr.get("addressLocality") or "")[:100],
        country=str(addr.get("addressCountry") or "")[:100]
        if isinstance(addr.get("addressCountry"), str)
        else "",
        location=LatLng(latitude=lat, longitude=lng) if lat is not None and lng is not None else None,
        rating=to_float(agg.get("ratingValue")),
        rating_scale=to_float(agg.get("bestRating")) or (5.0 if agg.get("ratingValue") else None),
        review_count=to_int(agg.get("reviewCount") or agg.get("ratingCount")),
        star_class=stars if stars is not None and 0 < stars <= 5 else None,
        rooms=to_int(obj.get("numberOfRooms")),
        price_band=str(obj["priceRange"])[:100] if obj.get("priceRange") else None,
        category=_text(obj.get("@type"))[:100],
    )


class HttpxListings:
    name = "httpx"

    def __init__(self, fetcher: WebFetcher, *, directories: dict[str, Directory] | None = None) -> None:
        self.fetcher = fetcher
        self.directories = dict(directories or DIRECTORIES)

    def _page(self, url: str) -> str:
        page = self.fetcher.fetch(url)  # RobotsDisallowed (Permanent) when robots.txt forbids it
        if page.status >= 400:
            raise Permanent(f"listings: HTTP {page.status} at {url[:200]}")
        return page.html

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
        d = self.directories.get(p)
        if d is None:
            raise Permanent(f"listings: no directory reader for {p} (use tinyfish)")
        if not query.strip():
            raise Permanent("listings: platform and query are required")
        n = int(page_token or 1)
        loc = slug(location)
        url = (
            d.first_page.format(location_slug=loc)
            if n == 1
            else d.next_page.format(location_slug=loc, page=n)
        )
        cards = _Cards(d)
        cards.feed(self._page(url))
        rows: list[Listing] = []
        for cid in cards.order:
            c = cards.cards[cid]
            name, link = str(c.get(d.name_attr) or "").strip(), c.get("url")
            if not name or not link:
                continue
            city = str(c.get(d.location_attr) or "")
            ll = c.get("latlng")
            rows.append(
                Listing(
                    platform=p,
                    name=name[:300],
                    listing_url=link,
                    listing_id=cid[:100],
                    address=f"{city}, United Arab Emirates" if city else "",
                    city=city[:100],
                    country="AE" if city else "",
                    location=LatLng(latitude=ll[0], longitude=ll[1]) if ll else None,
                    category=d.category,
                    extra={key: to_int(c[attr]) for attr, key in d.extra_attrs.items() if c.get(attr)},
                )
            )
        marker = d.next_page.format(location_slug=loc, page=n + 1)
        has_next = any(h == marker or h.endswith(marker.split("/", 3)[-1]) for h in cards.hrefs)
        return ListingsPage(
            listings=finalize_page(rows, limit=limit),
            next_page_token=str(n + 1) if has_next and rows else None,
        )

    def detail(self, listing_url: str) -> Listing:
        if not is_http_url(listing_url):
            raise Permanent("listings: detail needs an http(s) listing URL")
        p = next(
            (x for x in self.directories if on_platform(listing_url, x)), normalize_platform(listing_url)
        )
        obj = json_ld_business(self._page(listing_url))
        if obj is None:
            raise Permanent(f"listings: no business data (schema.org JSON-LD) at {listing_url[:200]}")
        return listing_from_json_ld(obj, platform=p, url=listing_url)


def _factory(ctx: Any) -> HttpxListings:
    from paralax.adapters.impl.web_fetch_httpx import MIN_INTERVAL_FLOOR_S, PoliteFetcher

    cfg = ctx.config or {}
    return HttpxListings(
        PoliteFetcher(min_interval_s=float(cfg.get("min_interval_s", MIN_INTERVAL_FLOOR_S)), clock=ctx.clock)
    )


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("listings", "httpx", _factory)
