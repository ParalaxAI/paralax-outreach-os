"""REAL WhatsApp live-check: asks the WhatsApp transport (WAHA, owner decision 10 Nov 2026) for one number.

It never sends anything and never chats (CF-022). It is only handed out wrapped in
``orchestrator.whatsapp_checks.PacedWhatsAppChecker`` (the registry does that), which picks the checker
account (a check-only WhatsApp account first), enforces the checker's own daily cap and random gaps, and
caches answers; this class only performs the lookup through the chosen account's WAHA session.

The WAHA adapter (``adapters/impl/waha.py``, the ``whatsapp_sender`` implementation ``waha``) exposes
``check_number(session, phone) -> bool | None``; the WAHA session is the account's ``provider_account_ref``.
When WAHA is not configured (or the method is missing) this raises ``AdapterNotConfigured`` and the Contact
Finder records WhatsApp numbers as not verified (``wa_check_unavailable``). Nothing is ever guessed as
live. WAHA returns no profile name, so a WAHA-verified number gets confidence 0.75 (CF-023: the name only
sets confidence, it never blocks).
"""

from __future__ import annotations

import importlib
from typing import Any

from paralax.adapters.capabilities.whatsapp_check import WhatsAppCheck
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.core.clock import SystemClock

TRANSPORT = "waha"
METHOD = "check_number"


class WahaWhatsAppChecker:
    name = "waha"

    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.clock = ctx.clock or SystemClock()

    def _transport(self) -> Any:
        from paralax.adapters.registry import get_adapter

        try:
            importlib.import_module(f"paralax.adapters.impl.{TRANSPORT}")  # registers itself when present
        except ImportError:
            raise AdapterNotConfigured("the WAHA adapter is not installed yet") from None
        adapter = get_adapter(
            "whatsapp_sender", TRANSPORT, session=self.ctx.session, campaign_id=self.ctx.campaign_id
        )
        fn = getattr(adapter, METHOD, None)
        if not callable(fn):
            raise AdapterNotConfigured(f"the WAHA adapter has no {METHOD}()")
        return fn

    def check(self, number_e164: str, *, account: Any = None) -> WhatsAppCheck:
        if account is None:
            raise AdapterNotConfigured("a WhatsApp check needs a checker account (PacedWhatsAppChecker)")
        fn = self._transport()
        waha_session = getattr(account, "provider_account_ref", "") or getattr(account, "address", "")
        exists = fn(waha_session, number_e164)
        return WhatsAppCheck(
            number=number_e164,
            live=exists if isinstance(exists, bool) else None,
            provider=self.name,
            error="" if isinstance(exists, bool) else "no_answer",
            checked_at=self.clock.now(),
            account_id=str(getattr(account, "id", "") or ""),
        )


def _factory(ctx: Any) -> WahaWhatsAppChecker:
    if ctx.session is None:
        raise AdapterNotConfigured("the WAHA check needs a database session (checker accounts, cap, cache)")
    return WahaWhatsAppChecker(ctx)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("whatsapp_check", "waha", _factory)
