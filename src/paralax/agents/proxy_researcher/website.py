"""Website check (PR-039) and the read-only booking-flow check (PR-041).

Read-only by construction: pages are fetched with GET through the ``web_fetch`` adapter (which never logs in
and never submits forms). Nothing here fills a field, clicks submit or holds a slot. "Absent" means "not
found on the pages checked", and the pages checked are listed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Any
from urllib.parse import urljoin, urlsplit

from paralax.adapters.capabilities.web_fetch import (
    BOOKING_SIGNATURES,
    LIVE_CHAT_SIGNATURES,
    Page,
    extract_contacts,
    parse_html,
)

PRESENCE_METRICS = (
    "whatsapp_click_to_chat",
    "live_chat_widget",
    "contact_form",
    "phone_shown",
    "online_booking",
)
METRIC_PLAIN = {
    "whatsapp_click_to_chat": "a WhatsApp click-to-chat link",
    "live_chat_widget": "a live-chat widget",
    "contact_form": "a contact form with a message field",
    "phone_shown": "a phone number",
    "online_booking": "an online booking widget or booking page",
}


@dataclass
class PageCheck:
    url: str
    path: str
    status: int
    html: str
    sha256: str
    fetched_at: datetime
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status == 200 and not self.error


@dataclass
class Presence:
    metric: str
    value: str  # present | absent | unknown
    evidence: list[str] = field(default_factory=list)
    pages_checked: list[str] = field(default_factory=list)
    found_on: str = ""


_LD_JSON = re.compile(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)


def _walk(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def site_rating(html: str) -> tuple[float, int] | None:
    """A rating the company's own page publishes as structured data (schema.org ``aggregateRating``):
    (stars, number of reviews), or None. Only what the page states; nothing is estimated."""
    import json

    for block in _LD_JSON.findall(html or ""):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for node in _walk(data):
            agg = node.get("aggregateRating")
            if not isinstance(agg, dict):
                continue
            try:
                stars = float(agg.get("ratingValue"))
                count = int(float(agg.get("reviewCount") or agg.get("ratingCount") or 0))
            except (TypeError, ValueError):
                continue
            if 0 < stars <= 5 and count > 0:
                return stars, count
    return None


def page_urls(website: str, paths: Sequence[str]) -> list[tuple[str, str]]:
    base = website.strip()
    if not base:
        return []
    if not base.startswith(("http://", "https://")):
        base = "https://" + base
    root = f"{urlsplit(base).scheme}://{urlsplit(base).netloc}/"
    out = []
    for p in paths:
        url = urljoin(root, p.lstrip("/")) if p != "/" else root
        out.append((url, p))
    return out


def fetch_pages(fetcher: Any, website: str, paths: Sequence[str], *, now: datetime) -> list[PageCheck]:
    import hashlib

    out: list[PageCheck] = []
    for url, path in page_urls(website, paths):
        try:
            page: Page = fetcher.fetch(url)
        except Exception as exc:  # noqa: BLE001 - robots / network / 4xx: that page is "unknown", not absent
            out.append(PageCheck(url, path, 0, "", "", now, error=f"{type(exc).__name__}: {exc}"[:200]))
            continue
        sha = page.sha256 or hashlib.sha256(page.html.encode()).hexdigest()
        out.append(PageCheck(url, path, page.status, page.html, sha, page.fetched_at or now))
    return out


def _lower_list(xs: Sequence[Any]) -> list[str]:
    return [str(x).lower() for x in xs or []]


def sig_in(sig: str, url: str) -> bool:
    """A domain-like signature must start at a host / path boundary ("cal.com" must not match
    "medical.com")."""
    low = url.lower()
    if "." in sig:
        return re.search(r"(?:^|[/.@])" + re.escape(sig), low) is not None
    return sig in low


def check_presence(pages: Sequence[PageCheck], cfg: Mapping[str, Any]) -> list[Presence]:
    ok = [p for p in pages if p.ok]
    checked = [p.path for p in ok]
    if not ok:
        return [Presence(m, "unknown", pages_checked=[]) for m in PRESENCE_METRICS]
    wa_patterns = _lower_list(cfg.get("whatsapp_link_patterns") or ["wa.me/", "api.whatsapp.com/send"])
    chat_sigs = _lower_list(cfg.get("live_chat_signatures") or [])
    chat_sigs += [s for sigs in LIVE_CHAT_SIGNATURES.values() for s in sigs if "." in s]
    book_sigs = _lower_list(cfg.get("booking_signatures") or [])
    book_sigs += [s for sigs in BOOKING_SIGNATURES.values() for s in sigs]
    found: dict[str, Presence] = {m: Presence(m, "absent", pages_checked=checked) for m in PRESENCE_METRICS}

    def mark(metric: str, page: PageCheck, ev: str) -> None:
        p = found[metric]
        if p.value != "present":
            p.value, p.found_on = "present", page.path
        if len(p.evidence) < 3:
            p.evidence.append(f"{ev} on {page.path}")

    for page in ok:
        c = parse_html(page.html)
        hrefs = [h for h, _t, _r in c.links]
        srcs = [s for s in c.scripts if len(s) < 500] + list(c.iframes)
        for h in hrefs:
            low = h.lower()
            if any(p in low for p in wa_patterns) or low.startswith("whatsapp://send"):
                mark("whatsapp_click_to_chat", page, f"href {h}")
            if low.startswith("tel:"):
                mark("phone_shown", page, f"href {h}")
            if any(sig_in(s, low) for s in book_sigs):
                mark("online_booking", page, f"href {h}")
        for s in srcs:
            low = s.lower()
            sig = next((x for x in chat_sigs if sig_in(x, low)), None)
            if sig:
                mark("live_chat_widget", page, f"script/iframe src {s[:200]}")
            bsig = next((x for x in book_sigs if sig_in(x, low)), None)
            if bsig:
                mark("online_booking", page, f"script/iframe src {s[:200]}")
        contacts = extract_contacts(
            Page(
                url=page.url,
                status=page.status,
                final_url=page.url,
                html=page.html,
                fetched_at=page.fetched_at,
            )
        )
        if contacts.has_contact_form:
            mark("contact_form", page, "form with a message / email field")
        if contacts.phones and found["phone_shown"].value != "present":
            mark("phone_shown", page, f"text {contacts.phones[0]}")
    return [found[m] for m in PRESENCE_METRICS]


def booking_links(pages: Sequence[PageCheck], cfg: Mapping[str, Any]) -> list[str]:
    book_sigs = _lower_list(cfg.get("booking_signatures") or [])
    book_sigs += [s for sigs in BOOKING_SIGNATURES.values() for s in sigs]
    out: list[str] = []
    for page in pages:
        if not page.ok:
            continue
        c = parse_html(page.html)
        for h in [h for h, _t, _r in c.links] + list(c.iframes):
            if any(sig_in(s, h) for s in book_sigs) and h.startswith(("http", "/")):
                url = urljoin(page.url, h)
                if url not in out:
                    out.append(url)
    return out


_SLOT_ATTR = re.compile(
    r"""(?:datetime|data-(?:date|slot|start|time|datetime|available))\s*=\s*["']"""
    r"""(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?)["']""",
    re.I,
)


def earliest_slot(html: str, *, now: datetime, tz: tzinfo) -> datetime | None:
    """The earliest future slot the page shows publicly (``<time datetime>``, ``data-slot`` ... attributes).
    None when availability is not shown without interaction."""
    best: datetime | None = None
    for m in _SLOT_ATTR.finditer(html or ""):
        raw = m.group(1).replace(" ", "T")
        try:
            d = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=tz)
        if d >= now and (best is None or d < best):
            best = d
    return best


def days_until(slot: datetime, captured: datetime, tz: tzinfo) -> int:
    """PR-041: calendar days from capture to the slot, in the company's time zone."""
    return (slot.astimezone(tz).date() - captured.astimezone(tz).date()).days


def utc(d: datetime) -> datetime:
    return d.astimezone(UTC)
