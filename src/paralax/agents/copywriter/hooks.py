"""Citable backing records for person-card hooks (CW-005 + Gate 3 evidence).

A personal line in a message is a claim about the prospect, so it is cited like any finding: the
``MessageClaim`` points at a ``Finding`` the evidence gate can check (this company, this person or the company
itself, a source URL, an observation date, not stale).

- A hook the Person Profiler built from a stored finding (``hook["source"] == "F:<finding id>"``) is
  backed by that finding as it is.
- Any other hook (the Buyer Mapper's sighting, a LinkedIn post, a press page handed in...) gets ONE
  ``Finding`` of kind ``hook`` for this person: ``source_url`` = the hook's source, ``observed_at`` = the
  hook's date, ``stale_after`` = that date + the hook age limit (90 days, CW-005 / PP-020),
  ``extra.from_card`` so the Person Profiler never reads its own hooks back as a source. Idempotent per
  (person, source URL, hook source).

Cards with an uncertain identity carry no hooks (PP-005), so nothing is stored for them. Adds and flushes; the
caller commits (the pipeline's Person Profiler after-run hook).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock

HOOK_MAX_AGE_DAYS = 90  # = copywriter content.hook_max_age_days = person_profiler hooks.max_age_days
METHOD = "person_card"


def _as_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and v.strip():
        try:
            return date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None
    return None


def hook_key(hook: dict[str, Any]) -> str:
    return f"hook:{hook.get('source') or hook.get('id') or ''}"[:80]


def ensure_hook_findings(
    session: Session, person: Any, *, campaign_id: str | None, clock: Clock
) -> dict[str, str]:
    """{hook id: backing finding id} for every sourced, dated hook on the person's card."""
    from paralax.db.models import Finding

    card = dict(person.card or {})
    if card.get("identity_uncertain") or person.erased_at is not None or not person.company_id:
        return {}
    out: dict[str, str] = {}
    now = clock.now()
    for h in [*(card.get("hooks") or []), *(card.get("talking_points") or [])]:
        if not isinstance(h, dict):
            continue
        url = str(h.get("source_url") or "").strip()
        day = _as_date(h.get("date"))
        if not url or day is None or day > now.date():
            continue
        src = str(h.get("source") or "")
        if src.startswith("F:"):
            f = session.get(Finding, src[2:])
            if f is not None and f.company_id == person.company_id and f.person_id in (None, person.id):
                out[str(h.get("id") or src)] = f.id
                continue
        key = hook_key(h)
        f = session.scalars(
            select(Finding).where(
                Finding.person_id == person.id,
                Finding.kind == "hook",
                Finding.source_url == url[:1000],
                Finding.metric_key == key,
            )
        ).first()
        if f is None:
            observed = datetime.combine(day, time(0, 0), tzinfo=UTC)
            f = Finding(
                campaign_id=campaign_id,
                company_id=person.company_id,
                person_id=person.id,
                kind="hook",
                method=METHOD,
                metric_key=key,
                text=str(h.get("text") or "")[:2000],
                observed_at=observed,
                source_url=url[:1000],
                captured_by="person_profiler",
                stale_after=observed + timedelta(days=HOOK_MAX_AGE_DAYS),
                extra={
                    "from_card": True,
                    "hook_id": h.get("id"),
                    "hook_source": src,
                    "hook_type": h.get("type"),
                    "level": h.get("level"),
                    "card_version": card.get("card_version"),
                },
            )
            session.add(f)
            session.flush()
        out[str(h.get("id") or key)] = f.id
    return out


def backing_finding_id(hook: dict[str, Any], rows: list[dict[str, Any]], person_id: str | None) -> str | None:
    """The finding row (Copywriter loader shape) that backs this card hook, or None."""
    src = str(hook.get("source") or "")
    url = str(hook.get("source_url") or "").strip()
    by_id = {str(r.get("id")): r for r in rows}
    if src.startswith("F:") and src[2:] in by_id:
        r = by_id[src[2:]]
        if not url or str(r.get("source_url") or "").strip() == url:
            return src[2:]
    key = hook_key(hook)
    for r in rows:
        if (
            r.get("kind") == "hook"
            and r.get("person_id") == person_id
            and str(r.get("source_url") or "").strip() == url
            and r.get("metric_key") == key
        ):
            return str(r["id"])
    return None
