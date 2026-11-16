"""Research plans (owner decision M1, PR-046): start, record, approve, auto-approve a re-plan, release.

    research.start ─(planner qualified)→ start_plan: plan row "planning" + agent.proxy_researcher {plan job}
    plan job → record_plan: plan stored + hashed →  Approval(kind="research_plan")  "pending"
                                              or →  auto-approved (a re-plan using only approved methods)
    approved → release_research: agent.proxy_researcher per P1/P2 company with the plan's id
    changes requested → a new plan version with the owner's notes as extra instructions
    rejected → research stays on hold

While the latest plan of a campaign is not approved, the pipeline holds the Proxy Researcher for that campaign
(``research_gate``). A campaign with no plan rows (planner not qualified: the pipeline records why) keeps the
industry-table behaviour.

Callers own the transaction: nothing here commits.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event
from paralax.db.models import (
    Approval,
    Campaign,
    CampaignCompany,
    Decision,
    EvalRun,
    PlaybookVersion,
    ResearchPlan,
    User,
)
from paralax.services.campaigns import (
    canonical_json,
    register_approval_effect,
    register_subject_hasher,
    sha256_hex,
)

AGENT = "proxy_researcher"
PLANNER_EVAL = "research_planner"  # EvalRun.agent for the planner skill of the Proxy Researcher
HOLD_STATES = ("planning", "pending", "rejected", "changes_requested", "failed")
AUTO_BASIS = "auto: methods already approved for this campaign"


def plan_hash(plan: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(plan or {}))


def _subject_hash(session: Session, subject_id: str) -> str | None:
    row = session.get(ResearchPlan, subject_id)
    return plan_hash(row.plan) if row is not None else None


register_subject_hasher("research_plan", _subject_hash)


def latest_plan(session: Session, campaign_id: str) -> ResearchPlan | None:
    return session.scalars(
        select(ResearchPlan)
        .where(ResearchPlan.campaign_id == campaign_id)
        .order_by(ResearchPlan.version.desc())
        .limit(1)
    ).first()


def approved_methods(session: Session, campaign_id: str, *, exclude_plan_id: str | None = None) -> set[str]:
    """Methods already approved for this campaign: those of its approved plans, plus methods whose Gate 4
    decision (``methods.enabled.<method>``) was approved for it."""
    out: set[str] = set()
    for row in session.scalars(
        select(ResearchPlan).where(ResearchPlan.campaign_id == campaign_id, ResearchPlan.status == "approved")
    ):
        if row.id != exclude_plan_id:
            out.update(str(m) for m in row.methods or [])
    for d in session.scalars(
        select(Decision).where(
            Decision.campaign_id == campaign_id,
            Decision.default_key.like("methods.enabled.%"),
            Decision.status == "approved",
        )
    ):
        out.add(d.default_key.split("methods.enabled.", 1)[1])
    return out


# ------------------------------------------------------------------------------------------- qualification


def planner_qualified(session: Session, model_config_hash: str, kb: Any = None) -> bool:
    """True when the Proxy Researcher's CURRENT knowledge base has a passing, full ``research_planner`` eval
    for this model config. Until then the pipeline keeps the industry table and records why."""
    from paralax.agents.knowledge import KnowledgeBase

    kb = kb or KnowledgeBase.load(AGENT)
    pv_ids = list(
        session.scalars(
            select(PlaybookVersion.id).where(
                PlaybookVersion.agent == AGENT, PlaybookVersion.content_hash == kb.content_hash
            )
        )
    )
    if not pv_ids:
        return False
    runs = session.scalars(
        select(EvalRun).where(
            EvalRun.agent == PLANNER_EVAL,
            EvalRun.playbook_version_id.in_(pv_ids),
            EvalRun.model_config_hash == model_config_hash,
            EvalRun.passed.is_(True),
        )
    ).all()
    return any(not (r.results or {}).get("partial") for r in runs)


def qualify_planner_for_tests(session: Session, clock: Clock, model_config_hash: str) -> None:
    """TEST QUALIFICATION, not a real eval: a passing ``research_planner`` EvalRun for the Proxy Researcher's
    current playbook version and the given model config (fakes only)."""
    from paralax.agents.knowledge import KnowledgeBase, register_version

    pv = register_version(session, KnowledgeBase.load(AGENT), clock)
    session.add(
        EvalRun(
            agent=PLANNER_EVAL,
            playbook_version_id=pv.id,
            model_config_hash=model_config_hash,
            score=1.0,
            passed=True,
            results={"test_qualification": True, "note": "fakes only; not a real eval"},
            run_at=clock.now(),
        )
    )
    session.flush()


# ------------------------------------------------------------------------------------------- lifecycle


def start_plan(
    session: Session,
    campaign_id: str,
    *,
    brief_id: str | None = None,
    instructions: str = "",
    requested_by: str = "pipeline",
    clock: Clock | None = None,
) -> ResearchPlan:
    """A new plan version in state ``planning`` and the Proxy Researcher job that writes it. Older plans
    still waiting (planning / pending) are superseded."""
    from paralax.orchestrator.queue import enqueue

    clock = clock or SystemClock()
    camp = session.get_one(Campaign, campaign_id)
    for old in session.scalars(
        select(ResearchPlan).where(
            ResearchPlan.campaign_id == campaign_id, ResearchPlan.status.in_(("planning", "pending"))
        )
    ):
        old.status = "superseded"
        if old.approval_id:
            ap = session.get(Approval, old.approval_id)
            if ap is not None and ap.status == "pending":
                ap.status = "superseded"
                ap.decided_at = clock.now()
    version = (
        session.scalar(select(func.max(ResearchPlan.version)).where(ResearchPlan.campaign_id == campaign_id))
        or 0
    ) + 1
    row = ResearchPlan(
        campaign_id=campaign_id,
        brief_id=brief_id or camp.approved_brief_id,
        version=version,
        status="planning",
        instructions=(instructions or "").strip()[:2000],
    )
    session.add(row)
    session.flush()
    job = enqueue(
        session,
        kind=f"agent.{AGENT}",
        payload={"input": {"plan_research": True, "research_plan_id": row.id}},
        idempotency_key=f"agent.{AGENT}:plan:{row.id}",
        campaign_id=campaign_id,
        clock=clock,
    )
    row.job_id = job.id
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign_id,
        type="research_plan.requested",
        actor_type="system" if requested_by == "pipeline" else "user",
        actor_id=requested_by,
        campaign_id=campaign_id,
        payload={"research_plan_id": row.id, "version": version, "has_instructions": bool(row.instructions)},
        clock=clock,
    )
    session.flush()
    return row


def record_plan(
    session: Session,
    plan_id: str,
    plan: dict[str, Any],
    *,
    planned_by: str,
    decision_ids: list[str] | None = None,
    proposed_methods: list[str] | None = None,
    clock: Clock | None = None,
) -> ResearchPlan:
    """Store the planner's plan; then either auto-approve it (a re-plan that only uses methods already
    approved for the campaign) or send it to the Approvals page."""
    clock = clock or SystemClock()
    row = session.get_one(ResearchPlan, plan_id)
    if row.status != "planning":  # superseded meanwhile: keep it for the record, ask nobody
        row.plan, row.planned_by = dict(plan), planned_by
        row.content_hash = plan_hash(row.plan)
        session.flush()
        return row
    plan = dict(plan)
    by_method = dict(zip(proposed_methods or [], decision_ids or [], strict=False))
    for nm in plan.get("new_methods") or []:
        if nm.get("method") in by_method:
            nm["decision_id"] = by_method[nm["method"]]
            d = session.get(Decision, by_method[nm["method"]])
            nm["decision_status"] = d.status if d is not None else "pending"
    methods = [str(m["method"]) for m in plan.get("methods") or []]
    row.plan, row.planned_by, row.methods = plan, planned_by, methods
    row.content_hash = plan_hash(plan)
    already = approved_methods(session, row.campaign_id, exclude_plan_id=row.id)
    earlier_approved = session.scalar(
        select(func.count(ResearchPlan.id)).where(
            ResearchPlan.campaign_id == row.campaign_id,
            ResearchPlan.status == "approved",
            ResearchPlan.id != row.id,
        )
    )
    new_pending = [nm for nm in plan.get("new_methods") or [] if nm.get("decision_status") != "approved"]
    if earlier_approved and methods and set(methods) <= already and not new_pending:
        row.status = "approved"
        row.basis = AUTO_BASIS
        row.decided_at = clock.now()
        record_event(
            session,
            entity_type="research_plan",
            entity_id=row.id,
            type="research_plan.auto_approved",
            actor_type="system",
            actor_id="research_planner",
            campaign_id=row.campaign_id,
            payload={"version": row.version, "methods": methods, "basis": AUTO_BASIS},
            clock=clock,
        )
        release_research(session, row, clock=clock)
        session.flush()
        return row
    approval = Approval(
        kind="research_plan",
        campaign_id=row.campaign_id,
        subject_type="research_plan",
        subject_id=row.id,
        snapshot=plan,
        snapshot_hash=row.content_hash,
        status="pending",
        requested_by=AGENT,
    )
    session.add(approval)
    session.flush()
    row.status = "pending"
    row.approval_id = approval.id
    record_event(
        session,
        entity_type="approval",
        entity_id=approval.id,
        type="approval.requested",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=row.campaign_id,
        payload={"kind": "research_plan", "research_plan_id": row.id, "version": row.version},
        clock=clock,
    )
    session.flush()
    return row


@dataclass
class Gate:
    hold: bool
    plan: ResearchPlan | None = None
    why: str = ""


def research_gate(session: Session, campaign_id: str) -> Gate:
    """May the Proxy Researcher run for this campaign now? No plan rows: yes (industry table). Otherwise only
    with an approved latest plan."""
    row = latest_plan(session, campaign_id)
    if row is None:
        return Gate(hold=False)
    if row.status == "approved":
        return Gate(hold=False, plan=row)
    if row.status == "superseded":  # a newer row exists only when latest_plan missed it; be safe
        return Gate(hold=True, plan=row, why="the research plan was superseded")
    return Gate(
        hold=True, plan=row, why=f"research plan version {row.version} is {row.status.replace('_', ' ')}"
    )


def early_exclusion(s: Session, cc: CampaignCompany) -> str | None:
    """QL-003 (locked): a do-not-target or existing-client company is excluded BEFORE any research is spent
    on it (and before any enquiry is sent). The Qualifier marks it excluded; the Proxy Researcher never
    sees it."""
    from paralax.agents.qualifier.scoring import Campaign as QCampaign
    from paralax.agents.qualifier.scoring import exclusion
    from paralax.db.models import Brief, Company

    company = s.get(Company, cc.company_id)
    camp = s.get(Campaign, cc.campaign_id)
    brief = s.get(Brief, camp.approved_brief_id) if camp is not None and camp.approved_brief_id else None
    if company is None:
        return None
    limits = dict(brief.limits or {}) if brief is not None else {}
    return exclusion(
        {
            "name": company.name,
            "name_ar": (company.external_ids or {}).get("name_ar"),
            "country": company.country or "AE",
        },
        QCampaign(
            industry="",
            offer_type="",
            problem="",
            do_not_target=tuple(str(x) for x in limits.get("do_not_target") or []),
            existing_clients=tuple(str(x) for x in limits.get("existing_clients") or []),
        ),
    )


RESEARCH_PRIORITY_BASE = 90  # below the default job priority (100): research jobs run before other work
RESEARCH_PRIORITY_STEPS = 10  # the ten most valuable companies get distinct slots; the rest share the last


def research_value(company: Any) -> float:
    """How worth researching first: bigger, reachable, visible companies. Mystery-shop enquiries are
    capped, so the order decides which companies get a real measurement. Only facts the Market Mapper
    recorded."""
    import math

    sig = dict(getattr(company, "size_signals", None) or {})
    sizes = [
        float(s["value"])
        for s in sig.get("signals") or []
        if isinstance(s, dict)
        and isinstance(s.get("value"), int | float)
        and not isinstance(s["value"], bool)
    ]
    rating_count = sig.get("user_rating_count") or sig.get("google_rating_count") or 0
    score = 10 * math.log1p(max(sizes, default=0.0)) + 2 * math.log1p(float(rating_count or 0))
    score += 20 if getattr(company, "website", None) else 0
    score += 10 if getattr(company, "phones", None) else 0
    return score


def research_order(session: Session, ccs: list[CampaignCompany]) -> list[tuple[CampaignCompany, int]]:
    """(company, job priority) best first. Ties keep a stable order (by id)."""
    from paralax.db.models import Company

    wanted = [c.company_id for c in ccs]
    companies = {c.id: c for c in session.scalars(select(Company).where(Company.id.in_(wanted)))}
    ranked = sorted(ccs, key=lambda cc: (-research_value(companies.get(cc.company_id)), cc.id))
    return [
        (cc, RESEARCH_PRIORITY_BASE + min(i, RESEARCH_PRIORITY_STEPS - 1)) for i, cc in enumerate(ranked)
    ]


def release_research(session: Session, row: ResearchPlan, *, clock: Clock) -> int:
    """Queue the Proxy Researcher, with this plan, for every company still to be researched (idempotent).

    The Qualifier runs after the research (owner, 14 Nov 2026), so a company is researchable until the
    Qualifier has excluded it or scored it P3; before that it has no priority yet. Imported companies (P2,
    chosen by the owner) are researched as before."""
    from paralax.orchestrator.queue import enqueue

    ccs = session.scalars(
        select(CampaignCompany)
        .where(
            CampaignCompany.campaign_id == row.campaign_id,
            CampaignCompany.status != "excluded",
            or_(CampaignCompany.priority.is_(None), CampaignCompany.priority.in_((1, 2))),
        )
        .order_by(CampaignCompany.id)
    ).all()
    ccs = [cc for cc in ccs if early_exclusion(session, cc) is None]
    for cc, priority in research_order(session, list(ccs)):
        enqueue(
            session,
            kind=f"agent.{AGENT}",
            payload={"input": {"campaign_company_id": cc.id, "research_plan_id": row.id}},
            idempotency_key=f"agent.{AGENT}:{cc.id}:plan:{row.id}",
            priority=priority,
            campaign_id=row.campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
    enqueue(
        session,
        kind="pipeline.research_check",
        payload={"campaign_id": row.campaign_id},
        idempotency_key=f"pipeline.research_check:{row.campaign_id}:plan:{row.id}",
        campaign_id=row.campaign_id,
        clock=clock,
    )
    record_event(
        session,
        entity_type="research_plan",
        entity_id=row.id,
        type="research_plan.released",
        actor_type="system",
        actor_id="pipeline",
        campaign_id=row.campaign_id,
        payload={"companies": len(ccs), "methods": list(row.methods or [])},
        clock=clock,
    )
    return len(ccs)


def proxy_input(row: ResearchPlan | None, cc_id: str) -> tuple[dict[str, Any], str]:
    """(job input, idempotency suffix) for one company under the gate's plan (or the industry table)."""
    if row is None:
        return {"campaign_company_id": cc_id}, cc_id
    return {"campaign_company_id": cc_id, "research_plan_id": row.id}, f"{cc_id}:plan:{row.id}"


def replan(
    session: Session,
    campaign_id: str,
    *,
    instructions: str = "",
    user: User | None = None,
    clock: Clock | None = None,
) -> ResearchPlan:
    """Ask the planner for a new plan version (e.g. after the brief's research instructions changed)."""
    return start_plan(
        session,
        campaign_id,
        instructions=instructions,
        requested_by=user.id if user else "pipeline",
        clock=clock,
    )


# ------------------------------------------------------------------------------------------- approval effect


def _on_plan_decided(session: Session, approval: Approval, decision: str, user: User, clock: Clock) -> None:
    row = session.get(ResearchPlan, approval.subject_id)
    if row is None:
        from paralax.services.campaigns import ApprovalError

        raise ApprovalError("The research plan for this approval no longer exists.")
    row.decided_at = clock.now()
    if decision == "approved":
        row.status = "approved"
        row.basis = f"approval:{approval.id}"
        release_research(session, row, clock=clock)
    elif decision == "changes_requested":
        row.status = "changes_requested"
        start_plan(
            session,
            row.campaign_id,
            brief_id=row.brief_id,
            instructions=approval.notes or "",
            requested_by=user.id,
            clock=clock,
        )
    else:
        row.status = "rejected"
    record_event(
        session,
        entity_type="research_plan",
        entity_id=row.id,
        type="research_plan.decided",
        actor_type="user",
        actor_id=user.id,
        campaign_id=row.campaign_id,
        payload={"decision": decision, "status": row.status, "version": row.version},
        clock=clock,
    )


register_approval_effect("research_plan", _on_plan_decided)

__all__ = [
    "AUTO_BASIS",
    "PLANNER_EVAL",
    "Gate",
    "approved_methods",
    "latest_plan",
    "plan_hash",
    "planner_qualified",
    "proxy_input",
    "qualify_planner_for_tests",
    "record_plan",
    "release_research",
    "replan",
    "research_gate",
    "start_plan",
]
