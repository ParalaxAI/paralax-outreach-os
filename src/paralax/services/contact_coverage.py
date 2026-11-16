"""Read-only: after the Contact Finder, which approved companies can be reached, and what is in the way?

For every company on the approved target list and every channel (WhatsApp, email, LinkedIn, phone) it
gives the best state any of the company's contact details reached: verified, risky, pending (with the
reason in plain words), failed or none. It also shows the WhatsApp check queue: how many numbers are
waiting, how many checks the connected number may still do today, and about how many days the rest will
take. It changes nothing."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.models import CampaignCompany, Company, ContactPoint, Lead

CHANNELS = ("whatsapp", "email", "linkedin", "phone")
RANK = {"verified": 5, "risky": 4, "pending": 3, "failed": 2, "none": 1}

REASON_WORDS = {
    "verifier_unavailable": "no email verifier is connected",
    "verifier_error": "the email verifier returned an error",
    "wa_check_unavailable": "no WhatsApp number is available to check with",
    "wa_check_deferred:cap_reached": "today's WhatsApp check limit is used up",
    "wa_check_deferred:gap": "waiting for the pause between WhatsApp checks",
    "wa_check_deferred:no_checker_account": "no WhatsApp number is available to check with",
    "wa_lookup_error": "the WhatsApp check failed",
    "cap_reached": "today's LinkedIn lookup limit is used up",
    "daily_cap_reached": "today's LinkedIn lookup limit is used up",
    "switch_off": "LinkedIn profile reading is switched off",
    "reader_unavailable": "no LinkedIn reader is connected",
    "current_position_unreadable": "the LinkedIn profile could not be read",
    "no_source": "no source or collection date is recorded for it",
}


def reason_words(reason: str) -> str:
    if not reason:
        return "not checked yet"
    return REASON_WORDS.get(reason, reason.replace("_", " ").replace(":", ": "))


def _state(cp: ContactPoint) -> tuple[str, str]:
    reason = str((cp.details or {}).get("reason") or "")
    if cp.verification == "verified":
        return "verified", ""
    if cp.verification == "risky":
        return "risky", reason_words(reason)
    if cp.verification == "failed":
        return "failed", reason_words(reason)
    return "pending", reason_words(reason)


def contact_coverage(session: Session, campaign_id: str, *, clock: Clock | None = None) -> dict[str, Any]:
    now = (clock or SystemClock()).now()
    ccs = list(
        session.scalars(
            select(CampaignCompany)
            .where(
                CampaignCompany.campaign_id == campaign_id,
                CampaignCompany.in_approved_target_list.is_(True),
            )
            .order_by(CampaignCompany.id)
        )
    )
    names = {
        c.id: c.name
        for c in session.scalars(select(Company).where(Company.id.in_([cc.company_id for cc in ccs])))
    }
    blank = {"verified": 0, "risky": 0, "failed": 0, "none": 0}
    totals: dict[str, dict[str, Any]] = {ch: dict(blank) for ch in CHANNELS}
    pending_why: dict[str, dict[str, int]] = {ch: {} for ch in CHANNELS}
    companies: list[dict[str, Any]] = []
    pending_numbers: set[str] = set()
    for cc in ccs:
        person_ids = list(session.scalars(select(Lead.person_id).where(Lead.campaign_company_id == cc.id)))
        rows = list(
            session.scalars(
                select(ContactPoint).where(
                    ContactPoint.erased_at.is_(None),
                    (ContactPoint.company_id == cc.company_id) | (ContactPoint.person_id.in_(person_ids)),
                )
            )
        )
        entry: dict[str, Any] = {"company": names.get(cc.company_id, cc.company_id), "channels": {}}
        for ch in CHANNELS:
            best = ("none", "")
            for cp in rows:
                if cp.channel != ch:
                    continue
                state = _state(cp)
                if RANK[state[0]] > RANK[best[0]]:
                    best = state
                if ch == "whatsapp" and state[0] == "pending":
                    pending_numbers.add(cp.value_normalized)
            entry["channels"][ch] = {"state": best[0], "why": best[1]}
            if best[0] == "pending":
                pending_why[ch][best[1]] = pending_why[ch].get(best[1], 0) + 1
            else:
                totals[ch][best[0]] += 1
        companies.append(entry)
    for ch in CHANNELS:
        totals[ch]["pending"] = sum(pending_why[ch].values())
        totals[ch]["pending_reasons"] = dict(sorted(pending_why[ch].items(), key=lambda kv: -kv[1]))
    return {
        "approved_companies": len(ccs),
        "channels": totals,
        "companies": companies,
        "whatsapp_queue": whatsapp_queue(session, len(pending_numbers), now),
    }


def whatsapp_queue(session: Session, waiting: int, now: datetime) -> dict[str, Any]:
    """Numbers waiting for a WhatsApp check against what the connected number may still do."""
    from paralax.orchestrator.whatsapp_checks import checker_candidates, checker_config, checks_today

    cfg = checker_config()
    accounts = checker_candidates(session, now, cfg)
    used = sum(checks_today(session, a, now) for a in accounts)
    per_day = len(accounts) * cfg.cap
    left_today = max(0, per_day - used)
    out: dict[str, Any] = {
        "numbers_waiting": waiting,
        "checkers": len(accounts),
        "checks_per_day": per_day,
        "checks_used_today": used,
        "checks_left_today": left_today,
    }
    if not waiting:
        out["text"] = "No WhatsApp numbers are waiting for a check."
    elif not accounts:
        out["text"] = f"{waiting} number(s) are waiting, but no WhatsApp number is available to check them."
    else:
        over = max(0, waiting - left_today)
        days = math.ceil(over / per_day) if over else 0
        out["days_to_clear"] = days
        out["text"] = (
            f"{waiting} number(s) are waiting; {left_today} checks are left today "
            f"({used} of {per_day} used)"
            + (f", so about {days} more day(s) after today." if over else ": all can be checked today.")
        )
    return out
