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
