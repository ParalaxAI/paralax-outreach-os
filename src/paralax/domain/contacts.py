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


# ------------------------------------------------------------------- WhatsApp and LinkedIn (decisions D4, D5)

# Sources tied to the person or their company (decision D4).
# An unsourced or unrelated number is never verified.
TIED_SOURCES = frozenset(
    {
        "company_website",
        "website",
        "person_published",  # the person's own publication (email signature, bio, card)
        "company_published",
        "google_listing",
        "google_maps",
        "linkedin",
        "contact_vendor",
        "vendor",
        "listing_site",
        "marketplace",
    }
)


def whatsapp_verification(
    *, live_on_whatsapp: bool | None, source_kind: str, name_matches: bool | None = None
) -> tuple[str, float]:
    """(verification, confidence) for a WhatsApp number.

    Verified = a live WhatsApp account AND a source tied to that person or company. The WhatsApp profile name
    only adjusts confidence: a match raises it; a different or missing name NEVER blocks (people use
    nicknames, business names or no name).
    """
    if live_on_whatsapp is None:
        return "unverified", 0.0
    if not live_on_whatsapp:
        return "failed", 0.0
    if (source_kind or "").lower() not in TIED_SOURCES:
        return "risky", 0.3
    return "verified", 0.9 if name_matches else 0.75


def linkedin_verification(
    *, company_matches: bool | None, last_active_days: int | None, max_inactive_days: int = 90
) -> tuple[str, str]:
    """(verification, activity) for a LinkedIn profile.

    The current-company match is required. Activity that can't be checked is "unknown", which does NOT fail
    the profile (decision D5); activity known to be older than the limit makes it "risky".
    """
    if company_matches is None:
        return "unverified", "unknown"
    if not company_matches:
        return "failed", "unknown" if last_active_days is None else "known"
    if last_active_days is None:
        return "verified", "unknown"
    if last_active_days > max_inactive_days:
        return "risky", "inactive"
    return "verified", "active"
