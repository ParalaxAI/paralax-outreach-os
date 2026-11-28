"""Numbers Paralax must never send from (locked rule, revised build plan 10 Nov 2026).

``PARALAX_NEVER_SEND_FROM`` (comma-separated E.164, set in ``.env``) lists phone numbers that belong to
someone else, first of all the DubiCars WhatsApp number. Such a number is:
- refused when an admin tries to connect it on the Accounts page (``web/routes/waha_connect.py``), and
- blocked at the health gate (``health:never_send_from_this_number``) if an account with it exists anyway.

The environment variable wins over ``.env`` (read through ``Settings``) so a change takes effect without a
code change. Unparseable entries are ignored (logged by count only, never by value).
"""

from __future__ import annotations

import logging
import os

from paralax.domain.normalize import normalize_phone

log = logging.getLogger(__name__)

ENV_NAME = "PARALAX_NEVER_SEND_FROM"
GATE_REASON = "health:never_send_from_this_number"


def _raw() -> str:
    if ENV_NAME in os.environ:
        return os.environ[ENV_NAME]
    from paralax.core.config import get_settings

    return get_settings().paralax_never_send_from or ""


def never_send_numbers() -> frozenset[str]:
    out: set[str] = set()
    bad = 0
    for part in _raw().split(","):
        part = part.strip()
        if not part:
            continue
        e164 = normalize_phone(part)
        if e164:
            out.add(e164)
        else:
            bad += 1
    if bad:
        log.warning("%s has %d entries that are not phone numbers (ignored)", ENV_NAME, bad)
    return frozenset(out)


def is_never_send(address: str | None) -> bool:
    """True if ``address`` (any phone format) is on the never-send-from list."""
    if not address:
        return False
    e164 = normalize_phone(address)
    return bool(e164) and e164 in never_send_numbers()


# ---- email: domains that must never send cold email (CO-020) -------------------------------------------

EMAIL_ENV_NAME = "EMAIL_NEVER_SEND_DOMAINS"
EMAIL_GATE_REASON = "health:never_send_from_this_domain"


def never_send_email_domains() -> frozenset[str]:
    """The company's main domains (setting ``EMAIL_NEVER_SEND_DOMAINS``; default paralaxai.com and
    paralaxai.tech). Cold email from the main domain puts the whole company's mail at risk (CO-020)."""
    if EMAIL_ENV_NAME in os.environ:
        raw = os.environ[EMAIL_ENV_NAME]
    else:
        from paralax.core.config import get_settings

        raw = get_settings().email_never_send_domains or ""
    return frozenset(p.strip().lower().lstrip("@").rstrip(".") for p in raw.split(",") if p.strip())


def is_never_send_email(address: str | None) -> bool:
    """True if ``address`` is on, or under, a domain that must never send cold email."""
    domain = (address or "").rpartition("@")[2].strip().lower().rstrip(".")
    if not domain:
        return False
    return any(domain == d or domain.endswith(f".{d}") for d in never_send_email_domains())


# ---- test senders on the server --------------------------------------------------------------------------

TEST_PROVIDERS = frozenset({"fake", "seed"})
TEST_SENDER_REASON = "health:test_sender_on_server"


def _env() -> str:
    if "PARALAX_ENV" in os.environ:
        return os.environ["PARALAX_ENV"]
    from paralax.core.config import get_settings

    return get_settings().paralax_env or ""


def is_test_sender_on_server(provider: str | None) -> bool:
    """True for a fake or seed sending account on the production server (PARALAX_ENV=prod). Such an account
    reaches no real person (fake records the call, seed writes a file), yet the lead would still show as
    contacted, so on the server it never gets capacity and its sends are blocked (owner, 28 Nov 2026)."""
    return (provider or "") in TEST_PROVIDERS and _env() == "prod"
