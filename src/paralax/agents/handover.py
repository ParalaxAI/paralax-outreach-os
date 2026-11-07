"""Handover checks between agents (SOP: each agent verifies its input before using it).

``check_handover`` runs the receiving agent's acceptance check on what the previous agent handed over and
records a ``HandoverCheck`` row. ``rejection_rate`` is the sender's SOP quality score (lower is better).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import HandoverCheck

# check_fn() returns: True/False, (passed, reasons), or a list of failure reasons (empty = passed).
CheckFn = Callable[[], Any]


def _normalise(outcome: Any) -> tuple[bool, list[str]]:
    if isinstance(outcome, bool):
        return outcome, [] if outcome else ["rejected"]
    if isinstance(outcome, tuple) and len(outcome) == 2 and isinstance(outcome[0], bool):
        return outcome[0], [str(r) for r in (outcome[1] or [])]
    if isinstance(outcome, list | tuple | set):
        reasons = [str(r) for r in outcome]
        return not reasons, reasons
    raise TypeError(
        f"handover check returned {type(outcome).__name__}; expected bool, (bool, reasons) or list"
    )


def check_handover(
    session: Session,
    *,
    from_agent: str,
    to_agent: str,
    subject_type: str,
    subject_id: str,
    check_fn: CheckFn,
    clock: Clock,
) -> bool:
    """Run ``check_fn`` and record the result. A check that raises counts as a rejection (fail closed)."""
    try:
        passed, reasons = _normalise(check_fn())
    except Exception as exc:  # noqa: BLE001 - recorded, never swallowed silently
        passed, reasons = False, [f"check_error:{type(exc).__name__}: {exc}"[:300]]
    row = HandoverCheck(
        from_agent=from_agent,
        to_agent=to_agent,
        subject_type=subject_type,
        subject_id=subject_id,
        passed=passed,
        reasons=reasons,
    )
    session.add(row)
    session.flush()
    record_event(
        session,
        entity_type=subject_type,
        entity_id=subject_id,
        type="handover.checked",
        actor_type="agent",
        actor_id=to_agent,
        payload={"from": from_agent, "to": to_agent, "passed": passed, "reasons": reasons},
        clock=clock,
    )
    return passed


def rejection_rate(session: Session, agent: str) -> float | None:
    """Share of ``agent``'s handovers the next agent rejected. None when nothing was checked yet."""
    base = select(func.count(HandoverCheck.id)).where(HandoverCheck.from_agent == agent)
    total = int(session.scalar(base) or 0)
    if not total:
        return None
    failed = int(session.scalar(base.where(HandoverCheck.passed.is_(False))) or 0)
    return failed / total


def quality_score(session: Session, agent: str) -> float | None:
    """1 - rejection_rate: the SOP handover quality score."""
    r = rejection_rate(session, agent)
    return None if r is None else 1.0 - r
