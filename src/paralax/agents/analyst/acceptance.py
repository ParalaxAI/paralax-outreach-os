"""The Analyst's handover acceptance rule (founders, [S1] Agent 12): every number traces to a log entry, and a
review is one page with at most one Gate 4 proposal of one variable that touches nothing locked. Recorded as a
``HandoverCheck`` (analyst -> owner) on each review."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from paralax.agents.analyst import engine as en
from paralax.agents.handover import check_handover
from paralax.core.clock import Clock


def review_acceptance_problems(review: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    trig = review.get("trigger") or {}
    if trig.get("kind") not in en.TRIGGER_KINDS:
        problems.append(f"review not started by a result trigger ({trig.get('kind')!r})")
    for c in review.get("kpis") or []:
        if c.get("status") == "not_measurable":
            if not c.get("missing_events"):
                problems.append(f"{c.get('key')}: not measurable without naming the missing event")
            if c.get("value") is not None:
                problems.append(f"{c.get('key')}: a value shown for a KPI that is not measurable")
            continue
        if c.get("numerator") is None or c.get("denominator") is None:
            problems.append(f"{c.get('key')}: a number without numerator and denominator")
        if c.get("event_ids_sample") is None:
            problems.append(f"{c.get('key')}: no event ids")
    prop = review.get("proposal")
    if prop:
        missing = [k for k in en.PROPOSAL_FIELDS if k not in prop]
        if missing:
            problems.append(f"proposal lacks {missing}")
        if len(prop.get("variables") or []) != 1:
            problems.append("proposal changes more than one variable")
        if en.lock_reason(str(prop.get("default_key"))):
            problems.append(f"proposal touches a locked key {prop.get('default_key')}")
    return problems


def check_review_handover(
    session: Session, review: Mapping[str, Any], *, review_event_id: str, clock: Clock
) -> bool:
    return check_handover(
        session,
        from_agent="analyst",
        to_agent="owner",
        subject_type="event",
        subject_id=review_event_id,
        check_fn=lambda: review_acceptance_problems(review),
        clock=clock,
    )
