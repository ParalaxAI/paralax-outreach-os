"""Adapter registry: capability name -> implementation name -> factory.

Every implementation module registers itself on import (``register_impl`` at the bottom of the module);
``get_adapter`` imports them all on first use.

Resolution order for ``get_adapter(capability, campaign_id=..., session=...)``:
1. ``implementation`` if given explicitly.
2. Active ``adapter_bindings`` rows for the capability: this campaign's rows first, then global rows
   (campaign_id NULL); within each, ``primary`` before ``fallback``, then by ``priority`` (lower first).
   ``booster`` rows are extras, not part of the chain.
3. The configured default for the capability (``fake`` when PARALAX_ENV=test).
The first candidate whose factory builds (no ``AdapterNotConfigured``, e.g. a missing key) is returned.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.core.clock import Clock

CAPABILITIES = (
    "places",
    "company_search",
    "search_parser",
    "people_enrichment",
    "reviews",
    "web_fetch",
    "email_verifier",
    "email_sender",
    "inbox",
    "whatsapp_sender",
    "linkedin_sender",
    "chat_inbox",
    "linkedin_profile",
    "whatsapp_check",
    "contact_vendor",
    "booking",
    "web_search",
    "listings",
)

# Production defaults when no binding exists. Change with ``set_default``.
DEFAULTS: dict[str, str] = {
    # owner decision 10 Nov 2026: Google Places is paid; companies come from OpenStreetMap (free). A "google"
    # binding still works when a key exists.
    "places": "osm",
    "reviews": "apify",
    # owner decision 5 Dec 2026: websites are read with Scrapling (httpx stays bindable)
    "web_fetch": "scrapling",
    "email_verifier": "neverbounce",
    "email_sender": "smtp",
    "inbox": "imap",
    # owner decision 10 Nov 2026: WhatsApp on self-hosted WAHA (Unipile stays registered as an alternative)
    "whatsapp_sender": "waha",
    "linkedin_sender": "unipile",
    # LinkedIn replies (Unipile); WhatsApp accounts with provider "waha" are read through WAHA (chat_poll
    # routes
    # each account to its own provider)
    "chat_inbox": "unipile",
    "linkedin_profile": "unipile",
    # The real check calls the WAHA adapter's check_number for a checker account (owner decision 10 Nov);
    # AdapterNotConfigured when WAHA isn't set up (adapters/impl/whatsapp_check_waha.py).
    "whatsapp_check": "waha",
    # Talking points: news search through Exa (EXA_API_KEY; owner, 13 Nov 2026; Brave stays registered as
    # an alternative binding). A missing key is AdapterNotConfigured and the collector records
    # "web_search not configured".
    "web_search": "exa",
    # Listing platforms (owner, 21 Nov 2026: platforms first, then company by company): the router sends each
    # platform to its reader (DubiCars -> httpx, booking.com/Agoda -> Apify, anything else -> TinyFish).
    # Every real reader is gated by the campaign's listing_scraping switch (default off; see below).
    "listings": "router",
    # Paid contact-data vendors (Contact Finder CF-031..CF-037) have NO production default: the paid step
    # is skipped until a binding exists. Explee drops in later as an implementation of this capability.
}
# Capabilities whose fake must never be picked implicitly in test mode either (paid data: bind explicitly).
# Booking links (Day 5): no production default either; a link is only used when a ``booking`` binding exists
# (calcom / calendly / fake), otherwise meeting requests stay human tasks (Conversation Manager CM-027).
NO_IMPLICIT_FAKE = frozenset(
    {"contact_vendor", "booking", "company_search", "search_parser", "people_enrichment"}
)

_IMPL_MODULES = (
    "paralax.adapters.impl.explee_workflow",
    "paralax.adapters.impl.workflow_fake",
    "paralax.adapters.impl.company_search_index",
    "paralax.adapters.impl.company_search_semantic",
    "paralax.adapters.impl.company_search_fake",
    "paralax.adapters.impl.company_search_explee",
    "paralax.adapters.impl.contact_vendor_explee",
    "paralax.adapters.impl.places_fake",
    "paralax.adapters.impl.places_google",
    "paralax.adapters.impl.places_osm",
    "paralax.adapters.impl.reviews_fake",
    "paralax.adapters.impl.reviews_apify",
    "paralax.adapters.impl.reviews_outscraper",
    "paralax.adapters.impl.web_fetch_fake",
    "paralax.adapters.impl.web_fetch_httpx",
    "paralax.adapters.impl.web_fetch_scrapling",
    "paralax.adapters.impl.email_verifier_fake",
    "paralax.adapters.impl.email_verifier_neverbounce",
    "paralax.adapters.impl.email_verifier_zerobounce",
    "paralax.adapters.impl.email_smtp",
    "paralax.adapters.impl.inbox_fake",
    "paralax.adapters.impl.inbox_imap",
    "paralax.adapters.impl.email_seed",
    "paralax.adapters.impl.chat_fake",
    "paralax.adapters.impl.unipile",
    "paralax.adapters.impl.waha",
    "paralax.adapters.impl.whatsapp_cloud",
    "paralax.adapters.impl.linkedin_profile_fake",
    "paralax.adapters.impl.whatsapp_check_fake",
    "paralax.adapters.impl.whatsapp_check_waha",
    "paralax.adapters.impl.contact_vendor_fake",
    "paralax.adapters.impl.contact_vendor_treg",
    "paralax.adapters.impl.booking_fake",
    "paralax.adapters.impl.booking_calcom",
    "paralax.adapters.impl.booking_calendly",
    "paralax.adapters.impl.web_search_fake",
    "paralax.adapters.impl.web_search_brave",
    "paralax.adapters.impl.web_search_exa",
    "paralax.adapters.impl.listings_fake",
    "paralax.adapters.impl.listings_router",
    "paralax.adapters.impl.listings_httpx",
    "paralax.adapters.impl.listings_apify",
    "paralax.adapters.impl.listings_tinyfish",
)


@dataclass
class AdapterContext:
    capability: str
    implementation: str
    session: Any = None
    campaign_id: str | None = None
    job_id: str | None = None
    config: dict[str, Any] = field(default_factory=dict)  # from the binding row (no secrets)
    clock: Clock | None = None


Factory = Callable[[AdapterContext], Any]
_IMPLS: dict[str, dict[str, Factory]] = {}
_loaded = False


def register_impl(capability: str, name: str, factory: Factory) -> None:
    _IMPLS.setdefault(capability, {})[name] = factory


def set_default(capability: str, name: str) -> None:
    DEFAULTS[capability] = name


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    for mod in _IMPL_MODULES:
        importlib.import_module(mod)
    _loaded = True


def implementations(capability: str) -> list[str]:
    _ensure_loaded()
    return sorted(_IMPLS.get(capability, {}))


def _default_for(capability: str) -> str | None:
    if os.environ.get("PARALAX_ENV", "") == "test":
        return None if capability in NO_IMPLICIT_FAKE else "fake"
    return DEFAULTS.get(capability)


def _binding_candidates(session: Any, capability: str, campaign_id: str | None) -> list[tuple[str, dict]]:
    if session is None:
        return []
    from sqlalchemy import or_, select

    from paralax.db.models import AdapterBinding

    q = select(AdapterBinding).where(
        AdapterBinding.capability == capability,
        AdapterBinding.active.is_(True),
        AdapterBinding.mode.in_(("primary", "fallback")),
    )
    if campaign_id is not None:
        q = q.where(or_(AdapterBinding.campaign_id == campaign_id, AdapterBinding.campaign_id.is_(None)))
    else:
        q = q.where(AdapterBinding.campaign_id.is_(None))
    rows = list(session.scalars(q))
    rows.sort(
        key=lambda b: (0 if b.campaign_id is not None else 1, 0 if b.mode == "primary" else 1, b.priority)
    )
    return [(b.implementation, dict(b.config or {})) for b in rows]


def candidates(
    capability: str, *, campaign_id: str | None = None, session: Any = None
) -> list[tuple[str, dict]]:
    """The ordered (implementation, config) chain ``get_adapter`` walks (deduplicated)."""
    out: list[tuple[str, dict]] = []
    names: set[str] = set()
    chain = _binding_candidates(session, capability, campaign_id)
    default = _default_for(capability)
    if default:
        chain.append((default, {}))
    for name, cfg in chain:
        if name not in names:
            names.add(name)
            out.append((name, cfg))
    return out


# Review scrapers are only usable when the campaign's owner switch allows it (decision record 2026-11-09).
REVIEW_SCRAPERS = frozenset({"apify", "outscraper"})


# Listing-platform readers (booking.com, Agoda, DubiCars, ...) are only usable when the campaign's owner
# switch ``listing_scraping`` is on (owner, 21 Nov 2026): most platforms' terms forbid automated collection.
LISTING_SCRAPERS = frozenset({"router", "httpx", "apify", "tinyfish"})


# LinkedIn profile readers (Day 4: "unipile" lookups first, "apify" scrapers as fallback) obey decision D1 and
# the 2026-11-09 budget decision: every reader is wrapped in BudgetedProfileReader (50-a-day cap per account).
LINKEDIN_PROFILE_CAPABILITY = "linkedin_profile"
ACCOUNT_FREE_READERS = frozenset({"apify"})


def _owner_switch_blocks(capability: str, name: str, *, campaign_id: str | None, session: Any) -> str | None:
    if capability == LINKEDIN_PROFILE_CAPABILITY:
        if not campaign_id:
            return "profile reads need a campaign (fail closed)"
        if session is None:
            return "linkedin_profile_reading switch can't be checked without a session (fail closed)"
        from paralax.db.models import Campaign
        from paralax.services.campaign_options import option

        campaign = session.get(Campaign, campaign_id)
        if campaign is None or not option(campaign, "linkedin_profile_reading"):
            return "linkedin_profile_reading is off for this campaign"
        if name in ACCOUNT_FREE_READERS:
            from paralax.orchestrator.linkedin_budget import apify_fallback_approved

            # owner decision 2026-11-09: wait for the cap; Apify only after an approved Gate 4 proposal
            if not apify_fallback_approved(session, campaign_id):
                return "the Apify fallback needs an approved linkedin_profile.apify_fallback decision"
        return None
    if capability == "listings":
        if name not in LISTING_SCRAPERS:
            return None
        if not campaign_id:
            return "listing scraping needs a campaign (fail closed)"
        if session is None:
            return "listing_scraping switch can't be checked without a session (fail closed)"
        from paralax.db.models import Campaign
        from paralax.services.campaign_options import listing_scraping

        campaign = session.get(Campaign, campaign_id)
        if campaign is None or not listing_scraping(campaign):
            return "listing_scraping is off for this campaign"
        return None
    if capability != "reviews" or name not in REVIEW_SCRAPERS:
        return None
    if not campaign_id:  # the switch is per campaign: no campaign, no scraping (fail closed)
        return "review scraping needs a campaign (fail closed)"
    if session is None:
        return "review_scraping switch can't be checked without a session (fail closed)"
    from paralax.db.models import Campaign
    from paralax.services.campaign_options import option

    campaign = session.get(Campaign, campaign_id)
    if campaign is None or not option(campaign, "review_scraping"):
        return "review_scraping is off for this campaign"
    return None


def get_adapter(
    capability: str,
    implementation: str | None = None,
    *,
    campaign_id: str | None = None,
    session: Any = None,
    job_id: str | None = None,
    clock: Clock | None = None,
) -> Any:
    _ensure_loaded()
    if capability not in _IMPLS:
        raise AdapterNotConfigured(f"unknown capability {capability!r}")
    chain = (
        [(implementation, {})]
        if implementation
        else candidates(capability, campaign_id=campaign_id, session=session)
    )
    problems: list[str] = []
    for name, cfg in chain:
        blocked = _owner_switch_blocks(capability, name, campaign_id=campaign_id, session=session)
        if blocked:
            problems.append(f"{name}: {blocked}")
            continue
        factory = _IMPLS[capability].get(name)
        if factory is None:
            problems.append(f"{name}: not registered")
            continue
        ctx = AdapterContext(
            capability=capability,
            implementation=name,
            session=session,
            campaign_id=campaign_id,
            job_id=job_id,
            config=cfg,
            clock=clock,
        )
        try:
            adapter = factory(ctx)
        except AdapterNotConfigured as exc:
            problems.append(f"{name}: {exc}")
            continue
        if capability == "whatsapp_check" and session is not None:
            # owner decision 10 Nov 2026: checker account, own cap and gaps, 90-day cache
            from paralax.orchestrator.whatsapp_checks import PacedWhatsAppChecker

            return PacedWhatsAppChecker(
                adapter, implementation=name, session=session, campaign_id=campaign_id, clock=clock
            )
        if capability == LINKEDIN_PROFILE_CAPABILITY:
            from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader

            return BudgetedProfileReader(
                adapter, implementation=name, session=session, campaign_id=campaign_id, clock=clock
            )
        return adapter
    raise AdapterNotConfigured(f"no usable {capability} adapter ({'; '.join(problems) or 'nothing bound'})")
