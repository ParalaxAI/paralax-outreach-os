"""Pure Contact Finder rules: sources, phone types, email status mapping, pattern candidates, regimes.

Every value comes from ``defaults.yaml`` (passed in as ``EffectiveDefaults``) or from the locked domain code
(``domain.contacts``, ``domain.normalize``, the verifier adapters' status maps), so the eval, the live path
and the send gates agree.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

import phonenumbers

from paralax.domain.normalize import normalize_domain, normalize_phone

# Our source types (test set + playbook) -> the keys ``domain.contacts.TIED_SOURCES`` knows (decision D4).
TIED_KIND = {
    "person_published": "person_published",
    "company_website": "company_website",
    "google_listing": "google_listing",
    "google_business_listing": "google_listing",
    "public_listing": "listing_site",
    "marketplace_listing": "marketplace",
    "linkedin": "linkedin",
    "vendor": "vendor",
}
COMPANY_PUBLISHED = frozenset(
    {"company_website", "google_listing", "google_business_listing", "public_listing"}
)
SUBJECT_PUBLISHED = frozenset({"person_published", *COMPANY_PUBLISHED, "linkedin"})
LISTING_HOSTS = (
    "dubicars.com",
    "dubizzle.com",
    "yallamotor.com",
    "bayut.com",
    "propertyfinder.ae",
    "drivearabia.com",
    "zocdoc.com",
    "okadoc.com",
    "yellowpages.ae",
    "connect.ae",
)
DISPOSABLE_DOMAINS = frozenset(
    {
        "mailinator.com",
        "guerrillamail.com",
        "10minutemail.com",
        "tempmail.com",
        "temp-mail.org",
        "yopmail.com",
        "trashmail.com",
        "sharklasers.com",
        "getnada.com",
        "dispostable.com",
        "tempmail.example",
    }
)


def as_dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=UTC)
    if isinstance(v, str) and v.strip():
        try:
            d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    return None


def as_date(v: Any) -> date | None:
    d = as_dt(v)
    return d.date() if d else None


# ------------------------------------------------------------------------------------------- sources


@dataclass(frozen=True)
class Source:
    type: str
    url: str = ""
    vendor: str = ""
    request_id: str = ""
    pattern: str = ""

    @property
    def present(self) -> bool:
        return bool(self.type.strip()) and bool(self.url or self.vendor or self.pattern or self.type)

    def label(self) -> str:
        """The stored ``ContactPoint.source`` string (CF-004/CF-044): a URL, vendor + request id, or the
        pattern."""
        if self.type == "vendor":
            return ":".join(x for x in ("vendor", self.vendor, self.request_id) if x)
        if self.type == "pattern_guess":
            return f"pattern_guess:{self.pattern}" if self.pattern else "pattern_guess"
        if self.url:
            return self.url
        return self.type

    @classmethod
    def from_mapping(cls, d: Any) -> Source:
        if isinstance(d, str):
            return classify_source_string(d, company_domain="")
        d = d if isinstance(d, Mapping) else {}
        return cls(
            type=str(d.get("type") or ""),
            url=str(d.get("url") or ""),
            vendor=str(d.get("vendor") or ""),
            request_id=str(d.get("request_id") or ""),
            pattern=str(d.get("pattern") or ""),
        )


def classify_source_string(src: str, *, company_domain: str, listing_hosts: Sequence[str] = ()) -> Source:
    """A stored source string (URL or ``vendor:...``) -> a typed Source. Unknown -> type ``unknown``
    (never tied, so never verified on WhatsApp)."""
    s = (src or "").strip()
    if not s:
        return Source(type="")
    low = s.lower()
    for kind in ("vendor", "pattern_guess", "person_published"):
        if low.startswith(kind + ":"):
            parts = s.split(":")
            if kind == "vendor":
                return Source(
                    type="vendor", vendor=parts[1] if len(parts) > 1 else "", request_id=":".join(parts[2:])
                )
            if kind == "pattern_guess":
                return Source(type="pattern_guess", pattern=":".join(parts[1:]))
            return Source(type="person_published", url=":".join(parts[1:]))
    try:
        host = (urlsplit(s if "://" in s else "http://" + s).hostname or "").lower()
    except ValueError:
        host = ""
    host = host[4:] if host.startswith("www.") else host
    if not host:
        return Source(type="unknown", url=s)
    dom = normalize_domain(company_domain)
    if dom and (host == dom or host.endswith("." + dom)):
        return Source(type="company_website", url=s)
    if ("google." in host and ("/maps" in low or "place_id" in low or "cid=" in low)) or host in (
        "maps.google.com",
        "goo.gl",
        "maps.app.goo.gl",
    ):
        return Source(type="google_listing", url=s)
    if any(host == h or host.endswith("." + h) for h in (*LISTING_HOSTS, *listing_hosts)):
        return Source(type="public_listing", url=s)
    if host.endswith("linkedin.com"):
        return Source(type="linkedin", url=s)
    if host in ("wa.me", "api.whatsapp.com"):
        return Source(type="unknown", url=s)  # a bare link proves nothing about whose number it is
    return Source(type="unknown", url=s)


# ------------------------------------------------------------------------------------------- phones


@dataclass(frozen=True)
class PhoneInfo:
    e164: str  # "" when the number is not valid (CF-019: dropped, never stored)
    kind: str  # mobile | fixed | toll_free | shared_cost | other | invalid
    whatsapp_candidate: bool


def classify_phone(value: str, d: Any) -> PhoneInfo:
    """CF-019 (E.164 or dropped) and CF-020 (only mobiles can be WhatsApp)."""
    uae = d.get("phone.uae") or {}
    e164 = normalize_phone(value) or ""
    digits = re.sub(r"\D", "", value or "")
    national = digits[3:] if digits.startswith("971") else digits.lstrip("0")
    if not e164:
        if national.startswith(str(uae.get("shared_cost_prefix") or "600")):
            return PhoneInfo("", "shared_cost", False)
        if national.startswith(str(uae.get("toll_free_prefix") or "800")):
            return PhoneInfo("", "toll_free", False)
        return PhoneInfo("", "invalid", False)
    t = phonenumbers.number_type(phonenumbers.parse(e164, None))
    pnt = phonenumbers.PhoneNumberType
    kind = {
        pnt.MOBILE: "mobile",
        pnt.FIXED_LINE_OR_MOBILE: "fixed_or_mobile",
        pnt.FIXED_LINE: "fixed",
        pnt.TOLL_FREE: "toll_free",
        pnt.SHARED_COST: "shared_cost",
    }.get(t, "other")
    allowed = {str(x).upper() for x in d.get("phone.whatsapp_candidate_types") or ["MOBILE"]}
    candidate = (kind == "mobile" and "MOBILE" in allowed) or (
        kind == "fixed_or_mobile" and "FIXED_LINE_OR_MOBILE" in allowed
    )
    if e164.startswith("+971"):  # UAE: mobiles are +971 5X with 9 national digits (CF-020)
        nat = e164[4:]
        prefixes = [str(p) for p in uae.get("mobile_prefixes_after_971") or []]
        if prefixes:
            candidate = (
                candidate
                and any(nat.startswith(p) for p in prefixes)
                and len(nat) == int(uae.get("mobile_national_digits") or 9)
            )
    return PhoneInfo(e164, kind, candidate)


# ------------------------------------------------------------------------------------------- email


def map_verifier(provider: str, status: str, sub_status: str = "") -> str:
    """A provider's raw answer -> our capability status (the adapters' own maps; CF-008)."""
    from paralax.adapters.impl.email_verifier_zerobounce import map_status as zb_map

    p, s = (provider or "").lower(), (status or "").lower().strip()
    if p == "zerobounce":
        return zb_map(s, sub_status)
    s = {"catchall": "catch_all", "catch-all": "catch_all", "accept_all": "catch_all"}.get(s, s)
    if s in ("valid", "invalid", "catch_all", "unknown", "disposable", "role"):
        return s
    return "invalid" if s in ("spamtrap", "abuse", "do_not_mail") else "unknown"


def is_disposable(email: str) -> bool:
    dom = (email or "").rsplit("@", 1)[-1].lower()
    parts = dom.split(".")
    return any(".".join(parts[i:]) in DISPOSABLE_DOMAINS for i in range(len(parts) - 1))


def is_free_mail(email: str, d: Any) -> bool:
    dom = (email or "").rsplit("@", 1)[-1].lower()
    return dom in {str(x).lower() for x in d.get("email.free_mail_domains") or []}


PATTERNS = ("first", "first.last", "flast", "firstlast", "last", "first_last", "firstl", "last.first")


def apply_pattern(pattern: str, first: str, last: str) -> str | None:
    f, sur = first.lower(), last.lower()
    if not f or (not sur and pattern != "first"):
        return None
    return {
        "first": f,
        "first.last": f"{f}.{sur}",
        "flast": f"{f[0]}{sur}",
        "firstlast": f"{f}{sur}",
        "last": sur,
        "first_last": f"{f}_{sur}",
        "firstl": f"{f}{sur[0]}" if sur else None,
        "last.first": f"{sur}.{f}",
    }.get(pattern)


def detect_pattern(local: str, full_name: str) -> str | None:
    parts = [p for p in re.split(r"[\s\-]+", (full_name or "").lower()) if p]
    if len(parts) < 2:
        return None
    first, last = parts[0], parts[-1]
    for p in PATTERNS:
        if apply_pattern(p, first, last) == local.lower():
            return p
    return None


def infer_known_pattern(known: Sequence[str]) -> str | None:
    """CF-013: two or more verified colleagues sharing one pattern (names read from ``first.last``-style
    locals: the pattern of a two-part local is recognisable without the colleague's name)."""
    seen: dict[str, int] = {}
    for e in known:
        local = e.split("@", 1)[0].lower()
        if "." in local and len(local.split(".")) == 2:
            pat = "first.last"
        elif "_" in local:
            pat = "first_last"
        else:
            continue
        seen[pat] = seen.get(pat, 0) + 1
    best = max(seen.items(), key=lambda kv: kv[1], default=(None, 0))
    return best[0] if best[1] >= 2 else None


def name_parts(full_name: str, public_slug: str = "") -> tuple[str, str]:
    """(first, last) for local parts: the person's own public spelling first (CF-014)."""
    from paralax.agents.contact_finder.names import name_key

    if public_slug:
        toks = [t for t in re.split(r"[-_.\s]+", public_slug.lower()) if t and not t.isdigit()]
        if toks:
            return toks[0], (toks[-1] if len(toks) > 1 else "")
    raw = [t for t in re.split(r"[\s]+", re.sub(r"[^\w\s-]", " ", (full_name or "").lower())) if t]
    key = name_key(full_name)
    if len(raw) >= 2:
        first = (
            raw[0] if raw[0] not in ("dr", "mr", "mrs", "ms", "eng") else (raw[1] if len(raw) > 2 else raw[0])
        )
        last = raw[-1].replace("-", "")
        return first, last
    return (key[0] if key else ""), ""


def data_regime(licence_location: str | None, address: str = "") -> tuple[str, str]:
    """(regime, basis) for CF-041. The licence location wins; an address mentioning DIFC/ADGM is a hint."""
    loc = (licence_location or "").strip().lower()
    if loc in ("difc",):
        return "difc", "licence_location"
    if loc in ("adgm",):
        return "adgm", "licence_location"
    if loc:
        return "uae_pdpl", "licence_location"
    a = (address or "").lower()
    if "difc" in a or "dubai international financial centre" in a:
        return "difc", "address_hint"
    if "adgm" in a or "abu dhabi global market" in a or "al maryah island" in a:
        return "adgm", "address_hint"
    return "uae_pdpl", "default"
