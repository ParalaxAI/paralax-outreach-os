"""A campaign's ranking criteria (QL-039): read, store (first writer wins), let the owner edit them, and turn
them into plain words for the campaign page and the target-list approval.

Stored on ``Campaign.options["ranking_criteria"]`` =
``{must_haves: [{text, evidence, by}], preferences: [...], drafted_at, source: drafted|owner, owner_words,
brief_version, ai_drafted}``. The Qualifier drafts them once per campaign (its persist hook calls
``store_drafted``); the owner's edit replaces them (``source = owner``) and is recorded as an event.
Companies already checked keep their verdicts; a criterion they were not checked against shows as unknown.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from paralax.agents.qualifier.fit import (
    MAX_TEXT,
    MUST,
    PREF,
    criteria_list,
    criteria_summary,
)
from paralax.core.clock import Clock
from paralax.db.events import record_event

KEY = "ranking_criteria"
GOOD_TARGET_MAX = 1000  # the brief's "What makes a good target?" box
MAX_PER_KIND_OWNER = 8  # the owner's edit form


def current(campaign: Any) -> dict[str, Any] | None:
    raw = (getattr(campaign, "options", None) or {}).get(KEY) if campaign is not None else None
    return dict(raw) if isinstance(raw, Mapping) else None


def good_target(brief: Any) -> str:
    """The owner's own words on what makes a good target (brief ``limits.good_target``)."""
    if brief is None:
        return ""
    return str((brief.limits or {}).get("good_target") or "").strip()


def store_drafted(session: Session, campaign: Any, criteria: Mapping[str, Any], *, clock: Clock) -> bool:
    """Store the Qualifier's draft unless the campaign already has criteria (first writer wins). On Postgres
    the campaign row is locked first so two parallel jobs cannot both write; SQLite serialises writers."""
    session.flush()
    session.refresh(campaign, attribute_names=["options"], with_for_update=True)
    if current(campaign) is not None:
        return False
    campaign.options = {**(campaign.options or {}), KEY: dict(criteria)}
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="ranking_criteria.set",
        actor_type="agent",
        actor_id="qualifier",
        campaign_id=campaign.id,
        payload={
            "must_haves": [c["text"] for c in criteria.get("must_haves") or []],
            "preferences": [c["text"] for c in criteria.get("preferences") or []],
            "source": criteria.get("source") or "drafted",
        },
        clock=clock,
    )
    session.flush()
    return True


def _lines(text: str, label: str) -> list[str]:
    out: list[str] = []
    for raw in str(text or "").splitlines():
        t = " ".join(raw.split()).strip(" -*•")
        if not t:
            continue
        if len(t) > MAX_TEXT:
            raise ValueError(f"Keep each {label} under {MAX_TEXT} characters (one is {len(t)}).")
        if t.casefold() not in {x.casefold() for x in out}:
            out.append(t)
    if len(out) > MAX_PER_KIND_OWNER:
        raise ValueError(f"List at most {MAX_PER_KIND_OWNER} {label}s, one per line.")
    return out


def set_owner_criteria(
    session: Session,
    campaign: Any,
    *,
    must_haves: str,
    preferences: str,
    user_id: str,
    clock: Clock,
) -> dict[str, Any]:
    """The owner's own criteria (one per line). Keeps the evidence hint of a line that did not change.
    Raises ``ValueError`` with a plain message when a line is too long or there are too many."""
    must = _lines(must_haves, "must-have")
    pref = _lines(preferences, "preference")
    before = current(campaign) or {}
    hints = {(c["kind"], c["text"].casefold()): c.get("evidence") or "" for c in criteria_list(before)}
    stored = {
        "must_haves": [
            {"text": t, "evidence": hints.get((MUST, t.casefold()), ""), "by": "owner"} for t in must
        ],
        "preferences": [
            {"text": t, "evidence": hints.get((PREF, t.casefold()), ""), "by": "owner"} for t in pref
        ],
        "drafted_at": before.get("drafted_at") or clock.now().isoformat(),
        "edited_at": clock.now().isoformat(),
        "source": "owner",
        "owner_words": before.get("owner_words") or "",
        "brief_version": before.get("brief_version"),
        "ai_drafted": bool(before.get("ai_drafted")),
    }
    campaign.options = {**(campaign.options or {}), KEY: stored}
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="ranking_criteria.owner_edited",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={
            "from": {
                "must_haves": [c["text"] for c in before.get("must_haves") or []],
                "preferences": [c["text"] for c in before.get("preferences") or []],
            },
            "to": {"must_haves": must, "preferences": pref},
        },
        clock=clock,
    )
    session.flush()
    from paralax.services.agent_chat import post_update

    post_update(
        session, agent="qualifier", campaign_id=campaign.id, body=criteria_summary(stored), clock=clock
    )
    return stored


# ------------------------------------------------------------------------------------------ views

SOURCE_WORDS = {
    "drafted": "Drafted by Hana from the approved brief",
    "owner": "Set by you",
}
VERDICT_WORDS = {"meets": "meets", "fails": "fails", "unknown": "unknown"}
VERDICT_MARKS = {"meets": "✓", "fails": "✗", "unknown": "?"}


def card_view(campaign: Any, brief: Any = None) -> dict[str, Any]:
    """For the campaign page's "Ranking criteria" card."""
    c = current(campaign)
    items = criteria_list(c)
    must = [x for x in items if x["kind"] == MUST]
    pref = [x for x in items if x["kind"] == PREF]
    return {
        "set": c is not None,
        "must_haves": must,
        "preferences": pref,
        "source": SOURCE_WORDS.get(str((c or {}).get("source") or ""), ""),
        "drafted_at": (c or {}).get("edited_at") or (c or {}).get("drafted_at") or "",
        "owner_words": good_target(brief) or (c or {}).get("owner_words") or "",
        "must_text": "\n".join(x["text"] for x in must),
        "pref_text": "\n".join(x["text"] for x in pref),
    }


def fit_view(scores: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The fit line for one company on the target list: meets / fails / unknown per criterion, and the
    may-have-closed flag with its reason."""
    fit = (scores or {}).get("fit")
    if not isinstance(fit, Mapping):
        return None
    parts = []
    if fit.get("must_total"):
        parts.append(f"must-haves {fit.get('must_met', 0)} of {fit['must_total']} met")
    if fit.get("preferences_total"):
        parts.append(f"preferences {fit.get('preferences_met', 0)} of {fit['preferences_total']} met")
    unknown = sum(1 for e in fit.get("criteria") or [] if e.get("verdict") == "unknown")
    if unknown:
        parts.append(f"{unknown} unknown")
    st = fit.get("still_trading") or {}
    return {
        "line": " · ".join(parts),
        "criteria": [  # not "items": Jinja would read dict.items
            {
                "kind": "Must-have" if e.get("kind") == MUST else "Preference",
                "text": e.get("text") or "",
                "verdict": e.get("verdict") or "unknown",
                "mark": VERDICT_MARKS.get(str(e.get("verdict")), "?"),
                "verdict_word": VERDICT_WORDS.get(str(e.get("verdict")), "unknown"),
                "why": e.get("why") or "",
            }
            for e in fit.get("criteria") or []
            if isinstance(e, Mapping)
        ],
        "may_have_closed": str(st.get("why") or "unclear") if st.get("verdict") == "unclear" else "",
        "trading": str(st.get("why") or "") if st.get("verdict") == "trading" else "",
    }
