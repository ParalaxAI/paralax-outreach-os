"""WhatsApp "is this number live?" check (capability ``whatsapp_check``). READ ONLY.

The Contact Finder asks one question per number: does a WhatsApp account exist for it (Contact Finder
CF-022)? The answer is a profile (live, with the profile name and whether it is a business account) or
"not on WhatsApp"; anything else (an error, a timeout, a 429, an empty or undocumented answer) is
``live=None``, which the agent treats as NOT verified (``wa_lookup_error``, fail closed).

Locked rules every implementation must keep:
- never start a chat, send a message or "ping" a number to test it (CF-022);
- never return or store a profile photo (CF-024): there is no photo field here on purpose;
- look numbers up slowly (CF-026; owner decision 10 Nov 2026): from a checker account (check-only first),
  with random 20-60 s gaps and <= 50 checks per checker per day, and never twice for the same number within
  the cache period. ``orchestrator.whatsapp_checks.PacedWhatsAppChecker`` enforces this; the registry wraps
  every implementation in it whenever a database session is available.

Implementations: ``fake`` (tests, demo) and ``waha`` (the real one: the WAHA adapter's ``check_number`` for
the chosen checker account; ``AdapterNotConfigured`` until that adapter exists).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel


class WhatsAppCheck(BaseModel):
    number: str  # E.164
    live: bool | None  # True: a WhatsApp account exists; False: definitely none; None: could not tell
    name: str = ""  # the profile's display name, as the platform returns it
    is_business: bool = False
    provider: str = ""
    error: str = ""  # a short error class when live is None (never raw provider text with secrets)
    checked_at: datetime
    cached: bool = False  # True when the answer came from the cache (no lookup was made)
    account_id: str = ""  # the checker account that made the lookup


@runtime_checkable
class WhatsAppChecker(Protocol):
    name: str

    def check(self, number_e164: str, *, account: Any = None) -> WhatsAppCheck: ...


def is_live(result: WhatsAppCheck | None) -> bool:
    """Strict: True only for an explicit live answer."""
    return result is not None and result.live is True
