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


DISCLOSURE_LINE = {
    # CW-065: said as given, in a first outreach message to a company whose enquiry ended with the disclosure.
    # No date and no number: nothing here can be mistaken for a result, and the evidence gate sees no figure.
    "en": "Before anything else: the recent WhatsApp enquiry your team got from an AI assistant was ours, "
    "part of this research.",
    "ar": "قبل كل شي: الاستفسار اللي وصلكم مؤخراً على الواتساب من مساعد ذكاء اصطناعي كان منّا، ضمن هذا البحث.",
}


def disclosure_line(language: str) -> str:
    return DISCLOSURE_LINE["ar" if str(language or "").startswith("ar") else "en"]


def disclosure_for_company(session: Any, company_id: str | None) -> dict[str, Any] | None:
    """The latest mystery-shop enquiry to this company that ended with the "are you a bot / who is this?"
    disclosure (PR-028), or None. The enquiry row is the flag: the company knows an AI assistant wrote to it,
    so outreach must say that enquiry was ours (CW-065)."""
    if session is None or not company_id:
        return None
    from sqlalchemy import select

    from paralax.db.models import ResearchEnquiry

    e = session.scalars(
        select(ResearchEnquiry)
        .where(ResearchEnquiry.company_id == company_id, ResearchEnquiry.disclosed_at.is_not(None))
        .order_by(ResearchEnquiry.disclosed_at.desc())
    ).first()
    if e is None:
        return None
    return {
        "enquiry_id": e.id,
        "channel": e.channel or "whatsapp",
        "disclosed_at": e.disclosed_at.isoformat() if e.disclosed_at else None,
    }
