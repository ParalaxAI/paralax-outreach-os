"""Web fetch capability: read public company web pages politely, then pull out contacts and links.

Fetchers never log in and never submit forms. ``extract_contacts`` / ``extract_links`` work on any ``Page``.
WhatsApp numbers found as wa.me / api.whatsapp.com links on a company's own site are flagged
``publicly_listed=True`` (the WhatsApp first-touch rule needs a publicly listed business number).
"""

from __future__ import annotations

import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Protocol, runtime_checkable
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import phonenumbers
from pydantic import BaseModel, Field

from paralax.domain.normalize import normalize_domain, normalize_email, normalize_phone
from paralax.orchestrator.errors import Permanent

USER_AGENT = "ParalaxResearchBot/0.1 (+contact via website)"
ROBOTS_AGENT = "ParalaxResearchBot"


class RobotsDisallowed(Permanent):
    """robots.txt forbids this URL for our user agent."""


class Page(BaseModel):
    url: str
    status: int
    final_url: str
    html: str = ""
    text: str = ""
    fetched_at: datetime
    sha256: str = ""
    content_type: str = ""
    truncated: bool = False


@runtime_checkable
class WebFetcher(Protocol):
    def fetch(self, url: str) -> Page:
        """GET one page. Raises RobotsDisallowed (Permanent) when robots.txt forbids it."""
        ...


class Link(BaseModel):
    url: str
    text: str = ""
    internal: bool = False
    rel: str = ""


class WhatsAppNumber(BaseModel):
    number: str  # E.164
    source_url: str
    publicly_listed: bool = True


class Contacts(BaseModel):
    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)  # E.164
    whatsapp: list[WhatsAppNumber] = Field(default_factory=list)
    has_contact_form: bool = False
    has_booking: bool = False
    booking_providers: list[str] = Field(default_factory=list)
    live_chat: list[str] = Field(default_factory=list)  # widget names, e.g. ["intercom"]
    source_url: str = ""


# ---------------------------------------------------------------- HTML parsing (stdlib only)


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str, str]] = []  # (href, text, rel)
        self.scripts: list[str] = []  # src values and inline script bodies
        self.iframes: list[str] = []
        self.forms: list[dict[str, object]] = []
        self.cfemails: list[str] = []
        self.text_parts: list[str] = []
        self._a: list[object] | None = None
        self._skip = 0
        self._in_script = False
        self._form: dict[str, object] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if a.get("data-cfemail"):
            self.cfemails.append(a["data-cfemail"])
        if tag == "a":
            self._a = [a.get("href", ""), [], a.get("rel", "")]
        elif tag == "script":
            self._in_script = True
            if a.get("src"):
                self.scripts.append(a["src"])
        elif tag == "style" or tag == "noscript":
            self._skip += 1
        elif tag == "iframe" and a.get("src"):
            self.iframes.append(a["src"])
        elif tag == "form":
            self._form = {"action": a.get("action", ""), "inputs": [], "textarea": False}
        elif self._form is not None and tag in ("input", "select"):
            inputs = self._form["inputs"]
            assert isinstance(inputs, list)
            inputs.append(
                (a.get("type", "text").lower(), (a.get("name", "") + " " + a.get("id", "")).lower())
            )
        elif self._form is not None and tag == "textarea":
            self._form["textarea"] = True
        if tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "section", "footer", "header"):
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._a is not None:
            href, parts, rel = self._a
            assert isinstance(parts, list)
            self.links.append((str(href), " ".join("".join(parts).split()), str(rel)))
            self._a = None
        elif tag == "script":
            self._in_script = False
        elif tag in ("style", "noscript"):
            self._skip = max(0, self._skip - 1)
        elif tag == "form" and self._form is not None:
            self.forms.append(self._form)
            self._form = None

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.scripts.append(data)
            return
        if self._skip:
            return
        self.text_parts.append(data)
        if self._a is not None:
            parts = self._a[1]
            assert isinstance(parts, list)
            parts.append(data)


def parse_html(html: str) -> _Collector:
    c = _Collector()
    try:
        c.feed(html)
        c.close()
    except Exception:  # malformed markup: keep what was parsed  # noqa: S110
        pass
    return c


def html_to_text(html: str) -> str:
    c = parse_html(html)
    raw = "".join(c.text_parts)
    lines = [" ".join(line.split()) for line in raw.splitlines()]
    return "\n".join(line for line in lines if line)


# ---------------------------------------------------------------- links


def _abs(base: str, href: str) -> str:
    try:
        return urljoin(base, href.strip())
    except ValueError:
        return ""


def extract_links(page: Page) -> list[Link]:
    base = page.final_url or page.url
    host = normalize_domain(base)
    out: list[Link] = []
    seen: set[str] = set()
    for href, text, rel in parse_html(page.html).links:
        if not href or href.startswith(("javascript:", "#")):
            continue
        url = _abs(base, href)
        if not url or url in seen:
            continue
        seen.add(url)
        scheme = urlsplit(url).scheme
        internal = scheme in ("http", "https") and normalize_domain(url) == host
        out.append(Link(url=url, text=text, internal=internal, rel=rel))
    return out


# ---------------------------------------------------------------- contacts

_EMAIL = re.compile(r"(?<![\w.+-])[a-z0-9][a-z0-9._%+-]{0,63}@[a-z0-9.-]+\.[a-z]{2,24}(?![\w-])", re.I)
_ASSET_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")
_EMAIL_JUNK_DOMAINS = {"example.com", "example.org", "domain.com", "email.com", "sentry.io", "wixpress.com"}

_WA_PATTERNS = (
    re.compile(r"^https?://(?:www\.)?wa\.me/(\+?\d{6,15})", re.I),
    re.compile(r"^https?://(?:api|web)\.whatsapp\.com/send/?\?(.*)$", re.I),
    re.compile(r"^whatsapp://send/?\?(.*)$", re.I),
)

LIVE_CHAT_SIGNATURES: dict[str, tuple[str, ...]] = {
    "intercom": ("widget.intercom.io", "js.intercomcdn.com", "intercomsettings"),
    "drift": ("js.driftt.com", "drift.load("),
    "zendesk": ("static.zdassets.com/ekr/snippet.js", "zopim"),
    "tawk": ("embed.tawk.to",),
    "crisp": ("client.crisp.chat",),
    "livechat": ("cdn.livechatinc.com", "__lc.license"),
    "hubspot": ("js.usemessages.com", "js.hs-scripts.com"),
    "freshchat": ("wchat.freshchat.com", "freshchat.com/js"),
    "tidio": ("code.tidio.co",),
    "olark": ("static.olark.com",),
    "jivochat": ("code.jivosite.com", "code.jivo.ru"),
    "smartsupp": ("smartsuppchat.com",),
    "whatsapp_widget": ("getbutton.io", "elfsight.com/whatsapp", "wati.io", "widget.interakt"),
}

BOOKING_SIGNATURES: dict[str, tuple[str, ...]] = {
    "calendly": ("calendly.com",),
    "cal_com": ("cal.com/",),
    "acuity": ("acuityscheduling.com",),
    "setmore": ("setmore.com",),
    "simplybook": ("simplybook.me", "simplybook.it"),
    "fresha": ("fresha.com",),
    "booksy": ("booksy.com",),
    "hubspot_meetings": ("meetings.hubspot.com",),
    "google_calendar": ("calendar.google.com/calendar/appointments", "calendar.app.google"),
    "zoho_bookings": ("zohobookings",),
    "opentable": ("opentable.com",),
}
_BOOKING_WORDS = re.compile(
    r"\b(book (?:now|online|an appointment|a test drive|a service)|schedule a (?:call|visit))\b", re.I
)


def _decode_cfemail(hexstr: str) -> str:
    try:
        data = bytes.fromhex(hexstr)
        key = data[0]
        return bytes(b ^ key for b in data[1:]).decode("utf-8", "ignore")
    except (ValueError, IndexError):
        return ""


def _clean_email(raw: str) -> str:
    e = normalize_email(unquote(raw).split("?", 1)[0])
    if "@" not in e or e.endswith(_ASSET_EXT):
        return ""
    if not _EMAIL.fullmatch(e):
        return ""
    if e.rsplit("@", 1)[1] in _EMAIL_JUNK_DOMAINS:
        return ""
    return e


def _wa_number(url: str, region: str) -> str | None:
    for pat in _WA_PATTERNS:
        m = pat.match(url.strip())
        if not m:
            continue
        val = m.group(1)
        if "=" in val or "&" in val:
            val = (parse_qs(val).get("phone") or [""])[0]
        digits = re.sub(r"\D", "", val)
        if not digits:
            return None
        return normalize_phone("+" + digits, region)
    return None


def _uniq(xs: list[str]) -> list[str]:
    return list(dict.fromkeys(x for x in xs if x))


def extract_contacts(page: Page, *, default_region: str = "AE") -> Contacts:
    base = page.final_url or page.url
    c = parse_html(page.html)
    text = page.text or html_to_text(page.html)
    emails: list[str] = []
    phones: list[str] = []
    wa: list[str] = []
    booking: list[str] = []

    for href, _t, _r in c.links:
        h = href.strip()
        low = h.lower()
        if low.startswith("mailto:"):
            emails.append(_clean_email(h[7:]))
        elif low.startswith("tel:"):
            phones.append(normalize_phone(unquote(h[4:]), default_region) or "")
        else:
            num = _wa_number(_abs(base, h) if not low.startswith("whatsapp:") else h, default_region)
            if num:
                wa.append(num)
        for name, sigs in BOOKING_SIGNATURES.items():
            if any(s in low for s in sigs):
                booking.append(name)

    emails += [_clean_email(m.group(0)) for m in _EMAIL.finditer(text)]
    emails += [_clean_email(_decode_cfemail(h)) for h in c.cfemails]
    try:
        for m in phonenumbers.PhoneNumberMatcher(text, default_region, leniency=phonenumbers.Leniency.VALID):
            phones.append(phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.E164))
    except Exception:  # matcher is defensive on odd input; ignore  # noqa: S110
        pass

    blob = "\n".join(c.scripts + c.iframes).lower()
    live_chat = [name for name, sigs in LIVE_CHAT_SIGNATURES.items() if any(s in blob for s in sigs)]
    for name, sigs in BOOKING_SIGNATURES.items():
        if any(s in blob for s in sigs):
            booking.append(name)

    has_form = False
    date_form = False
    for f in c.forms:
        inputs = f["inputs"]
        assert isinstance(inputs, list)
        types = {t for t, _ in inputs}
        names = " ".join(n for _, n in inputs)
        if types <= {"search", "hidden", "submit"} and not f["textarea"]:
            continue  # a search box, not a contact form
        if "password" in types:
            continue  # a login form
        if (
            f["textarea"]
            or "email" in types
            or "tel" in types
            or any(w in names for w in ("message", "enquiry", "inquiry", "email", "phone"))
        ):
            has_form = True
        if types & {"date", "datetime-local", "time"} or any(
            w in names for w in ("date", "appointment", "slot")
        ):
            date_form = True
    has_booking = bool(booking) or date_form or bool(_BOOKING_WORDS.search(text) and has_form)

    return Contacts(
        emails=_uniq(emails),
        phones=_uniq(phones),
        whatsapp=[WhatsAppNumber(number=n, source_url=base) for n in _uniq(wa)],
        has_contact_form=has_form,
        has_booking=has_booking,
        booking_providers=_uniq(booking),
        live_chat=live_chat,
        source_url=base,
    )
