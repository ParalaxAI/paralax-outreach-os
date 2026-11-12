"""Acceptance rule for the Person Profiler's handover to the Copywriter (Agent 9): "at least two hooks, each
specific and with a source link" (SOP §8), applied honestly: a card with fewer hooks is accepted only when it
says so (``low_public_footprint``, PP-021, PP-034). Recorded as a ``HandoverCheck`` (person_profiler ->
copywriter). ``card_needs_recheck`` is the PP-035 freshness test the drafting step can call before a first
touch.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.agents.handover import check_handover
from paralax.agents.person_profiler.rules import CARD_VERSION, as_date, classify_content, dget, kb_defaults
from paralax.core.clock import Clock
from paralax.db.models import Person

FROM_AGENT = "person_profiler"


def card_failures(card: Mapping[str, Any], *, now: datetime, d: Any = None) -> list[str]:
    """What the Copywriter would reject on this card (PP-005, PP-014, PP-017, PP-020, PP-021, PP-026)."""
    d = d if d is not None else kb_defaults()
    if not card.get("card_version"):
        return ["no person card"]
    fails = []
    if card.get("decision") == "escalate" or card.get("identity_uncertain"):
        fails.append(f"escalated: {card.get('escalate_reason') or 'identity'} (a human decides first)")
    if card.get("writes") not in ("formal", "casual"):
        fails.append("writes is not set (PP-014)")
    max_age = int(dget(d, "hooks.max_age_days") or 90)
    usable = 0
    for h in card.get("hooks") or []:
        probs = []
        if not h.get("source_url"):
            probs.append("unsourced")
        hd = as_date(h.get("date"))
        if hd is None or (now.date() - hd) > timedelta(days=max_age):
            probs.append(f"older than {max_age} days")
        if classify_content(str(h.get("text") or ""), d)[0]:
            probs.append("personal or sensitive")
        if h.get("type") == "shared_ground" and h.get("sender_attended") is not True:
            probs.append("shared ground not confirmed")
        if probs:
            fails.append(f"hook {h.get('id')}: {', '.join(probs)}")
        elif h.get("reason") != "weak":
            usable += 1
    need = int(dget(d, "hooks.min_per_person") or 2)
    if usable < need and "low_public_footprint" not in (card.get("flags") or []):
        fails.append(f"{usable} usable hook(s) < {need} and the card does not say so (PP-021, PP-034)")
    if int(card.get("usable_hook_count") or 0) != usable and not fails:
        fails.append("usable_hook_count does not match the hooks (PP-021)")
    return fails


def card_needs_recheck(card: Mapping[str, Any], *, now: datetime, d: Any = None) -> bool:
    """PP-035: a card older than ``freshness.recheck_days`` when the first message is due is re-checked first
    (queue ``agent.person_profiler`` with ``{"lead_id": ..., "first_touch_due": ...}``)."""
    d = d if d is not None else kb_defaults()
    built = as_date(card.get("built_at"))
    if built is None:
        return True
    return (now.date() - built) > timedelta(days=int(dget(d, "freshness.recheck_days") or 14))


def person_card_failures(session: Session, person_id: str, *, now: datetime) -> list[str]:
    from paralax.domain.suppression import is_suppressed

    person = session.get(Person, person_id)
    if person is None or person.erased_at is not None:
        return ["person missing or erased"]
    fails = list(is_suppressed(session, person_id=person.id))
    card = dict(person.card or {})
    if card.get("card_version") not in (None, CARD_VERSION) and not str(card.get("card_version")).startswith(
        "pp-"
    ):
        fails.append(f"unknown card version {card.get('card_version')!r}")
    return fails + card_failures(card, now=now)


def check_card_handover(
    session: Session, person_id: str, *, clock: Clock, to_agent: str = "copywriter"
) -> bool:
    return check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent=to_agent,
        subject_type="person",
        subject_id=person_id,
        check_fn=lambda: person_card_failures(session, person_id, now=clock.now()),
        clock=clock,
    )
