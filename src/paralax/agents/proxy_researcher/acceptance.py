"""Handover acceptance: what Agent 5 (Report Builder) requires from Agent 4 (PR-044, SOP Agent 5 rule).

Every P1/P2 company must have >= 1 MEASURED result with evidence, comparable, run the same way as its peers
(the same metric measured for at least one other company in the campaign). Companies that fail are listed
with the reason and re-queued, never handed over with a placeholder.

Reasons: ``no_finding`` | ``not_measured`` | ``not_comparable`` | ``no_evidence`` | ``no_peer_comparison``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock

FROM_AGENT, TO_AGENT = "proxy_researcher", "report_builder"


def _ev_count(f: Mapping[str, Any]) -> int:
    ev = f.get("evidence")
    if isinstance(ev, list | tuple):
        return len(ev)
    return int(ev or 0)


def finding_reason(f: Mapping[str, Any]) -> str | None:
    """None when this finding satisfies the rule on its own (before the peer check)."""
    if f.get("kind") != "measured":
        return "not_measured"
    extra = f.get("extra") if isinstance(f.get("extra"), Mapping) else {}
    if f.get("comparable", extra.get("comparable", True)) is False:
        return "not_comparable"
    if _ev_count(f) < 1:
        return "no_evidence"
    return None


def company_completeness(findings: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not findings:
        return {"complete": False, "reason": "no_finding"}
    reasons = [finding_reason(f) for f in findings]
    if any(r is None for r in reasons):
        return {"complete": True, "reason": None}
    order = ("no_evidence", "not_comparable", "not_measured")
    worst = next((r for r in order if r in reasons), reasons[0])
    return {"complete": False, "reason": worst}


def handover_check(
    p1_p2: Iterable[str],
    findings_by_company: Mapping[str, Sequence[Mapping[str, Any]] | Mapping[str, Any]],
    *,
    require_peer_metric: bool = False,
) -> dict[str, Any]:
    """PR-044. ``findings_by_company[cid]`` is a list of findings (or one finding)."""
    ids = list(dict.fromkeys(p1_p2))
    norm: dict[str, list[Mapping[str, Any]]] = {}
    for cid in ids:
        v = findings_by_company.get(cid)
        norm[cid] = [v] if isinstance(v, Mapping) else list(v or [])
    metric_companies: dict[str, set[str]] = {}
    for cid, fs in findings_by_company.items():
        for f in [fs] if isinstance(fs, Mapping) else list(fs or []):
            if finding_reason(f) is None:
                metric_companies.setdefault(str(f.get("metric") or f.get("metric_key") or ""), set()).add(cid)
    complete: list[str] = []
    incomplete: dict[str, str] = {}
    for cid in ids:
        state = company_completeness(norm[cid])
        if state["complete"] and require_peer_metric:
            ok = [
                f
                for f in norm[cid]
                if finding_reason(f) is None
                and len(metric_companies.get(str(f.get("metric") or f.get("metric_key") or ""), set())) >= 2
            ]
            if not ok:
                state = {"complete": False, "reason": "no_peer_comparison"}
        if state["complete"]:
            complete.append(cid)
        else:
            incomplete[cid] = state["reason"]
    return {
        "handover_allowed": not incomplete and bool(ids),
        "complete": complete,
        "incomplete": incomplete,
        "re_queue": list(incomplete),
        "share_complete": (len(complete) / len(ids)) if ids else None,
    }


def p1_p2_campaign_companies(session: Session, campaign_id: str) -> list[Any]:
    from paralax.db.models import CampaignCompany

    return list(
        session.scalars(
            select(CampaignCompany).where(
                CampaignCompany.campaign_id == campaign_id, CampaignCompany.priority.in_((1, 2))
            )
        )
    )


def campaign_findings(session: Session, campaign_id: str) -> dict[str, list[dict[str, Any]]]:
    """company_id -> finding dicts (kind, metric, comparable, evidence count) from the database."""
    from paralax.db.models import Evidence, Finding

    rows = list(session.scalars(select(Finding).where(Finding.campaign_id == campaign_id)))
    ev_counts: dict[str, int] = {}
    if rows:
        for ev in session.scalars(select(Evidence).where(Evidence.finding_id.in_([r.id for r in rows]))):
            ev_counts[ev.finding_id] = ev_counts.get(ev.finding_id, 0) + 1
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        extra = r.extra or {}
        out.setdefault(r.company_id, []).append(
            {
                "id": r.id,
                "kind": r.kind,
                "metric": r.metric_key,
                "method": r.method,
                "comparable": extra.get("comparable", True),
                "evidence": ev_counts.get(r.id, 0),
            }
        )
    return out


def check_campaign(session: Session, campaign_id: str) -> dict[str, Any]:
    """The Agent 5 acceptance check on the stored findings (keyed by campaign_company_id)."""
    ccs = p1_p2_campaign_companies(session, campaign_id)
    by_company = campaign_findings(session, campaign_id)
    res = handover_check([cc.company_id for cc in ccs], by_company, require_peer_metric=len(ccs) > 1)
    cc_of = {cc.company_id: cc.id for cc in ccs}
    res["complete"] = [cc_of[c] for c in res["complete"]]
    res["incomplete"] = {cc_of[c]: r for c, r in res["incomplete"].items()}
    res["re_queue"] = list(res["incomplete"])
    return res


def record_handover(session: Session, campaign_id: str, *, clock: Clock) -> dict[str, Any]:
    """Run the check and record a ``HandoverCheck`` row (agents.handover); returns the check result."""
    from paralax.agents.handover import check_handover

    holder: dict[str, Any] = {}

    def fn() -> tuple[bool, list[str]]:
        holder.update(check_campaign(session, campaign_id))
        reasons = [f"{cc}:{r}" for cc, r in holder["incomplete"].items()]
        if not holder.get("complete") and not holder.get("incomplete"):
            reasons.append("no P1/P2 companies")
        return bool(holder["handover_allowed"]), reasons

    check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent=TO_AGENT,
        subject_type="campaign",
        subject_id=campaign_id,
        check_fn=fn,
        clock=clock,
    )
    return holder
