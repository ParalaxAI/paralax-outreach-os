"""The dedicated mystery-shop WhatsApp number (owner decision M1, Day 6; locked).

A WhatsApp ``SendingAccount`` whose ``config.roles`` is exactly ``["mystery_shop"]`` is the Proxy Researcher's
enquiry number (method ``whatsapp_enquiry``). It is kept apart from everything else:
- outreach never uses it: the health gate blocks it (``health:mystery_shop_number``), the pool gives it no
  headroom, the send planner never plans on it, and ``chat_sends.prepare`` refuses it;
- the number checker never uses it;
- replies on it never reach the Conversation Manager: ``chat_poll`` and the WAHA webhook route its chats to
  the ``whatsapp_enquiry`` method instead of ``process_inbound`` (no lead, no lead state change);
- the method itself runs ONLY from such a dedicated number: an account that also has ``send`` or ``check``
  (or no roles at all, which means ``send``) is refused.
"""

from __future__ import annotations

from typing import Any

MYSTERY_SHOP_ROLE = "mystery_shop"
GATE_REASON = "health:mystery_shop_number"


def account_roles(account: Any) -> frozenset[str]:
    """The account's roles; no roles configured means an ordinary sending account (``{"send"}``)."""
    roles = (getattr(account, "config", None) or {}).get("roles")
    if not isinstance(roles, list | tuple) or not roles:
        return frozenset({"send"})
    return frozenset(str(r) for r in roles)


def is_mystery_shop_account(account: Any) -> bool:
    """True when the account carries the mystery-shop role at all (then outreach must never use it)."""
    return account is not None and MYSTERY_SHOP_ROLE in account_roles(account)


def is_dedicated_mystery_shop(account: Any) -> bool:
    """True only for a WhatsApp account whose ONLY role is ``mystery_shop`` (the method runs from nothing
    else)."""
    return (
        account is not None
        and getattr(account, "channel", "") == "whatsapp"
        and account_roles(account) == frozenset({MYSTERY_SHOP_ROLE})
    )
