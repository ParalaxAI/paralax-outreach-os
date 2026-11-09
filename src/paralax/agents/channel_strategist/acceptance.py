"""Agent 7's acceptance rule for the Channel Strategist's handover ([S1] §6): every channel in the plan, and
every touch, names the contact detail it needs (CS-003), from the fixed list; a touch is a send only on a
verified contact point (CS-004). Recorded as a ``HandoverCheck`` (channel_strategist -> contact_finder).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from paralax.agents.channel_strategist.engine import NEEDS_DETAIL_VALUES
from paralax.agents.handover import check_handover
from paralax.core.clock import Clock

FROM_AGENT = "channel_strategist"


def plan_acceptance_problems(plan: Mapping[str, Any], session: Session | None = None) -> list[str]:
    problems: list[str] = []
    for r in plan.get("channel_rows") or []:
        if r.get("needs_detail") not in NEEDS_DETAIL_VALUES:
            problems.append(f"channel {r.get('channel')} names no valid needs_detail")
    ready = set(plan.get("channels") or [])
    for t in plan.get("sequence") or []:
        if t.get("needs_detail") not in NEEDS_DETAIL_VALUES:
            problems.append(f"touch {t.get('step')} names no valid needs_detail")
        if t.get("channel") not in ready:
            problems.append(f"touch {t.get('step')} on {t.get('channel')}, which has no verified detail")
        if session is not None and t.get("status") == "ready":
            from paralax.db.models import ContactPoint

            cp = session.get(ContactPoint, t.get("contact_point_id")) if t.get("contact_point_id") else None
            if cp is None or cp.verification != "verified" or cp.erased_at is not None:
                problems.append(f"touch {t.get('step')} points at a contact that is not verified")
    ft = plan.get("first_touch") or {}
    if ft and ft.get("channel") not in (plan.get("brief_channels") or []):
        problems.append(f"first touch on {ft.get('channel')}, which the brief does not tick")
    return problems


def check_plan_handover(session: Session, plan: Mapping[str, Any], *, clock: Clock) -> bool:
    return check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent="contact_finder",
        subject_type="lead",
        subject_id=str(plan.get("lead_id") or ""),
        check_fn=lambda: plan_acceptance_problems(plan, session),
        clock=clock,
    )
