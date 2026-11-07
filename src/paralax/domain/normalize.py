"""Normalisation of contact values (pure). Used for suppression hashing, matching and country resolution.

Every function is total: bad input returns an empty string / None rather than raising, so callers can
fail closed on the result.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat

_WS = re.compile(r"\s+")


def normalize_email(s: str | None) -> str:
    """Lower-case and strip. (No dot/plus folding: providers differ, and over-folding could merge people.)"""
    return _WS.sub("", (s or "")).strip().lower()


def email_domain(s: str | None) -> str:
    e = normalize_email(s)
    if "@" not in e:
        return ""
    return normalize_domain(e.rsplit("@", 1)[1])


def normalize_phone(s: str | None, default_region: str = "AE") -> str | None:
    """E.164 (e.g. +971501234567) or None if the number cannot be parsed or is not a valid number."""
    raw = (s or "").strip()
    if not raw:
        return None
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    try:
        num = phonenumbers.parse(raw, default_region.upper() if default_region else None)
    except NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        return None
    return phonenumbers.format_number(num, PhoneNumberFormat.E164)


def phone_region(e164: str | None) -> str | None:
    """ISO-3166 alpha-2 region of an E.164 number, e.g. '+971501234567' -> 'AE'."""
    raw = (e164 or "").strip()
    if not raw:
        return None
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    if not raw.startswith("+"):
        raw = "+" + raw
    try:
        num = phonenumbers.parse(raw, None)
    except NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        return None
    region = phonenumbers.region_code_for_number(num)
    return region if region and region != "ZZ" else None


def normalize_domain(url_or_domain: str | None) -> str:
    """'https://www.Acme.ae/contact?x=1' -> 'acme.ae'. Also accepts an email address."""
    s = (url_or_domain or "").strip().lower()
    if not s:
        return ""
    if "@" in s and "://" not in s:
        s = s.rsplit("@", 1)[1]
    if "://" not in s:
        s = "http://" + s
    try:
        host = urlsplit(s).hostname or ""
    except ValueError:
        return ""
    host = host.strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def normalize_linkedin(url: str | None) -> str:
    """Canonical 'linkedin.com/in/<handle>' (or /company/<slug>), lower-case, no query or trailing slash."""
    s = (url or "").strip()
    if not s:
        return ""
    low = s.lower()
    if "linkedin.com" not in low:
        # a bare handle
        handle = low.strip("/").split("?")[0]
        return f"linkedin.com/in/{handle}" if handle else ""
    if "://" not in low:
        low = "https://" + low
    try:
        parts = urlsplit(low)
    except ValueError:
        return ""
    path = re.sub(r"/+", "/", parts.path).rstrip("/")
    return f"linkedin.com{path}"
