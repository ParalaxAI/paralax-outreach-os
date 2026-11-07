"""Gate 7, decisions (Gate 4 of the SOP): every non-default action applied to a message needs an approved
decision for its scope, or an active policy (campaign or global) that covers the same key and value."""

from __future__ import annotations

from paralax.db.models import Decision
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "decisions"

_MISSING = object()


def _policy_covers(ctx: SendContext, d: Decision) -> bool:
    v = ctx.policies.get(d.default_key, _MISSING)
    return v is not _MISSING and v == d.proposed_value


def check(ctx: SendContext) -> list[GateBlock]:
    r: list[str] = []
    ids = ctx.message.applied_decision_ids or []
    if not isinstance(ids, list):
        return blocks(NAME, ["decisions:malformed_applied_decision_ids"])
    if ids and ctx.session is None:
        return blocks(NAME, ["decisions:no_session"])
    for did in ids:
        if not isinstance(did, str) or not did:
            r.append("decisions:malformed_decision_id")
            continue
        d = ctx.session.get(Decision, did)
        if d is None:
            r.append(f"decisions:unknown_decision:{did}")
            continue
        camp_id = ctx.campaign.id if ctx.campaign is not None else None
        if d.campaign_id and d.campaign_id != camp_id:
            r.append(f"decisions:other_campaign:{did}")
            continue
        ref = d.scope_ref or {}
        if d.scope_type == "lead" and ref.get("lead_id") not in (None, getattr(ctx.lead, "id", None)):
            r.append(f"decisions:out_of_scope:{did}")
            continue
        if d.scope_type == "company" and ref.get("company_id") not in (
            None,
            getattr(ctx.company, "id", None),
        ):
            r.append(f"decisions:out_of_scope:{did}")
            continue
        if d.status == "approved" or _policy_covers(ctx, d):
            continue
        r.append(f"decisions:not_approved:{did}")
    return blocks(NAME, r)
