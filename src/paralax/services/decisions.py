"""Gate 4 (SOP): decision proposals, their approvals, approved defaults (policies) and decision-quality KPIs.

- ``propose`` turns a ``ProposedDecision`` into a ``Decision``:
    * a LOCKED default key (guardrail) is auto-rejected (``locked_rule``) and gets NO approval: §3a says a
      guardrail breach cannot even be proposed;
    * a key already covered by an active policy with the same value is auto-approved (``policy:<id>``);
    * otherwise a pending ``Approval(kind="decision")`` with a hashed snapshot goes to the approval queue.
- Approving (``decide_decision`` or the generic ``decide_approval``) marks the decision approved, optionally
  widens it to a segment / campaign / global ``Policy``, and resumes jobs waiting on ``decision:<id>``.
  Rejecting resumes them too: the handler reads the decision status and falls back to the default.

Callers own the transaction: nothing here commits.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import ProposedDecision
from paralax.agents.defaults import POLICY_SCOPE_KEYS, EffectiveDefaults, effective_defaults
from paralax.agents.knowledge import KnowledgeBase, KnowledgeBaseNotFound, key_matches
from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event
from paralax.db.models import Approval, Decision, Policy, User
from paralax.services.campaigns import (
    ApprovalError,
    ApprovalNotFound,
    canonical_json,
    decide_approval,
    register_approval_effect,
    register_subject_hasher,
    sha256_hex,
)

# Guardrails (spec §4 locked rules, PROJECT_CONTEXT §3). Exact keys, plus whole namespaces below.
LOCKED_KEYS: frozenset[str] = frozenset(
    {
        "content.no_links_first_touch",
        "content.no_booking_ask_first_touch",
        "content.require_measured_finding",
        "content.names_correct",
        "content.unique_within_company",
        "content.no_empty_fields",
        "content.no_other_company_named",
        "health.platform_limit",
        "health.kill_switch",
        "decisions.non_default_needs_approval",
    }
)
LOCKED_PREFIXES: tuple[str, ...] = (
    "campaign.",  # owner switches (services.campaign_options): never agent-proposable
    # sending limits (services.campaign_limits): only the owner sets them, in the Sending limits card
    "account.limits",
    "limits.",
    "evidence.",
    "dnc.",
    "compliance.",
    "target.",
    "platform_limit.",
    "suppression.",
    "kill_switch.",
    "locked_reference.",
)
WIDEN_SCOPES = ("segment", "campaign", "global")
_WIDEN_NOTE = re.compile(r"(?im)^\s*widen\s*[:=]\s*(segment|campaign|global)\b")


class DecisionError(ApprovalError):
    pass


def is_locked_key(key: str, *, extra: Iterable[str] = ()) -> bool:
    if key in LOCKED_KEYS:
        return True
    if any(key.startswith(p) or key == p.rstrip(".") for p in LOCKED_PREFIXES):
        return True
    return key_matches(key, extra)


# --------------------------------------------------------------------------------------------- snapshot


def decision_snapshot(d: Decision) -> dict[str, Any]:
    return {
        "agent": d.agent,
        "campaign_id": d.campaign_id,
        "scope_type": d.scope_type,
        "scope_ref": d.scope_ref or {},
        "default_key": d.default_key,
        "default_value": d.default_value,
        "proposed_value": d.proposed_value,
        "reasoning": d.reasoning or "",
        "evidence_finding_ids": list(d.evidence_finding_ids or []),
        "expected_effect": d.expected_effect or "",
        "cost_estimate": d.cost_estimate or "",
        "risk": d.risk or "",
        "confidence": float(d.confidence),
    }


def decision_hash(d: Decision) -> str:
    return sha256_hex(canonical_json(decision_snapshot(d)))


def _subject_hash(session: Session, subject_id: str) -> str | None:
    d = session.get(Decision, subject_id)
    return decision_hash(d) if d is not None else None


register_subject_hasher("decision", _subject_hash)


def scope_facts(scope_ref: Mapping[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (scope_ref or {}).items() if k in POLICY_SCOPE_KEYS}


# --------------------------------------------------------------------------------------------- propose


def _same(a: Any, b: Any) -> bool:
    return canonical_json(a) == canonical_json(b)


def _load_kb(agent: str) -> KnowledgeBase | None:
    try:
        return KnowledgeBase.load(agent)
    except KnowledgeBaseNotFound:
        return None


def propose(
    session: Session,
    *,
    agent: str,
    proposal: ProposedDecision,
    campaign_id: str | None,
    job_id: str | None = None,
    clock: Clock | None = None,
    decision_log_id: str | None = None,
    defaults: EffectiveDefaults | None = None,
    locked_keys: Iterable[str] | None = None,
    kb: KnowledgeBase | None = None,
) -> Decision:
    """Create the Decision (and, if it needs a human, its pending approval). Idempotent per job: the same
    job proposing the same key/scope/value again gets the existing Decision back."""
    from paralax.db.models import DecisionLog

    clock = clock or SystemClock()
    if job_id:
        for d in session.scalars(
            select(Decision).where(
                Decision.job_id == job_id,
                Decision.agent == agent,
                Decision.default_key == proposal.default_key,
                Decision.scope_type == proposal.scope_type,
            )
        ):
            if _same(d.scope_ref or {}, proposal.scope_ref or {}) and _same(
                d.proposed_value, proposal.proposed_value
            ):
                return d

    if defaults is None or locked_keys is None:
        kb = kb or _load_kb(agent)
    if defaults is None:
        defaults = effective_defaults(
            session, agent, campaign_id=campaign_id, scope=scope_facts(proposal.scope_ref), kb=kb
        )
    extra_locked = set(locked_keys) if locked_keys is not None else set(kb.locked_keys if kb else ())

    d = Decision(
        decision_log_id=decision_log_id,
        agent=agent,
        job_id=job_id,
        campaign_id=campaign_id,
        scope_type=proposal.scope_type,
        scope_ref=dict(proposal.scope_ref or {}),
        default_key=proposal.default_key,
        default_value=defaults.default_value(proposal.default_key),
        proposed_value=proposal.proposed_value,
        reasoning=proposal.reasoning,
        evidence_finding_ids=list(proposal.evidence_finding_ids or []),
        expected_effect=proposal.expected_effect,
        cost_estimate=(proposal.cost_estimate or "")[:200],
        risk=proposal.risk,
        confidence=float(proposal.confidence),
        status="pending",
    )
    session.add(d)
    session.flush()

    def event(type_: str, payload: dict[str, Any]) -> None:
        record_event(
            session,
            entity_type="decision",
            entity_id=d.id,
            type=type_,
            actor_type="system" if type_ != "decision.proposed" else "agent",
            actor_id=agent,
            campaign_id=campaign_id,
            payload={"default_key": d.default_key, **payload},
            job_id=job_id,
            clock=clock,
        )

    event("decision.proposed", {"scope_type": d.scope_type, "proposed_value": d.proposed_value})

    if is_locked_key(proposal.default_key, extra=extra_locked):
        d.status = "rejected"
        if decision_log_id:
            log_row = session.get(DecisionLog, decision_log_id)
            if log_row is not None:
                log_row.kind = "blocked"
        event("decision.auto_rejected", {"reason": "locked_rule"})
        session.flush()
        return d

    policy_id = defaults.policy_for(proposal.default_key)
    if policy_id and _same(defaults.get(proposal.default_key), proposal.proposed_value):
        d.status = "approved"
        event("decision.auto_approved", {"basis": f"policy:{policy_id}", "policy_id": policy_id})
        session.flush()
        return d

    snap = decision_snapshot(d)
    approval = Approval(
        kind="decision",
        campaign_id=campaign_id,
        subject_type="decision",
        subject_id=d.id,
        snapshot=snap,
        snapshot_hash=sha256_hex(canonical_json(snap)),
        status="pending",
        requested_by=agent,
    )
    session.add(approval)
    session.flush()
    d.approval_id = approval.id
    record_event(
        session,
        entity_type="approval",
        entity_id=approval.id,
        type="approval.requested",
        actor_type="agent",
        actor_id=agent,
        campaign_id=campaign_id,
        payload={"kind": "decision", "decision_id": d.id, "default_key": d.default_key},
        job_id=job_id,
        clock=clock,
    )
    session.flush()
    return d


def decision_basis(session: Session, decision: Decision) -> str:
    """How a decision got its status: ``approval:<id>``, ``policy:<id>``, ``locked_rule`` or ``pending``."""
    from paralax.db.models import Event

    if decision.approval_id:
        return f"approval:{decision.approval_id}"
    ev = session.scalars(
        select(Event)
        .where(
            Event.entity_id == decision.id,
            Event.type.in_(("decision.auto_approved", "decision.auto_rejected")),
        )
        .order_by(Event.occurred_at.desc())
    ).first()
    if ev is None:
        return "pending"
    return ev.payload.get("basis") or ev.payload.get("reason") or ev.type


# --------------------------------------------------------------------------------------------- policies


def _validate_widen(
    decision: Decision, widen_to: str, scope_filter: Mapping[str, Any] | None
) -> dict[str, Any]:
    if widen_to not in WIDEN_SCOPES:
        raise DecisionError(f"widen_to must be one of {WIDEN_SCOPES}")
    if is_locked_key(decision.default_key):
        raise DecisionError("A locked rule cannot become a policy.")
    if widen_to in ("segment", "campaign") and not decision.campaign_id:
        raise DecisionError(f"This decision has no campaign; it cannot be widened to a {widen_to}.")
    if widen_to != "segment":
        return {}
    if scope_filter:
        sf = dict(scope_filter)
    else:  # derived from the decision's own scope; a single lead is not a segment
        sf = {k: v for k, v in scope_facts(decision.scope_ref).items() if k != "lead_id"}
    bad = sorted(set(sf) - POLICY_SCOPE_KEYS)
    if bad:
        raise DecisionError(f"Unknown segment keys {bad}; use {sorted(POLICY_SCOPE_KEYS)}.")
    if not sf:
        raise DecisionError("A segment policy needs a scope filter (e.g. priority, industry_id, channel).")
    return sf


def widen_to_policy(
    session: Session,
    decision: Decision,
    *,
    widen_to: str,
    scope_filter: Mapping[str, Any] | None = None,
    user: User | None,
    clock: Clock,
) -> Policy:
    """Save an approved decision as an approved default. Idempotent for the same decision and scope."""
    if decision.status != "approved":
        raise DecisionError("Only an approved decision can be widened to a policy.")
    sf = _validate_widen(decision, widen_to, scope_filter)
    campaign_id = None if widen_to == "global" else decision.campaign_id
    for p in session.scalars(
        select(Policy).where(Policy.source_decision_id == decision.id, Policy.active.is_(True))
    ):
        if p.campaign_id == campaign_id and _same(p.scope_filter or {}, sf):
            return p
    policy = Policy(
        campaign_id=campaign_id,
        scope_filter=sf,
        default_key=decision.default_key,
        value=decision.proposed_value,
        source_decision_id=decision.id,
        active=True,
        created_by=user.id if user else None,
    )
    session.add(policy)
    session.flush()
    record_event(
        session,
        entity_type="policy",
        entity_id=policy.id,
        type="policy.created",
        actor_type="user" if user else "system",
        actor_id=user.id if user else "",
        campaign_id=decision.campaign_id,
        payload={
            "decision_id": decision.id,
            "default_key": decision.default_key,
            "value": decision.proposed_value,
            "scope": widen_to,
            "scope_filter": sf,
        },
        clock=clock,
    )
    return policy


def revoke_policy(
    session: Session, policy_id: str, *, user: User | str | None, clock: Clock | None = None
) -> Policy:
    clock = clock or SystemClock()
    policy = session.get(Policy, policy_id)
    if policy is None:
        raise DecisionError("Policy not found.")
    if policy.active:
        policy.active = False
        policy.revoked_at = clock.now()
        uid = user.id if isinstance(user, User) else (user or "")
        record_event(
            session,
            entity_type="policy",
            entity_id=policy.id,
            type="policy.revoked",
            actor_type="user" if uid else "system",
            actor_id=uid,
            campaign_id=policy.campaign_id,
            payload={"default_key": policy.default_key},
            clock=clock,
        )
        session.flush()
    return policy


# --------------------------------------------------------------------------------------------- deciding


def _on_decision_decided(
    session: Session, approval: Approval, decision: str, user: User, clock: Clock
) -> None:
    from paralax.orchestrator.queue import resume_waiting

    d = session.get(Decision, approval.subject_id)
    if d is None:
        raise DecisionError("The decision for this approval no longer exists.")
    if decision == "approved":
        if is_locked_key(d.default_key):
            raise DecisionError("A locked rule cannot be approved.")
        d.status = "approved"
        m = _WIDEN_NOTE.search(approval.notes or "")
        if m:
            widen_to_policy(session, d, widen_to=m.group(1).lower(), user=user, clock=clock)
    else:  # rejected or changes_requested: the job continues with the default
        d.status = "rejected"
    resumed = resume_waiting(session, f"decision:{d.id}", clock)
    record_event(
        session,
        entity_type="decision",
        entity_id=d.id,
        type="decision.decided",
        actor_type="user",
        actor_id=user.id,
        campaign_id=d.campaign_id,
        payload={"decision": decision, "status": d.status, "jobs_resumed": resumed},
        clock=clock,
    )


register_approval_effect("decision", _on_decision_decided)


def decide_decision(
    session: Session,
    decision_id: str,
    *,
    user: User,
    decision: str,
    widen_to: str | None = None,
    scope_filter: Mapping[str, Any] | None = None,
    notes: str = "",
    clock: Clock | None = None,
) -> Decision:
    """Approve/reject one decision through its approval (hash re-checked); optionally widen it."""
    clock = clock or SystemClock()
    d = session.get(Decision, decision_id)
    if d is None:
        raise ApprovalNotFound("Decision not found.")
    if d.approval_id is None:
        raise DecisionError(f"This decision was decided automatically ({decision_basis(session, d)}).")
    if widen_to is not None:
        if decision != "approved":
            raise DecisionError("Only an approval can be widened to a policy.")
        _validate_widen(d, widen_to, scope_filter)
    decide_approval(session, d.approval_id, user=user, decision=decision, notes=notes, clock=clock)
    if widen_to is not None:
        widen_to_policy(session, d, widen_to=widen_to, scope_filter=scope_filter, user=user, clock=clock)
    session.flush()
    return d


@dataclass
class BulkResult:
    decided: list[str]
    errors: dict[str, str]


def decide_decisions_bulk(
    session: Session,
    decision_ids: Iterable[str],
    *,
    user: User,
    decision: str,
    widen_to: str | None = None,
    scope_filter: Mapping[str, Any] | None = None,
    notes: str = "",
    clock: Clock | None = None,
) -> BulkResult:
    """Batch approval ("approve videos for all P1 companies"). Each item is checked on its own; an item that
    cannot be decided (stale, already decided, automatic) is reported and the rest still go through."""
    out = BulkResult(decided=[], errors={})
    for did in dict.fromkeys(decision_ids):
        try:
            decide_decision(
                session,
                did,
                user=user,
                decision=decision,
                widen_to=widen_to,
                scope_filter=scope_filter,
                notes=notes,
                clock=clock,
            )
            out.decided.append(did)
        except ApprovalError as exc:
            out.errors[did] = str(exc)
    return out


# --------------------------------------------------------------------------------------------- KPIs


def proposal_stats(session: Session, agent: str, campaign_id: str | None = None) -> dict[str, int]:
    """Counts of human-routed proposals (those with an approval) by status."""
    stmt = select(Decision.status).where(Decision.agent == agent, Decision.approval_id.is_not(None))
    if campaign_id is not None:
        stmt = stmt.where(Decision.campaign_id == campaign_id)
    counts = {"pending": 0, "approved": 0, "rejected": 0}
    for status in session.scalars(stmt):
        counts[status] = counts.get(status, 0) + 1
    return counts


def proposal_approval_rate(session: Session, agent: str, campaign_id: str | None = None) -> float | None:
    """Approved / (approved + rejected) over proposals a human decided. None until one has been decided."""
    c = proposal_stats(session, agent, campaign_id)
    decided = c["approved"] + c["rejected"]
    return c["approved"] / decided if decided else None
