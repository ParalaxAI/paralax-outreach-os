"""Store a lead's channel plan as data: one ``sequences`` row per lead (``plan.kind == "channel_plan"``),
plus a ``decision_log`` entry with the rule ids (CS-039) and a ``channel_strategist.planned`` event. Adds and
flushes; the caller commits.

Idempotent: the same plan content keeps its row (only ``not_before`` is refreshed); a changed plan cancels
the old row and stores ``version + 1``. Changes after approval that are not safety reductions are proposals
(CS-035); a first plan and re-plans before any send are within defaults.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import DecisionLog, Sequence

AGENT = "channel_strategist"
KIND = "channel_plan"
_VOLATILE = ("not_before", "planned_at", "sequence_id", "version")


def _stable(plan: Mapping[str, Any]) -> str:
    def strip(v: Any) -> Any:
        if isinstance(v, Mapping):
            return {k: strip(x) for k, x in v.items() if k not in _VOLATILE}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v

    return hashlib.sha256(json.dumps(strip(plan), sort_keys=True, default=str).encode()).hexdigest()


def current_plan_row(session: Session, lead_id: str) -> Sequence | None:
    rows = session.scalars(
        select(Sequence)
        .where(Sequence.lead_id == lead_id, Sequence.status.in_(("active", "paused")))
        .order_by(Sequence.created_at.desc())
    ).all()
    return next((r for r in rows if (r.plan or {}).get("kind") == KIND), None)


def persist_plan(
    session: Session,
    plan: Mapping[str, Any],
    *,
    clock: Clock,
    playbook_version_id: str | None = None,
    log_decision: bool = True,
) -> Sequence:
    lead_id = str(plan["lead_id"])
    digest = _stable(plan)
    row = current_plan_row(session, lead_id)
    status = "active" if plan.get("decision") == "plan" else "paused"
    if row is not None and (row.plan or {}).get("content_sha256") == digest:
        data = dict(row.plan)
        data["first_touch"] = plan.get("first_touch")
        row.plan = data
        row.status = status
        session.flush()
        return row
    version = 1
    if row is not None:
        version = int((row.plan or {}).get("version") or 1) + 1
        row.status = "cancelled"
    data = {**dict(plan), "kind": KIND, "version": version, "content_sha256": digest}
    new = Sequence(lead_id=lead_id, plan=data, current_step=0, status=status)
    session.add(new)
    session.flush()
    first = (plan.get("first_touch") or {}).get("channel")
    rule_ids = sorted({str(r.get("rule_id")) for r in plan.get("reasons") or [] if r.get("rule_id")})
    if log_decision:
        _log(session, plan, lead_id, first, rule_ids, playbook_version_id)
    record_event(
        session,
        entity_type="lead",
        entity_id=lead_id,
        type="channel_strategist.planned",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=plan.get("campaign_id"),
        payload={
            "sequence_id": new.id,
            "version": version,
            "decision": plan.get("decision"),
            "first_touch": first,
            "channels": plan.get("channels"),
            "single_channel_flag": plan.get("single_channel_flag"),
            "single_channel_by_brief": plan.get("single_channel_by_brief"),
        },
        clock=clock,
    )
    session.flush()
    return new


def _log(
    session: Session,
    plan: Mapping[str, Any],
    lead_id: str,
    first: str | None,
    rule_ids: list[str],
    playbook_version_id: str | None,
) -> None:
    reasoning = "; ".join(f"[{r.get('rule_id')}] {r.get('text')}" for r in plan.get("reasons") or [])
    session.add(
        DecisionLog(
            agent=AGENT,
            campaign_id=plan.get("campaign_id"),
            lead_id=lead_id,
            company_id=plan.get("company_id"),
            inputs_summary=json.dumps(
                {
                    "brief_channels": plan.get("brief_channels"),
                    "owner_switches_read": plan.get("owner_switches_read"),
                    "evidence_level": plan.get("evidence_level"),
                },
                default=str,
            )[:2000],
            options_considered=[r.get("channel") for r in plan.get("channel_rows") or []],
            choice=(
                f"first touch {first}; order {plan.get('channels')}"
                if first
                else f"no send: {plan.get('blocked_reason')}"
            )[:2000],
            reasoning=reasoning[:4000] + (f" [rules: {', '.join(rule_ids)}]" if rule_ids else ""),
            confidence=0.9 if first else 1.0,
            kind="within_defaults",
            playbook_version_id=playbook_version_id,
        )
    )


def persist(
    session: Session, output: Mapping[str, Any], *, clock: Clock, playbook_version_id: str | None = None
) -> dict[str, Any]:
    """The agent job's after-run write: every live plan in ``output["plans"]``. The job already logged each
    choice (``LoggedDecision``), so no second decision_log row is written here."""
    ids = []
    for plan in output.get("plans") or []:
        row = persist_plan(
            session, plan, clock=clock, playbook_version_id=playbook_version_id, log_decision=False
        )
        ids.append(row.id)
    return {"sequence_ids": ids}
