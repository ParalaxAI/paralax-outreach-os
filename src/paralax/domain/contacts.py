"""Turning a verifier's answer into our contact-point verification (owner decision A5, 2026-11-09).

Role addresses (info@, sales@, enquiries@ ...) count as verified ONLY for company-level contacts
(`people.is_company_contact`), never for a named person. Catch-all domains are never verified by default.
"""

from __future__ import annotations

ROLE_LOCAL_PARTS = frozenset(
    {
        "info",
        "sales",
        "enquiries",
        "enquiry",
        "inquiries",
        "inquiry",
        "contact",
        "hello",
        "hi",
        "admin",
        "office",
        "support",
        "service",
        "customerservice",
        "help",
        "team",
        "marketing",
        "booking",
        "bookings",
        "reservations",
        "mail",
        "general",
        "careers",
        "hr",
        "accounts",
        "billing",
    }
)


def is_role_address(email: str) -> bool:
    local = (email or "").split("@", 1)[0].strip().lower()
    return local in ROLE_LOCAL_PARTS or local.replace(".", "").replace("-", "") in ROLE_LOCAL_PARTS


def contact_verification(
    email: str, verifier_status: str, *, is_company_contact: bool, accept_catch_all: bool = False
) -> str:
    """Map a verifier status (valid|invalid|catch_all|unknown|disposable|role) to verified|failed|risky.

    `role` is what some verifiers (ZeroBounce) return for role mailboxes that otherwise accept mail.
    """
    status = (verifier_status or "").lower()
    if status in ("invalid", "disposable"):
        return "failed"
    role = status == "role" or is_role_address(email)
    if role and not is_company_contact:
        return "risky"  # A5: never a verified address for a named person
    if status in ("valid", "role"):
        return "verified"
    if status == "catch_all":
        return "verified" if accept_catch_all else "risky"
    return "risky"
