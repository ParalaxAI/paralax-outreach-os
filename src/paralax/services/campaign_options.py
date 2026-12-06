"""Per-campaign owner switches for risks the owner has accepted (decision record 2026-11-09).

These are OWNER settings, not agent defaults: agents can never propose changes to them (the `campaign.`
prefix is locked in services.decisions), and they never relax a hard guardrail. Opt-out line, STOP/DNC,
channel-health throttling, auto-rest, the complaint-spike pause and the banned-thread rule stay locked
whatever these say.

Switches (on = owner default / off):
- whatsapp_cold_first_touch: first touch to any verified number / only publicly listed numbers
- linkedin_automation: automated invites and messages via Unipile / every LinkedIn send blocked
- review_scraping: scrapers allowed after the official Places API / official API only
- arabic_auto_send: Arabic messages send automatically / Arabic messages blocked (a human sends)
- linkedin_profile_reading: Unipile lookups (then Apify fallback) / no LinkedIn profile reading (decision D1)
- listing_scraping (owner, 21 Nov 2026; OFF unless switched on): the Market Mapper reads listing platforms
  (booking.com, Agoda, DubiCars, Houzz, ...) / map sources and companies' own websites only. Stored beside the
  switches above (``listing_scraping()``), not in DEFAULT_OPTIONS, whose set is pinned by the guardrail tests.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event

DEFAULT_OPTIONS: dict[str, bool] = {
    "whatsapp_cold_first_touch": True,
    "linkedin_automation": True,
    "review_scraping": True,
    "arabic_auto_send": True,
    "linkedin_profile_reading": True,
    # owner decision 10 Nov: real mystery-shop enquiries while testing mode is on (capped pilot)
    "mystery_shop_pilot": False,
}
LABELS: dict[str, str] = {
    "whatsapp_cold_first_touch": "Cold WhatsApp first touch (any verified number, not only listed ones)",
    "linkedin_automation": "Automated LinkedIn invitations and messages (Unipile)",
    "review_scraping": "Review scraping (Apify/Outscraper) when the Places API's 5 reviews aren't enough",
    "arabic_auto_send": "Copywriter writes and sends Arabic messages automatically",
    "linkedin_profile_reading": "Read LinkedIn profiles (Unipile lookups first, Apify only as fallback)",
    "mystery_shop_pilot": "Mystery-shop pilot: real enquiries to real companies in testing mode (capped)",
}
POLICY_PREFIX = "campaign."


def campaign_options(campaign: Any) -> dict[str, bool]:
    """Effective options: owner defaults overlaid with what is stored on the campaign."""
    stored = (getattr(campaign, "options", None) or {}) if campaign is not None else {}
    return {k: bool(stored.get(k, v)) for k, v in DEFAULT_OPTIONS.items()}


def option(campaign: Any, key: str) -> bool:
    if key == LISTING_SCRAPING_KEY:
        return listing_scraping(campaign)
    if key not in DEFAULT_OPTIONS:
        raise KeyError(key)
    return campaign_options(campaign)[key]


# Listing platforms (owner, 21 Nov 2026): reading booking.com, Agoda, DubiCars and similar sites in bulk.
# Most of them forbid automated collection in their terms of use, so this is an accepted risk the owner
# switches on per campaign (admin only). Off by default; the registry blocks every listing reader while off.
LISTING_SCRAPING_KEY = "listing_scraping"
LISTING_SCRAPING_LABEL = "Read listing platforms (booking.com, Agoda, DubiCars, Houzz...) in bulk"
LISTING_SCRAPING_HELP = (
    "The Market Mapper reads sites that list many businesses in one place before it maps companies one by "
    "one. Risk you accept: booking.com, Agoda and most directories forbid automated collection in their "
    "terms of use, so they may block our readers or object. Only business facts are read (names, listing "
    "pages, phones and websites the site shows, stars, ratings); no logins, no bookings. Off: map sources "
    "and the companies' own websites only."
)


def listing_scraping(campaign: Any) -> bool:
    """True only when the owner switched listing-platform reading on for this campaign (default off)."""
    return (getattr(campaign, "options", None) or {}).get(LISTING_SCRAPING_KEY) is True


def set_listing_scraping(
    session: Session, campaign: Any, on: bool, *, user_id: str, clock: Clock | None = None
) -> bool:
    """Switch listing-platform reading on or off (callers check the user is an admin). Logged."""
    before = listing_scraping(campaign)
    stored = dict(getattr(campaign, "options", None) or {})
    stored[LISTING_SCRAPING_KEY] = bool(on)
    campaign.options = stored
    if before != bool(on):
        record_event(
            session,
            entity_type="campaign",
            entity_id=campaign.id,
            type="campaign.options_changed",
            actor_type="user",
            actor_id=user_id,
            campaign_id=campaign.id,
            payload={"changes": {LISTING_SCRAPING_KEY: {"from": before, "to": bool(on)}}},
            clock=clock or SystemClock(),
        )
    session.flush()
    return bool(on)


# Offer-led first messages (owner, 6 Dec 2026; ON unless switched off): a first message may lead with a
# result from OUR offer ("We helped a real estate team cut WhatsApp reply time from 5 hours to 15 minutes")
# instead of a measured finding about the company, and may end without a question ("Happy to demo."). Its
# numbers must still be in the approved offer (the evidence gate), and no link or booking link is allowed.
OFFER_LED_KEY = "offer_led_first_touch"
OFFER_LED_LABEL = "Offer-led first messages"
OFFER_LED_HELP = (
    "When on, a first message may lead with a result from your offer instead of something we measured "
    "about the company, and may end without a question, for example: 'Hi Malachi, Harman from Paralax AI. "
    "We helped a real estate team cut WhatsApp reply time from 5 hours to 15 minutes, with replies sent "
    "automatically. Thought it could fit Fairdeal International Real Estate. Happy to demo.' Write the "
    "result in the brief's offer: its numbers are the only ones such a message may use. Off: every first "
    "message must cite a measured finding about the company and ask one question."
)


def offer_led_first_touch(campaign: Any) -> bool:
    """True unless the owner switched offer-led first messages off for this campaign (default on)."""
    return (getattr(campaign, "options", None) or {}).get(OFFER_LED_KEY) is not False


def set_offer_led_first_touch(
    session: Session, campaign: Any, on: bool, *, user_id: str, clock: Clock | None = None
) -> bool:
    """Switch offer-led first messages on or off (callers check the user is an admin). Logged."""
    before = offer_led_first_touch(campaign)
    stored = dict(getattr(campaign, "options", None) or {})
    stored[OFFER_LED_KEY] = bool(on)
    campaign.options = stored
    if before != bool(on):
        record_event(
            session,
            entity_type="campaign",
            entity_id=campaign.id,
            type="campaign.options_changed",
            actor_type="user",
            actor_id=user_id,
            campaign_id=campaign.id,
            payload={"changes": {OFFER_LED_KEY: {"from": before, "to": bool(on)}}},
            clock=clock or SystemClock(),
        )
    session.flush()
    return bool(on)


PILOT_CAP_KEY = "mystery_shop_pilot_cap"  # an integer stored beside the on/off switches
PILOT_CAP_MAX = 60


def pilot_cap(campaign: Any) -> int | None:
    """The owner's cap on real mystery-shop enquiries for this campaign, or None (the default applies)."""
    raw = (getattr(campaign, "options", None) or {}).get(PILOT_CAP_KEY)
    return int(raw) if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 else None


def set_pilot_cap(
    session: Session, campaign: Any, cap: int, *, user_id: str, clock: Clock | None = None
) -> int:
    """Raise (or lower) the pilot cap. Whole numbers from 1 to PILOT_CAP_MAX; the change is logged."""
    if not 1 <= int(cap) <= PILOT_CAP_MAX:
        raise ValueError(f"the pilot cap is a whole number from 1 to {PILOT_CAP_MAX}")
    before = pilot_cap(campaign)
    stored = dict(getattr(campaign, "options", None) or {})
    stored[PILOT_CAP_KEY] = int(cap)
    campaign.options = stored
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.pilot_cap_changed",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={"from": before, "to": int(cap)},
        clock=clock or SystemClock(),
    )
    session.flush()
    return int(cap)


MAP_CAP_KEY = "map_company_cap"  # owner, 13 Nov 2026: a pilot-sized campaign (e.g. a demo of 12 companies)
MAP_CAP_MAX = 500


def map_cap(campaign: Any) -> int | None:
    """The owner's limit on how many companies the Market Mapper maps for this campaign (None: no cap)."""
    raw = (getattr(campaign, "options", None) or {}).get(MAP_CAP_KEY)
    return int(raw) if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 else None


def set_map_cap(
    session: Session, campaign: Any, cap: int | None, *, user_id: str, clock: Clock | None = None
) -> int | None:
    """Set (whole number 1..MAP_CAP_MAX) or clear (None) the company cap. The change is logged."""
    if cap is not None and not 1 <= int(cap) <= MAP_CAP_MAX:
        raise ValueError(f"the company cap is a whole number from 1 to {MAP_CAP_MAX}")
    before = map_cap(campaign)
    stored = dict(getattr(campaign, "options", None) or {})
    if cap is None:
        stored.pop(MAP_CAP_KEY, None)
    else:
        stored[MAP_CAP_KEY] = int(cap)
    campaign.options = stored
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.map_cap_changed",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={"from": before, "to": None if cap is None else int(cap)},
        clock=clock or SystemClock(),
    )
    session.flush()
    return map_cap(campaign)


MAP_TOTAL_KEY = "map_company_total"  # owner, 13 Nov 2026: waves stop at this many companies in the campaign


def map_total(campaign: Any) -> int | None:
    """The total number of companies the campaign's waves may map (None: one wave only, no repeat)."""
    raw = (getattr(campaign, "options", None) or {}).get(MAP_TOTAL_KEY)
    return int(raw) if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 else None


def set_map_total(
    session: Session, campaign: Any, total: int | None, *, user_id: str, clock: Clock | None = None
) -> int | None:
    """Set (1..MAP_CAP_MAX) or clear (None) the waves' total. The change is logged."""
    if total is not None and not 1 <= int(total) <= MAP_CAP_MAX:
        raise ValueError(f"the total is a whole number from 1 to {MAP_CAP_MAX}")
    before = map_total(campaign)
    stored = dict(getattr(campaign, "options", None) or {})
    if total is None:
        stored.pop(MAP_TOTAL_KEY, None)
    else:
        stored[MAP_TOTAL_KEY] = int(total)
    campaign.options = stored
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.map_total_changed",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={"from": before, "to": None if total is None else int(total)},
        clock=clock or SystemClock(),
    )
    session.flush()
    return map_total(campaign)


# Owner decision 13 Nov 2026: while testing mode is on (nothing can reach a company), each wave's target list
# approves itself so waves keep flowing; message samples still need a person; once live, always a person.
# Stored beside the wave settings (not a send-gate policy); off unless switched on for the campaign.
AUTO_TARGETS_KEY = "auto_target_list_in_testing"


def auto_target_list(campaign: Any) -> bool:
    return (getattr(campaign, "options", None) or {}).get(AUTO_TARGETS_KEY) is True


def set_auto_target_list(
    session: Session, campaign: Any, on: bool, *, user_id: str, clock: Clock | None = None
) -> bool:
    before = auto_target_list(campaign)
    stored = dict(getattr(campaign, "options", None) or {})
    stored[AUTO_TARGETS_KEY] = bool(on)
    campaign.options = stored
    if before != bool(on):
        record_event(
            session,
            entity_type="campaign",
            entity_id=campaign.id,
            type="campaign.auto_target_list_changed",
            actor_type="user",
            actor_id=user_id,
            campaign_id=campaign.id,
            payload={"from": before, "to": bool(on)},
            clock=clock or SystemClock(),
        )
    session.flush()
    return bool(on)


def as_policies(campaign: Any) -> dict[str, bool]:
    """The options as gate-readable keys, e.g. {"campaign.linkedin_automation": True}."""
    return {f"{POLICY_PREFIX}{k}": v for k, v in campaign_options(campaign).items()}


def set_options(
    session: Session, campaign: Any, changes: dict[str, bool], *, user_id: str, clock: Clock | None = None
) -> dict[str, bool]:
    unknown = set(changes) - set(DEFAULT_OPTIONS)
    if unknown:
        raise KeyError(f"unknown campaign option(s): {sorted(unknown)}")
    before = campaign_options(campaign)
    stored = dict(getattr(campaign, "options", None) or {})
    stored.update({k: bool(v) for k, v in changes.items()})
    campaign.options = stored
    after = campaign_options(campaign)
    diff = {k: {"from": before[k], "to": after[k]} for k in after if before[k] != after[k]}
    if diff:
        record_event(
            session,
            entity_type="campaign",
            entity_id=campaign.id,
            type="campaign.options_changed",
            actor_type="user",
            actor_id=user_id,
            campaign_id=campaign.id,
            payload={"changes": diff},
            clock=clock or SystemClock(),
        )
    return after
