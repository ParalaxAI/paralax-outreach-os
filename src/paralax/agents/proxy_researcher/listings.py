"""The real, specific public listing a mystery-shop enquiry asks about (owner decision, 10 Nov 2026).

An enquiry names one thing the company itself advertises: a car by year, make and model from its listing page,
a flat by building and area, or a service by the name on its own site. If nothing specific is found, the
enquiry is skipped and the reason recorded; the old generic fill ("the car you have listed") is never sent.

Pages are read with GET through the ``web_fetch`` adapter (read-only, robots.txt respected), on the company's
own website only, at the moment the enquiry would go out, so the listing is current.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

from paralax.adapters.capabilities.web_fetch import html_to_text

KINDS = ("car", "flat", "service")

DEFAULT_PATHS: dict[str, list[str]] = {
    "car": ["/used-cars", "/inventory", "/cars", "/stock", "/showroom", "/"],
    "flat": ["/properties", "/rent", "/for-rent", "/listings", "/"],
    "service": ["/services", "/our-services", "/treatments", "/what-we-do", "/"],
}

# text that only gestures at "something you advertise": never a specific listing
GENERIC = re.compile(
    r"\byou(?:'ve|\s+have)?\s+(?:listed|advertised|posted)\b|\bon your (?:website|site|page|profile)\b"
    r"|\byour (?:listing|ad|advert|post|website)\b|\{\w+\}"
    r"|^\s*(?:the |a |an )?(?:car|vehicle|flat|apartment|unit|property|service|listing|product|item|"
    r"general check-?up)\s*$",
    re.I,
)

MAKES = (
    "Toyota", "Nissan", "Lexus", "Mercedes-Benz", "Mercedes", "BMW", "Audi", "Porsche", "Land Rover",
    "Range Rover", "Jeep", "Dodge", "Chevrolet", "GMC", "Ford", "Cadillac", "Lincoln", "Honda", "Hyundai",
    "Kia", "Mitsubishi", "Mazda", "Volkswagen", "Infiniti", "Bentley", "Rolls-Royce", "Ferrari",
    "Lamborghini", "Maserati", "Jaguar", "Volvo", "Peugeot", "Renault", "Suzuki", "Tesla", "MG", "Chery",
    "Geely", "Haval", "Changan", "Genesis", "Mini", "Subaru", "Aston Martin", "McLaren", "Jetour", "Isuzu",
)  # fmt: skip
_MAKE = "|".join(re.escape(m) for m in sorted(MAKES, key=len, reverse=True))
_MODEL_TOKEN = r"[A-Z0-9][A-Za-z0-9-]*"  # noqa: S105 - a regex, not a secret
_NOT_MODEL = {
    "aed", "dhs", "km", "kms", "price", "for", "sale", "used", "mileage", "year", "model", "only", "new",
    "gcc", "specs", "full", "option", "options", "with", "and", "in", "at", "from", "warranty",
}  # fmt: skip
YEAR = r"(?:19[89]\d|20[0-3]\d)"
CAR_YM = re.compile(rf"\b({YEAR})\s+({_MAKE})\s+((?:{_MODEL_TOKEN}\s*){{1,3}})", re.I)
CAR_MY = re.compile(rf"\b({_MAKE})\s+((?:{_MODEL_TOKEN}\s+){{1,3}}?)\(?({YEAR})\)?\b", re.I)

_PLACE = r"[A-Z][\w'&.-]*(?:\s+(?:[A-Z0-9][\w'&.-]*|of|al|Al))*"
FLAT = re.compile(
    rf"\b(studio|(\d)\s*-?\s*(?:br|bhk|bed(?:room)?s?)\b)[^\n]{{0,40}}?\b(?:in|at)\s+({_PLACE}(?:,\s*{_PLACE})?)",
    re.I,
)

NAV_WORDS = {
    "home", "about", "about us", "contact", "contact us", "services", "our services", "book", "book now",
    "blog", "news", "careers", "login", "log in", "sign in", "menu", "faq", "faqs", "gallery", "team",
    "our team", "privacy policy", "terms", "read more", "learn more", "call us", "get in touch",
    "enquire now",    "whatsapp", "english", "arabic", "search", "cart", "shop",
}  # fmt: skip


@dataclass
class Listing:
    text: str  # what the enquiry names, e.g. "2021 Toyota Land Cruiser"
    kind: str  # car | flat | service
    source_url: str
    observed_at: datetime
    page_sha256: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "kind": self.kind,
            "source_url": self.source_url,
            "observed_at": self.observed_at.isoformat(),
            "page_sha256": self.page_sha256,
        }


@dataclass
class ListingSearch:
    listing: Listing | None
    reason: str = ""  # why none was found (recorded when the enquiry is skipped)
    pages_checked: list[str] = field(default_factory=list)


def is_generic(text: str) -> bool:
    """True for a fill that does not name one specific thing (or still has a ``{placeholder}``)."""
    t = " ".join(str(text or "").split())
    return not t or bool(GENERIC.search(t)) or len(t) < 3


def _clean_model(tokens: str) -> str:
    out = []
    for tok in tokens.split():
        if tok.lower().strip("-") in _NOT_MODEL or re.fullmatch(r"\d{1,3}(?:,\d{3})+|\d{5,}", tok):
            break
        out.append(tok)
    return " ".join(out)


def find_car(text: str) -> str | None:
    """'2021 Toyota Land Cruiser' from a listing line ('2021 Toyota Land Cruiser GXR - AED 189,000')."""
    for line in text.splitlines():
        m = CAR_YM.search(line)
        if m:
            model = _clean_model(m.group(3))
            if model:
                return f"{m.group(1)} {_canon_make(m.group(2))} {model}"
        m = CAR_MY.search(line)
        if m:
            model = _clean_model(m.group(2))
            if model:
                return f"{m.group(3)} {_canon_make(m.group(1))} {model}"
    return None


def _canon_make(raw: str) -> str:
    return next((m for m in MAKES if m.lower() == raw.lower()), raw)


def find_flat(text: str) -> str | None:
    """'1-bedroom flat in Marina Gate, Dubai Marina' from
    'Spacious 1 BR apartment in Marina Gate, Dubai Marina'."""
    for line in text.splitlines():
        m = FLAT.search(line)
        if not m:
            continue
        place = re.split(r"\s+(?:for|with|from|near|AED|-)\s", m.group(3))[0].strip(" ,.-")
        if not place or place.lower() in ("dubai", "uae", "the uae"):
            continue
        size = "studio flat" if m.group(1).lower().startswith("studio") else f"{m.group(2)}-bedroom flat"
        return f"{size} in {place}"
    return None


def find_service(text: str, prefer: Sequence[str] = ()) -> str | None:
    """A service the company names on its own services page: a short title-like line, never navigation."""
    cands: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split()).strip(" -•|·")
        words = line.split()
        if not 1 <= len(words) <= 6 or not line[:1].isupper():
            continue
        if line.lower() in NAV_WORDS or re.search(r"[?:!@©|]|\d{3,}|https?://|www\.", line):
            continue
        cands.append(line)
    for p in prefer:
        hit = next((c for c in cands if p.lower() in c.lower()), None)
        if hit:
            return hit
    return cands[0] if cands else None


def _same_site(url: str, website: str) -> bool:
    a, b = urlsplit(url).hostname or "", urlsplit(website).hostname or ""
    return bool(a) and a.removeprefix("www.") == b.removeprefix("www.")


def search(
    fetcher: Any,
    website: str,
    kind: str,
    *,
    now: datetime,
    paths: Sequence[str] | None = None,
    prefer: Sequence[str] = (),
) -> ListingSearch:
    """Find one specific listing of ``kind`` on the company's own site (first page with a match wins)."""
    if kind not in KINDS:
        return ListingSearch(None, f"no listing search for kind {kind!r}")
    if not website or not website.startswith(("http://", "https://")):
        return ListingSearch(None, "the company has no website to find a specific listing on")
    if fetcher is None:
        return ListingSearch(None, "no web_fetch adapter to read the company's listing pages")
    checked: list[str] = []
    base = website.rstrip("/") + "/"
    for path in paths or DEFAULT_PATHS[kind]:
        url = urljoin(base, path.lstrip("/"))
        if not _same_site(url, website):
            continue
        try:
            page = fetcher.fetch(url)
        except Exception:  # noqa: BLE001 - robots.txt or network: try the next page
            checked.append(url)
            continue
        checked.append(url)
        if page.status != 200:
            continue
        text = page.text or html_to_text(page.html)
        if kind == "car":
            found = find_car(text)
        elif kind == "flat":
            found = find_flat(text)
        else:
            found = find_service(text, prefer) if path not in ("/", "") else None
        if found and not is_generic(found):
            return ListingSearch(
                Listing(found, kind, page.final_url or url, page.fetched_at or now, page.sha256), "", checked
            )
    what = {
        "car": "car (year, make and model)",
        "flat": "flat (building and area)",
        "service": "named service",
    }
    return ListingSearch(None, f"no specific {what[kind]} found on the company's own pages", checked)


def given_listing(fill: Mapping[str, Any], *, now: datetime) -> Listing | None:
    """A listing the planner or owner supplied in ``params.fill``: used only with its public source URL and
    only when it is specific."""
    text = str(fill.get("listing") or "").strip()
    src = str(fill.get("listing_source_url") or "").strip()
    if not text or not src.startswith(("http://", "https://")) or is_generic(text):
        return None
    kind = str(fill.get("listing_kind") or "")
    return Listing(text, kind if kind in KINDS else "", src, now)
