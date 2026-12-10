"""Campaign pipeline: chains the agents after a brief is approved (Day 2 MVP, email).

    research.start
      → agent.proxy_researcher {plan_research} (Research Planner, M1): a research plan → Approvals page
        (a re-plan using only methods already approved for the campaign is auto-approved); skipped, with
        the reason recorded, when the planner is not qualified (the industry table then picks the methods)
      → agent.market_mapper {campaign_id}                      (companies, company contacts)
      → agent.proxy_researcher {campaign_company_id[, research_plan_id]}  every mapped company
        (findings + evidence); held while the campaign's latest research plan is not approved, released
        when it is. A do-not-target / existing-client company is excluded up front and never researched.
      → agent.qualifier {campaign_company_id}  per company, AFTER its research (scores, priority; owner,
        14 Nov 2026: it scores on what we measured, not on the website alone)
      → pipeline.research_check  → agent.report_builder {campaign_id}. ROLLING (owner, 17 Nov 2026): it runs
        as soon as an industry has RB-027's minimum of finished peers (10), again as more companies finish,
        and a last time when all research is done: companies do not wait for the slowest one.
        Its after-run hook also queues company.summarize per reported P1/P2 company (company_summary: what
        they are, size, how they work, cited pain points, how we help); drafting writes any still missing.
      → Gate 2: target-list approval (P1/P2 with a report)    [human]; one approval per report run, so
        approvals arrive over time. Everything below is scoped to ITS approval's companies.
      → pipeline.find_contacts, per APPROVED company:
          agent.buyer_mapper {campaign_company_id}  (named people + leads; Day 5)
            → its after-run hook queues agent.contact_finder for the company
          or, when the Buyer Mapper is not qualified, agent.contact_finder directly (company-level, as Day 4)
        (verified WhatsApp numbers, emails, LinkedIn ids; source + collected_at)
      → pipeline.contacts_check (no people mapping or contact search due soon?)
      → agent.person_profiler {campaign_company_id} per company with named people (person cards with
        sourced hooks), then pipeline.profiles_check; skipped when the profiler is not qualified
      → pipeline.draft_first_touches: batch + agent.copywriter per lead (jab1; channel from the Channel
        Strategist when qualified, else the brief's ticked channels)
      → pipeline.request_sample: when all drafts exist → Gate 3 sample approval   [human]
      → message.send per message (account from the pool → all gates → outbox)
      → pipeline.next_wave {wave: 2}: W2 people 3 working days after the company's W1 first touch, then
        {wave: 3} W2 start + 8 days, only if nobody at the company replied (company lock); same drafting,
        sample approval and gates as W1 (CW-064, BM-013)

Each agent's after-run hook persists its domain rows (agents/<name>/persist.py) and enqueues the next step
in the same transaction. An agent that is not qualified (no passing eval for the model config) is never
queued: the pipeline falls back to the Day-4 behaviour for that step and records why
(``pipeline.agent_skipped`` event), so the campaign never stalls on "agent not qualified".
`settings.pipeline_mode == "stub"` keeps the Day-1 demo pipeline (demo DB, tests).
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Approval, Campaign, CampaignCompany, Job, Lead, Message, MessageBatch, Report
from paralax.orchestrator.handlers import JobContext, handler
from paralax.orchestrator.queue import enqueue, set_waiting

AGENTS = (
    "market_mapper",
    "qualifier",
    "proxy_researcher",
    "report_builder",
    "buyer_mapper",
    "contact_finder",
    "person_profiler",
    "channel_strategist",  # called in-process by draft_first_touches (plan_channels); no after-run hook
    "copywriter",
)
RESEARCH_KINDS = ("agent.market_mapper", "agent.qualifier", "agent.proxy_researcher")
CONTACT_KINDS = ("agent.buyer_mapper", "agent.contact_finder")
# A person-card job re-queued for tomorrow (LinkedIn read cap) is retried at most this many times; after that
# the lead is drafted with what we have (no card: company-level message).
MAX_PROFILE_DEFERRALS = 3
PROFILE_DEFER = timedelta(days=1)
OPEN = ("queued", "running", "waiting")
CHECK_DELAY = timedelta(seconds=30)
FIRST_TOUCH_CHANNEL = "email"  # Day 2 MVP; the Channel Strategist picks channels from Day 4
CHAT_CHANNELS = frozenset({"whatsapp", "linkedin"})
# A contact search due later than this (a checker's daily cap, a CF-010 email re-check) does not hold the
# drafts back; the gates still block any lead without a verified contact on the message's channel.
CONTACTS_WAIT = timedelta(minutes=15)


def _persist(agent: str) -> Any:
    return importlib.import_module(f"paralax.agents.{agent}.persist").persist


def _open_jobs(session: Session, campaign_id: str, kinds: tuple[str, ...]) -> int:
    return int(
        session.scalar(
            select(func.count(Job.id)).where(
                Job.campaign_id == campaign_id, Job.kind.in_(kinds), Job.status.in_(OPEN)
            )
        )
        or 0
    )


def _agent_job(
    session: Session,
    agent: str,
    inp: dict[str, Any],
    *,
    key: str,
    clock: Clock,
    run_after: Any = None,
    **ids: Any,
) -> Job:
    from paralax.services.steering import STEER

    steer = STEER.get()  # a redo under an owner instruction: the next step runs again, under a fresh key
    return enqueue(
        session,
        kind=f"agent.{agent}",
        payload={"input": inp, **({"steer": steer} if steer else {})},
        idempotency_key=f"agent.{agent}:{key}" + (f":steer:{steer}" if steer else ""),
        run_after=run_after,
        clock=clock,
        **ids,
    )


def _qualified(ctx: Any, agent: str, job: Any) -> tuple[bool, str]:
    """(qualified, why not). Asked BEFORE queueing a Day-5 agent: a live job of an unqualified agent fails
    with "agent not qualified", so the pipeline falls back instead of stalling."""
    from paralax.agents.registry import agent_qualified, list_agents

    if agent not in list_agents():
        return False, f"{agent} is not installed"
    try:
        ok = agent_qualified(ctx, agent, job)
    except Exception as exc:  # noqa: BLE001 - no model configured, etc.: same as not qualified
        return False, f"{agent}: qualification check failed ({type(exc).__name__}: {str(exc)[:120]})"
    return ok, "" if ok else f"{agent} is not qualified (no passing eval for this model config)"


def _skipped(session: Session, campaign_id: str, agent: str, why: str, fallback: str, clock: Clock) -> None:
    """Record that a pipeline step fell back because an agent could not run (visible in the event log)."""
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign_id,
        type="pipeline.agent_skipped",
        actor_type="system",
        actor_id="pipeline",
        campaign_id=campaign_id,
        payload={"agent": agent, "why": why, "fallback": fallback},
        clock=clock,
    )


def _approved_ccs(session: Session, campaign_id: str) -> list[CampaignCompany]:
    return list(
        session.scalars(
            select(CampaignCompany)
            .where(
                CampaignCompany.campaign_id == campaign_id,
                CampaignCompany.in_approved_target_list.is_(True),
            )
            .order_by(CampaignCompany.id)
        )
    )


# ------------------------------------------------------------------------------------------- entry


@handler("research.start")
def research_start(ctx: JobContext, job: Job) -> dict[str, Any]:
    campaign_id = job.payload.get("campaign_id") or job.campaign_id
    from paralax.domain.send_only import is_send_only

    if is_send_only(ctx.session.get(Campaign, campaign_id)):
        # owner, 10 Dec 2026: "Just send LinkedIn connection requests" skips every research agent
        return {"mode": "send_only", "skipped": "send-only campaigns never research"}
    if getattr(ctx.settings, "pipeline_mode", "real") == "stub":
        from paralax.orchestrator.stub_pipeline import research_start as stub

        return {"mode": "stub", **stub(ctx, job)}
    imported = imported_campaign_companies(ctx.session, campaign_id)
    if imported:
        # the owner's own list (services.company_import): no discovery, no scoring; research starts at once
        started = start_imported_research(ctx.session, campaign_id, ctx.clock)
        plan = _start_research_plan(ctx, job, campaign_id)
        return {
            "mode": "real",
            "next": "agent.proxy_researcher",
            "imported": len(imported),
            "started": started,
            "research_plan": plan,
        }
    _agent_job(
        ctx.session,
        "market_mapper",
        {"campaign_id": campaign_id},
        key=campaign_id,
        clock=ctx.clock,
        campaign_id=campaign_id,
    )
    plan = _start_research_plan(ctx, job, campaign_id)
    return {"mode": "real", "next": "agent.market_mapper", "research_plan": plan}


def imported_campaign_companies(session: Any, campaign_id: str) -> list[CampaignCompany]:
    """The campaign's companies the owner imported from a spreadsheet (not discovered)."""
    from paralax.services.company_import import SOURCE

    return [
        cc
        for cc in session.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id))
        if (cc.scores or {}).get("source") == SOURCE
    ]


def start_imported_research(session: Any, campaign_id: str, clock: Any) -> int:
    """Queue the Proxy Researcher for every imported company (priority 2, chosen by the owner). While the
    research plan waits for approval nothing starts; approving it releases them
    (research_plans.release_research).
    Safe to call again: jobs are keyed per company."""
    from paralax.domain.send_only import is_send_only
    from paralax.services.research_plans import proxy_input, research_gate

    if is_send_only(session.get(Campaign, campaign_id)):
        return 0  # owner, 10 Dec 2026: send-only campaigns never research
    gate = research_gate(session, campaign_id)
    if gate.hold:
        return 0
    n = 0
    for cc in imported_campaign_companies(session, campaign_id):
        inp, key = proxy_input(gate.plan, cc.id)
        _agent_job(
            session,
            "proxy_researcher",
            inp,
            key=key,
            clock=clock,
            campaign_id=campaign_id,
            company_id=cc.company_id,
        )
        n += 1
    _schedule_research_check(session, campaign_id, clock)
    return n


def _start_research_plan(ctx: JobContext, job: Job, campaign_id: str) -> str | None:
    """Research Planner (owner decision M1): plan the research before any company is researched. Needs the
    Proxy Researcher qualified AND its planner eval passed; otherwise the industry table decides (the
    reason is recorded)."""
    from paralax.services import research_plans

    ok, why = _qualified(ctx, "proxy_researcher", job)
    if ok:
        try:
            from paralax.agents.registry import agent_llm

            ok = research_plans.planner_qualified(
                ctx.session, agent_llm(ctx, "proxy_researcher", job).model_config_hash()
            )
            why = "" if ok else "the research planner has no passing eval for this model config"
        except Exception as exc:  # noqa: BLE001 - no model configured, etc.: same as not qualified
            ok, why = False, f"research planner check failed ({type(exc).__name__}: {str(exc)[:120]})"
    if not ok:
        # its own event type: the planner is a Proxy Researcher skill, not a pipeline agent being skipped
        record_event(
            ctx.session,
            entity_type="campaign",
            entity_id=campaign_id,
            type="research_plan.skipped",
            actor_type="system",
            actor_id="pipeline",
            campaign_id=campaign_id,
            payload={
                "agent": "research_planner",
                "why": why,
                "fallback": "industry table (PR-003) picks the methods; no research plan",
            },
            clock=ctx.clock,
        )
        return None
    row = research_plans.start_plan(
        ctx.session, campaign_id, brief_id=job.payload.get("brief_id"), clock=ctx.clock
    )
    return row.id


# ------------------------------------------------------------------------------------------- hooks


def _after_market_mapper(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    """Owner decision 14 Nov 2026: the Qualifier runs AFTER the Proxy Researcher, so it scores a company on
    everything we measured, not on its website alone. Every mapped company is researched first (the research
    plan gate applies); a company that is excluded up front goes straight to the Qualifier to be marked."""
    from paralax.services.research_plans import early_exclusion, proxy_input, research_gate, research_order

    s, clock, campaign_id = jctx.session, jctx.clock, job.campaign_id
    out = _persist("market_mapper")(s, result, campaign_id=campaign_id, clock=clock) or {}
    ccs = out.get("campaign_company_ids") or [
        cc.id for cc in s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id))
    ]
    gate = research_gate(s, campaign_id)
    researched = excluded = 0
    to_research: list[CampaignCompany] = []
    for cc_id in ccs:
        cc = s.get(CampaignCompany, cc_id)
        if cc is None:
            continue
        if early_exclusion(s, cc) is not None:
            _agent_job(
                s,
                "qualifier",
                {"campaign_company_id": cc_id},
                key=cc_id,
                clock=clock,
                campaign_id=campaign_id,
                company_id=cc.company_id,
            )
            excluded += 1
            continue
        to_research.append(cc)
    if not gate.hold:  # released for every researchable company when the plan is approved
        # most valuable first: real mystery-shop enquiries are capped, so the order decides who gets one
        for cc, priority in research_order(s, to_research):
            inp, key = proxy_input(gate.plan, cc.id)
            _agent_job(
                s,
                "proxy_researcher",
                inp,
                key=key,
                clock=clock,
                priority=priority,
                campaign_id=campaign_id,
                company_id=cc.company_id,
            )
            researched += 1
    _schedule_research_check(s, campaign_id, clock)
    return {
        "persisted": out,
        "trail_refs": dict(out.get("trail_refs") or {}),
        "proxy_jobs": researched,
        "excluded_up_front": excluded,
        "research_held": gate.why if gate.hold else "",
    }


def _after_qualifier(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    """The Qualifier now runs after the Proxy Researcher (14 Nov 2026), so it only persists its scores here;
    the Report Builder follows once the research check sees every research and qualifier job finished."""
    s, clock = jctx.session, jctx.clock
    out = _persist("qualifier")(s, result, campaign_id=job.campaign_id, clock=clock) or {}
    _schedule_research_check(s, job.campaign_id, clock)
    return {"persisted": out}


def _after_proxy(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    output = getattr(result, "output", None) or {}
    if output.get("step") == "research_plan":  # the Research Planner's plan → approval (or auto-approval)
        from paralax.services.research_plans import record_plan

        row = record_plan(
            jctx.session,
            output["research_plan_id"],
            output["research_plan"],
            planned_by=str(output.get("planned_by") or ""),
            decision_ids=list(applied.get("decision_ids") or []),
            proposed_methods=list(output.get("proposed_methods") or []),
            clock=jctx.clock,
        )
        _schedule_research_check(jctx.session, job.campaign_id, jctx.clock)
        return {"research_plan": row.id, "status": row.status}
    out = (
        _persist("proxy_researcher")(jctx.session, result, campaign_id=job.campaign_id, clock=jctx.clock)
        or {}
    )
    # The Qualifier scores the company once its findings exist (owner, 14 Nov 2026). A WhatsApp enquiry
    # returns "started" and its findings arrive days later, so a company with an enquiry still open is
    # scored when the enquiry finishes (``enquiry_finished``); a start deferred to later is retried then.
    inp = job.payload.get("input") or {}
    cc_id = inp.get("campaign_company_id")
    from paralax.agents.proxy_researcher.enquiry_chat import post_enquiry_decision  # why (not) messaged

    post_enquiry_decision(jctx.session, campaign_company_id=cc_id, output=output, clock=jctx.clock)
    cc = jctx.session.get(CampaignCompany, cc_id) if cc_id else None
    status, qualifier_queued = "no_company", False
    if cc is not None:
        status = _enquiry_state(jctx.session, cc, output)
        if status == "retry_later":
            status = _retry_enquiry(jctx, job, cc, output)
        if status == "ready":
            qualifier_queued = _queue_qualifier(jctx.session, cc, f"{cc.id}:after:{job.id}", jctx.clock)
    _schedule_research_check(jctx.session, job.campaign_id, jctx.clock)
    return {
        "persisted": out,
        "enquiry": status,
        "qualifier_queued": qualifier_queued,
        "trail_refs": dict(out.get("by_ref") or {}),
    }


MAX_ENQUIRY_RETRIES = 8  # a start deferred (weekend, time band, daily cap) is retried this many times at most
ENQUIRY_GRACE = timedelta(days=2)  # an enquiry open this long past its window no longer holds the report


def _queue_qualifier(session: Session, cc: CampaignCompany, key: str, clock: Clock) -> bool:
    """Queue the Qualifier for a researched company. A company the owner imported was chosen by the owner and
    carries no score, so it is not queued for one."""
    if cc.status == "imported":
        return False
    _agent_job(
        session,
        "qualifier",
        {"campaign_company_id": cc.id},
        key=key,
        clock=clock,
        campaign_id=cc.campaign_id,
        company_id=cc.company_id,
    )
    return True


def _enquiry_state(session: Session, cc: CampaignCompany, output: Mapping[str, Any]) -> str:
    """ready | waiting_for_enquiry | retry_later, for a company whose Proxy Researcher run just finished."""
    from paralax.db.models import ResearchEnquiry

    row = session.scalars(
        select(ResearchEnquiry).where(
            ResearchEnquiry.campaign_company_id == cc.id, ResearchEnquiry.method == "whatsapp_enquiry"
        )
    ).first()
    if row is not None:
        return "ready" if (row.extra or {}).get("finalized_at") else "waiting_for_enquiry"
    detail = ((output.get("internal") or {}).get("methods") or {}).get("whatsapp_enquiry") or {}
    if detail.get("status") == "deferred" and detail.get("next_at"):
        return "retry_later"
    return "ready"


def _retry_enquiry(jctx: Any, job: Job, cc: CampaignCompany, output: Mapping[str, Any]) -> str:
    """The enquiry could not start yet (weekend, outside the time band, daily cap): run the Proxy Researcher
    again for this company when sending is next allowed. After MAX_ENQUIRY_RETRIES the company is scored on
    what it has, and says so."""
    from paralax.services.research_plans import proxy_input, research_gate

    inp = job.payload.get("input") or {}
    n = int(inp.get("enquiry_retry") or 0)
    if n >= MAX_ENQUIRY_RETRIES:
        return "ready"
    gate = research_gate(jctx.session, job.campaign_id)
    if gate.hold:
        return "ready"
    when = datetime.fromisoformat(str(output["internal"]["methods"]["whatsapp_enquiry"]["next_at"]))
    base, key = proxy_input(gate.plan, cc.id)
    _agent_job(
        jctx.session,
        "proxy_researcher",
        {**base, "enquiry_retry": n + 1},
        key=f"{key}:retry{n + 1}",
        clock=jctx.clock,
        run_after=max(when, jctx.clock.now()),
        campaign_id=job.campaign_id,
        company_id=cc.company_id,
    )
    return "retry_later"


def _open_enquiry_ccs(session: Session, campaign_id: str, now: datetime) -> list[str]:
    """campaign_company_id of every enquiry still waiting on a company's reply (not finalized, in grace)."""
    from paralax.db.models import ResearchEnquiry

    rows = session.scalars(
        select(ResearchEnquiry).where(
            ResearchEnquiry.campaign_id == campaign_id, ResearchEnquiry.status == "open"
        )
    )
    out: list[str] = []
    for e in rows:
        if (e.extra or {}).get("finalized_at"):
            continue
        end = e.window_ends_at
        if end is not None:
            end = end if end.tzinfo else end.replace(tzinfo=now.tzinfo)
            if end + ENQUIRY_GRACE < now:
                continue
        out.append(e.campaign_company_id)
    return out


def open_enquiries(session: Session, campaign_id: str, now: datetime) -> int:
    """Enquiries of the campaign still waiting on a company's reply (not finalized, inside their grace)."""
    return len(_open_enquiry_ccs(session, campaign_id, now))


def enquiry_finished(session: Session, e: Any, clock: Clock) -> None:
    """Called when an enquiry's findings are written (``whatsapp_enquiry.finalize``): the company now has its
    measured result, so it is scored, and the campaign's report check runs again."""
    cc = session.get(CampaignCompany, e.campaign_company_id)
    if cc is not None:
        _queue_qualifier(session, cc, f"{cc.id}:after:enquiry:{e.id}", clock)
    _schedule_research_check(session, e.campaign_id, clock)


def _after_report_builder(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    from paralax.services.target_lists import request_target_list_approval

    s, clock, campaign_id = jctx.session, jctx.clock, job.campaign_id
    out = _persist("report_builder")(s, result, campaign_id=campaign_id, clock=clock) or {}
    out.setdefault("trail_refs", {})
    from paralax.services.company_summary import queue_summaries  # the company summary before drafting

    out["summaries_queued"] = queue_summaries(s, campaign_id, out.get("versions") or {}, clock)
    _schedule_research_check(s, campaign_id, clock)  # rolling: companies that finished meanwhile get theirs
    out["peer_count_findings"] = _store_peer_count_findings(s, campaign_id, clock)
    reported = {r.campaign_company_id for r in s.scalars(select(Report))}
    ccs = list(s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id)))
    # waves: a company already approved, or already on a pending target list, is not asked for again
    pending: set[str] = set()
    for ap in s.scalars(
        select(Approval).where(
            Approval.campaign_id == campaign_id, Approval.kind == "target_list", Approval.status == "pending"
        )
    ):
        pending |= {str(c.get("campaign_company_id")) for c in (ap.snapshot or {}).get("companies", [])}
    targets = [
        cc.id
        for cc in ccs
        if cc.priority in (1, 2)
        and cc.id in reported
        and not cc.in_approved_target_list
        and cc.id not in pending
    ]
    if not targets and any(cc.in_approved_target_list or cc.id in pending for cc in ccs):
        return {"persisted": out, "targets": 0, "new_targets": "none in this wave"}
    if not targets:
        record_event(
            s,
            entity_type="campaign",
            entity_id=campaign_id,
            type="pipeline.no_targets",
            actor_type="system",
            actor_id="pipeline",
            campaign_id=campaign_id,
            clock=clock,
        )
        return {"persisted": out, "targets": 0}
    approval = request_target_list_approval(
        s, campaign_id=campaign_id, campaign_company_ids=targets, requested_by="pipeline", clock=clock
    )
    find = enqueue(
        s,
        kind="pipeline.find_contacts",
        payload={"campaign_id": campaign_id, "approval_id": approval.id},
        idempotency_key=f"pipeline.find_contacts:{approval.id}",
        campaign_id=campaign_id,
        clock=clock,
    )
    set_waiting(s, find, f"approval:{approval.id}")
    auto = _auto_approve_target_list(s, approval, campaign_id, clock)
    return {
        "persisted": out,
        "targets": len(targets),
        "target_list_approval_id": approval.id,
        "auto_approved": auto,
    }


def _auto_approve_target_list(s: Session, approval: Approval, campaign_id: str, clock: Clock) -> bool:
    """Owner decision 13 Nov 2026: while testing mode (the go-live hold) is on, nothing can reach a company,
    so a wave's target list approves itself and the waves keep flowing (campaign switch, on by default).
    Once live, every target list waits for a person again. Signed as the campaign owner, with a note and a
    separate system event saying it was automatic."""
    from paralax.db.models import Campaign, User
    from paralax.services import ops
    from paralax.services.campaign_options import auto_target_list
    from paralax.services.campaigns import decide_approval

    camp = s.get(Campaign, campaign_id)
    if camp is None or not auto_target_list(camp) or ops.go_live_hold(s) is None:
        return False
    owner = s.get(User, camp.owner_user_id) if camp.owner_user_id else None
    if owner is None:
        owner = s.scalars(select(User).where(User.role == "admin")).first()
    if owner is None:
        return False
    decide_approval(
        s,
        approval.id,
        user=owner,
        decision="approved",
        notes="Approved automatically: testing mode is on, so nothing can reach a company (owner decision "
        "13 Nov 2026). Once live, target lists wait for a person.",
        clock=clock,
    )
    record_event(
        s,
        entity_type="approval",
        entity_id=approval.id,
        type="target_list.auto_approved",
        actor_type="system",
        actor_id="pipeline",
        campaign_id=campaign_id,
        payload={"companies": len((approval.snapshot or {}).get("companies", []))},
        clock=clock,
    )
    return True


def _store_peer_count_findings(session: Session, campaign_id: str, clock: Clock) -> int:
    """Make "we measured N dealers" citable: one `peer_count` finding per company with a ranked report.

    The number is what WE measured (how many peers were benchmarked with the same method), so it is a
    measured finding for that company, sourced to its report. Idempotent per (company, report version).
    """
    from paralax.db.models import Finding

    created = 0
    for cc in session.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id)):
        report = session.scalars(
            select(Report).where(Report.campaign_company_id == cc.id).order_by(Report.version.desc())
        ).first()
        if report is None or not report.peers:
            continue
        source = f"report:{report.id}"
        exists = session.scalars(
            select(Finding).where(
                Finding.company_id == cc.company_id,
                Finding.metric_key == "peer_count",
                Finding.source_url == source,
            )
        ).first()
        if exists is not None:
            continue
        session.add(
            Finding(
                campaign_id=campaign_id,
                company_id=cc.company_id,
                kind="measured",
                method="peer_benchmark",
                metric_key="peer_count",
                value_num=float(report.peers),
                unit="",
                text=f"We benchmarked {report.peers} companies in this market with the same method",
                observed_at=report.data_as_of,
                source_url=source,
                captured_by="report_builder",
            )
        )
        created += 1
    session.flush()
    return created


def _after_copywriter(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    return {
        "persisted": _persist("copywriter")(
            jctx.session, result, campaign_id=job.campaign_id, clock=jctx.clock
        )
    }


def _after_contact_finder(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    """Persist the verified contacts; re-queue the search when a WhatsApp check had to wait (checker cap or
    gap, owner decision 10 Nov 2026) or an email answered "unknown" (CF-010: >= 30 min later, at most
    twice)."""
    from paralax.agents.contact_finder.rules import as_dt

    s, clock = jctx.session, jctx.clock
    out = result.output if hasattr(result, "output") else dict(result or {})
    persisted = _persist("contact_finder")(s, result, campaign_id=job.campaign_id, clock=clock) or {}
    cc_id = out.get("campaign_company_id")
    follow: list[str] = []
    retry_at = as_dt(out.get("retry_at"))
    if cc_id and retry_at is not None:
        _agent_job(
            s,
            "contact_finder",
            {"campaign_company_id": cc_id, "retry_unknown": int(out.get("retry_unknown") or 0)},
            key=f"{cc_id}:wa:{retry_at.isoformat()}",
            clock=clock,
            run_after=retry_at,
            campaign_id=job.campaign_id,
            company_id=out.get("company_id"),
        )
        follow.append("whatsapp_check_deferred")
    done = int(out.get("retry_unknown") or 0)
    if cc_id and out.get("unknown_retry") and done < 2 and retry_at is None:
        _agent_job(
            s,
            "contact_finder",
            {"campaign_company_id": cc_id, "retry_unknown": done + 1},
            key=f"{cc_id}:unknown:{done + 1}",
            clock=clock,
            run_after=clock.now() + timedelta(minutes=30),
            campaign_id=job.campaign_id,
            company_id=out.get("company_id"),
        )
        follow.append("email_unknown_recheck")
    return {
        "persisted": persisted,
        "follow_up": follow,
        "trail_refs": dict(persisted.get("trail_refs") or {}),
    }


BM_REFUSALS = frozenset({"not_on_approved_target_list", "company_suppressed"})


def _after_buyer_mapper(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    """Persist the people map (Person + Lead rows, LinkedIn follow-up pass), then verify their contacts: the
    Contact Finder for the company (named people AND the company-level contact). A refused company (not on the
    approved list, suppressed) goes no further; any other outcome (mapped, escalated, out of scope, nobody
    named) still gets its company-level contacts checked."""
    from paralax.agents.buyer_mapper import persist as bm

    s, clock = jctx.session, jctx.clock
    out = result.output if hasattr(result, "output") else dict(result or {})
    res = dict(bm.after_hook(jctx, job, result, applied) or {})
    res["trail_refs"] = dict((res.get("persisted") or {}).get("trail_refs") or {})
    cc_id = out.get("campaign_company_id") or (job.payload.get("input") or {}).get("campaign_company_id")
    decision = str(out.get("decision") or "")
    if not cc_id or decision in BM_REFUSALS:
        record_event(
            s,
            entity_type="campaign_company",
            entity_id=str(cc_id or job.id),
            type="pipeline.buyer_mapper_refused",
            actor_type="system",
            actor_id="pipeline",
            campaign_id=job.campaign_id,
            payload={"decision": decision},
            clock=clock,
        )
        res["contact_finder"] = None
        return res
    cf = bm.enqueue_contact_finder(
        s, campaign_company_id=str(cc_id), campaign_id=job.campaign_id, clock=clock, key=f"bm:{job.id}"
    )
    res["contact_finder"] = cf.id
    return res


def _bm_sources_by_person(session: Session, cc: CampaignCompany) -> dict[str, list[dict[str, Any]]]:
    """The Buyer Mapper's attributed sightings per named person (``card.buyer_map.sources``), handed to the
    Person Profiler as ``sources_by_person`` (it maps Buyer Mapper source types itself, ``BM_TYPES``). A
    company page naming the person is what confirms identity (PP-005)."""
    from paralax.db.models import Person

    out: dict[str, list[dict[str, Any]]] = {}
    for lead in session.scalars(select(Lead).where(Lead.campaign_company_id == cc.id)):
        p = session.get(Person, lead.person_id)
        if p is None or p.is_company_contact or p.erased_at is not None:
            continue
        srcs = [dict(x) for x in ((p.card or {}).get("buyer_map") or {}).get("sources") or [] if x]
        if srcs:
            out[p.id] = srcs
    return out


def _named_leads(session: Session, cc: CampaignCompany) -> list[Lead]:
    from paralax.db.models import Person

    return list(
        session.scalars(
            select(Lead)
            .join(Person, Person.id == Lead.person_id)
            .where(
                Lead.campaign_company_id == cc.id,
                Person.is_company_contact.is_(False),
                Person.erased_at.is_(None),
                Lead.state == "new",
            )
        )
    )


def _after_person_profiler(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    """Store the cards (``person_profiler.persist``), give every usable hook a citable backing record (a
    ``hook`` finding, ``copywriter.hooks``), re-queue tomorrow what the LinkedIn read cap deferred, and draft
    the leads that were waiting for this card (a deferred or a pre-first-touch re-check)."""
    from paralax.agents.copywriter.hooks import ensure_hook_findings
    from paralax.agents.person_profiler.persist import persist
    from paralax.db.models import Person

    s, clock = jctx.session, jctx.clock
    out = result.output if hasattr(result, "output") else dict(result or {})
    inp = dict(job.payload.get("input") or {})
    persisted = persist(s, result, campaign_id=job.campaign_id, clock=clock) or {}
    hooks: dict[str, dict[str, str]] = {}
    for pid in persisted.get("cards") or []:
        person = s.get(Person, pid)
        if person is not None:
            hooks[pid] = ensure_hook_findings(s, person, campaign_id=job.campaign_id, clock=clock)
    follow: list[str] = []
    deferred = [str(d.get("person_id")) for d in out.get("deferred") or [] if d.get("person_id")]
    done = int(inp.get("deferred_retry") or 0)
    if deferred and done < MAX_PROFILE_DEFERRALS:
        retry = {**inp, "deferred_retry": done + 1, "deferred_person_ids": deferred}
        _agent_job(
            s,
            "person_profiler",
            retry,
            key=f"{inp.get('campaign_company_id') or inp.get('lead_id')}:deferred:{done + 1}:{job.id}",
            clock=clock,
            run_after=clock.now() + PROFILE_DEFER,
            campaign_id=job.campaign_id,
            company_id=out.get("company_id") or job.company_id,
            lead_id=job.lead_id,
        )
        follow.append("deferred_to_tomorrow")
    if (inp.get("deferred_retry") or inp.get("recheck")) and not (deferred and done < MAX_PROFILE_DEFERRALS):
        # the waiting leads can be drafted now (with the new card, or with what we have after the last try)
        enqueue(
            s,
            kind="pipeline.draft_first_touches",
            payload={"campaign_id": job.campaign_id, "late": True},
            idempotency_key=f"pipeline.draft_first_touches:late:{job.id}",
            campaign_id=job.campaign_id,
            clock=clock,
        )
        follow.append("draft_waiting_leads")
    return {"persisted": persisted, "hook_findings": hooks, "follow_up": follow}


def _schedule_research_check(session: Session, campaign_id: str, clock: Clock) -> None:
    enqueue(
        session,
        kind="pipeline.research_check",
        payload={"campaign_id": campaign_id},
        idempotency_key=f"pipeline.research_check:{campaign_id}:{clock.now().isoformat()}",
        run_after=clock.now() + CHECK_DELAY,
        campaign_id=campaign_id,
        clock=clock,
    )


@handler("pipeline.research_check")
def research_check(ctx: JobContext, job: Job) -> dict[str, Any]:
    """When no research job is open any more, run the Report Builder once for the campaign."""
    campaign_id = job.payload["campaign_id"]
    from paralax.services.research_plans import research_gate

    gate = research_gate(ctx.session, campaign_id)
    if gate.hold:  # research waits for the research plan's approval (M1)
        return {"waiting": True, "research_plan": gate.why}
    pending = open_enquiries(ctx.session, campaign_id, ctx.clock.now())
    if _open_jobs(ctx.session, campaign_id, RESEARCH_KINDS) or pending:
        # Rolling reports: research does not have to finish for every company. Once an industry has enough
        # finished peers for a ranking (RB-027), the Report Builder runs for what is done, and again as more
        # companies finish, so approvals, contacts and drafts start while the rest is still being researched.
        return _rolling_report(ctx, campaign_id, pending)
    s = ctx.session
    # One Report Builder run per wave: keyed by how many P1/P2 companies the campaign has, so repeated checks
    # in the same wave never queue it twice and a new wave's companies get their reports (owner, 13 Nov 2026).
    p12 = int(
        s.scalar(
            select(func.count(CampaignCompany.id)).where(
                CampaignCompany.campaign_id == campaign_id, CampaignCompany.priority.in_((1, 2))
            )
        )
        or 0
    )
    _agent_job(
        s,
        "report_builder",
        {"campaign_id": campaign_id},
        key=campaign_id if p12 == 0 else f"{campaign_id}:p12={p12}",
        clock=ctx.clock,
        campaign_id=campaign_id,
    )
    nxt = _next_map_wave(s, campaign_id, ctx.clock)
    return {"report_builder": "queued", "next_map_wave": nxt}


def report_min_peers() -> int:
    """Finished companies an industry needs before its reports are built early (RB-027 ``min_n_publish``)."""
    from pathlib import Path

    import yaml

    import paralax.agents.report_builder as rb

    def find(node: Any) -> Any:
        if isinstance(node, dict):
            if "min_n_publish" in node:
                return node["min_n_publish"]
            for v in node.values():
                if (hit := find(v)) is not None:
                    return hit
        return None

    try:
        data = yaml.safe_load((Path(rb.__file__).parent / "defaults.yaml").read_text(encoding="utf-8"))
        return int(find(data) or 10)
    except Exception:  # noqa: BLE001 - an unreadable default must not stall the campaign
        return 10


def _finished_company_ids(s: Session, campaign_id: str, now: datetime) -> list[CampaignCompany]:
    """Companies whose own research, Qualifier and enquiry are done (no open job, no open enquiry)."""
    busy_companies = set(
        s.scalars(
            select(Job.company_id).where(
                Job.campaign_id == campaign_id, Job.kind.in_(RESEARCH_KINDS), Job.status.in_(OPEN)
            )
        )
    )
    busy_ccs = set(_open_enquiry_ccs(s, campaign_id, now))
    return [
        cc
        for cc in s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id))
        if cc.company_id not in busy_companies and cc.id not in busy_ccs and cc.priority is not None
    ]


def _rolling_report(ctx: JobContext, campaign_id: str, open_enquiry_count: int) -> dict[str, Any]:
    s, clock = ctx.session, ctx.clock
    if _open_jobs(s, campaign_id, ("agent.report_builder",)):
        return {"waiting": True, "report_builder": "running"}  # its after-run hook checks again
    finished = _finished_company_ids(s, campaign_id, clock.now())
    per_industry: dict[Any, int] = {}
    for cc in finished:
        per_industry[cc.industry_id] = per_industry.get(cc.industry_id, 0) + 1
    need = report_min_peers()
    if not any(n >= need for n in per_industry.values()):
        waiting = {"waiting": True, "finished": len(finished), "need": need}
        return {**waiting, "open_enquiries": open_enquiry_count}
    reported = set(
        s.scalars(
            select(Report.campaign_company_id).where(
                Report.campaign_company_id.in_([cc.id for cc in finished])
            )
        )
    )
    fresh = [cc for cc in finished if cc.priority in (1, 2) and cc.id not in reported]
    if not fresh:
        return {"waiting": True, "finished": len(finished), "nothing_new": True}
    _agent_job(
        s,
        "report_builder",
        {"campaign_id": campaign_id},
        key=f"{campaign_id}:rolling={len(finished)}",
        clock=clock,
        campaign_id=campaign_id,
    )
    return {"report_builder": "queued (rolling)", "finished": len(finished), "new_reports": len(fresh)}


def _next_map_wave(session: Session, campaign_id: str, clock: Clock) -> str:
    """Waves (owner, 13 Nov 2026): when a wave's research is done, the Market Mapper maps the NEXT companies
    while the earlier waves go on to contacts and drafts. Only with a wave size AND a total on the campaign;
    stops at the total, when the last wave found nothing new, or when the campaign is not active."""
    from paralax.db.models import Campaign
    from paralax.services.campaign_options import map_cap, map_total

    camp = session.get(Campaign, campaign_id)
    cap, total = (map_cap(camp), map_total(camp)) if camp is not None else (None, None)
    if camp is None or cap is None or total is None:
        return "off"
    if camp.status != "active":  # paused, returned or closed campaigns map nothing more
        return f"campaign {camp.status}"
    have = int(
        session.scalar(
            select(func.count(CampaignCompany.id)).where(CampaignCompany.campaign_id == campaign_id)
        )
        or 0
    )
    if have >= total:
        return "total reached"
    last = session.scalars(
        select(Job)
        .where(Job.campaign_id == campaign_id, Job.kind == "agent.market_mapper", Job.status == "succeeded")
        .order_by(Job.finished_at.desc())
    ).first()
    wave = ((last.result or {}).get("output") or {}).get("wave") if last is not None else None
    if isinstance(wave, dict) and wave.get("exhausted"):
        return "no new companies found"
    _agent_job(
        session,
        "market_mapper",
        {"campaign_id": campaign_id},
        key=f"{campaign_id}:have={have}",
        clock=clock,
        campaign_id=campaign_id,
    )
    return f"queued (campaign has {have} of {total})"


def _contact_finder_installed() -> bool:
    from paralax.agents.registry import list_agents

    return "contact_finder" in list_agents()


def _enqueue_drafts(session: Session, campaign_id: str, approval_id: str, clock: Clock) -> Job:
    return enqueue(
        session,
        kind="pipeline.draft_first_touches",
        payload={"campaign_id": campaign_id, "approval_id": approval_id},
        idempotency_key=f"pipeline.draft_first_touches:{approval_id}",
        campaign_id=campaign_id,
        clock=clock,
    )


def _contact_finder_job(
    session: Session, cc: CampaignCompany, campaign_id: str, approval_id: str, clock: Clock
) -> Job:
    return _agent_job(
        session,
        "contact_finder",
        {"campaign_company_id": cc.id},
        key=f"{cc.id}:{approval_id}",
        clock=clock,
        campaign_id=campaign_id,
        company_id=cc.company_id,
    )


def _schedule_contacts_check(
    session: Session, campaign_id: str, approval_id: str, clock: Clock, payload: dict[str, Any] | None = None
) -> None:
    enqueue(
        session,
        kind="pipeline.contacts_check",
        payload=payload or {"campaign_id": campaign_id, "approval_id": approval_id},
        idempotency_key=f"pipeline.contacts_check:{approval_id}:{clock.now().isoformat()}",
        run_after=clock.now() + CHECK_DELAY,
        campaign_id=campaign_id,
        clock=clock,
    )


@handler("pipeline.find_contacts")
def find_contacts(ctx: JobContext, job: Job) -> dict[str, Any]:
    """After Gate 2, for every company on the APPROVED target list: the Buyer Mapper (named people; its
    after-run hook queues the Contact Finder), or, when the Buyer Mapper is not qualified, the Contact Finder
    directly (company-level contacts, the Day-4 behaviour). Contacts come before the Copywriter, so first
    touches go to verified contacts with a source and a date."""
    s, clock = ctx.session, ctx.clock
    campaign_id, approval_id = job.payload["campaign_id"], job.payload.get("approval_id") or job.id
    if not _contact_finder_installed():
        _enqueue_drafts(s, campaign_id, approval_id, clock)
        return {"contact_finder": "not installed", "next": "pipeline.draft_first_touches"}
    # rolling approvals: only the companies on THIS target list (the others have their own chain)
    ccs = _list_ccs(s, campaign_id, job.payload.get("approval_id"))
    mapper, why = _qualified(ctx, "buyer_mapper", job) if ccs else (False, "no approved company")
    if mapper:
        for cc in ccs:
            _agent_job(
                s,
                "buyer_mapper",
                {"campaign_company_id": cc.id},
                key=f"{cc.id}:{approval_id}",
                clock=clock,
                campaign_id=campaign_id,
                company_id=cc.company_id,
            )
    else:
        if ccs:
            _skipped(s, campaign_id, "buyer_mapper", why, "company-level contacts only", clock)
        for cc in ccs:
            _contact_finder_job(s, cc, campaign_id, approval_id, clock)
    _schedule_contacts_check(s, campaign_id, approval_id, clock)
    return {"buyer_mapper_jobs": len(ccs)} if mapper else {"contact_finder_jobs": len(ccs)}


def _aware(dt: Any) -> Any:
    from datetime import UTC

    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _list_ccs(s: Session, campaign_id: str, approval_id: str | None) -> list[CampaignCompany]:
    """The approved companies of ONE target-list approval (all approved companies without an approval id)."""
    ccs = _approved_ccs(s, campaign_id)
    approval = s.get(Approval, approval_id) if approval_id else None
    if approval is not None and approval.kind == "target_list":
        mine = {str(c.get("campaign_company_id")) for c in (approval.snapshot or {}).get("companies", [])}
        ccs = [cc for cc in ccs if cc.id in mine]
    return ccs


def _due_jobs(
    s: Session,
    campaign_id: str,
    kinds: tuple[str, ...],
    horizon: Any,
    company_ids: set[str] | None = None,
) -> list[Job]:
    return [
        j
        for j in s.scalars(
            select(Job).where(Job.campaign_id == campaign_id, Job.kind.in_(kinds), Job.status.in_(OPEN))
        )
        if (j.run_after is None or _aware(j.run_after) <= horizon)
        and (company_ids is None or j.company_id in company_ids)
    ]


@handler("pipeline.contacts_check")
def contacts_check(ctx: JobContext, job: Job) -> dict[str, Any]:
    """Once no people mapping or contact search for the campaign is due within CONTACTS_WAIT: person cards for
    the named people (Person Profiler), or straight to drafting when nobody is named or the profiler is not
    qualified. A company whose people mapping ended without queueing its Contact Finder (a failed job) still
    gets its company-level contacts checked first."""
    s, clock = ctx.session, ctx.clock
    campaign_id, approval_id = job.payload["campaign_id"], job.payload["approval_id"]
    ccs = _list_ccs(s, campaign_id, approval_id)
    mine = {cc.company_id for cc in ccs}
    due = _due_jobs(s, campaign_id, CONTACT_KINDS, clock.now() + CONTACTS_WAIT, mine)
    if due:
        _schedule_contacts_check(s, campaign_id, approval_id, clock, payload=job.payload)
        return {"waiting_for_contact_finder": len(due)}
    searched = set(
        s.scalars(
            select(Job.company_id).where(Job.campaign_id == campaign_id, Job.kind == "agent.contact_finder")
        )
    )
    missing = [cc for cc in ccs if cc.company_id not in searched]
    if missing and _contact_finder_installed():
        for cc in missing:
            _contact_finder_job(s, cc, campaign_id, approval_id, clock)
        _schedule_contacts_check(s, campaign_id, approval_id, clock, payload=job.payload)
        return {"contact_finder_fallback": len(missing)}
    named = [cc for cc in ccs if _named_leads(s, cc)]
    if named:
        ok, why = _qualified(ctx, "person_profiler", job)
        if ok:
            from paralax.talking_points import collect_talking_points_safely

            for cc in named:
                # --- talking points (owner, 10 Nov): dated, cited news / website / LinkedIn points stored as
                # findings BEFORE the person cards are queued; never raises (talking_points/collect.py)
                collect_talking_points_safely(s, cc.id, clock=clock, job_id=job.id)
                _agent_job(
                    s,
                    "person_profiler",
                    {"campaign_company_id": cc.id, "sources_by_person": _bm_sources_by_person(s, cc)},
                    key=f"{cc.id}:{approval_id}",
                    clock=clock,
                    campaign_id=campaign_id,
                    company_id=cc.company_id,
                )
            enqueue(
                s,
                kind="pipeline.profiles_check",
                payload={"campaign_id": campaign_id, "approval_id": approval_id},
                idempotency_key=f"pipeline.profiles_check:{approval_id}:{clock.now().isoformat()}",
                run_after=clock.now() + CHECK_DELAY,
                campaign_id=campaign_id,
                clock=clock,
            )
            return {"next": "agent.person_profiler", "person_profiler_jobs": len(named)}
        _skipped(s, campaign_id, "person_profiler", why, "no person cards: company-level messages", clock)
    _enqueue_drafts(s, campaign_id, approval_id, clock)
    return {"next": "pipeline.draft_first_touches"}


@handler("pipeline.profiles_check")
def profiles_check(ctx: JobContext, job: Job) -> dict[str, Any]:
    """Draft once no person-card job is due within CONTACTS_WAIT. A card deferred to tomorrow (LinkedIn read
    cap) does not hold the batch: that lead waits for its card and is drafted when it arrives."""
    s, clock = ctx.session, ctx.clock
    campaign_id, approval_id = job.payload["campaign_id"], job.payload["approval_id"]
    mine = {cc.company_id for cc in _list_ccs(s, campaign_id, approval_id)}
    due = _due_jobs(s, campaign_id, ("agent.person_profiler",), clock.now() + CONTACTS_WAIT, mine)
    if due:
        enqueue(
            s,
            kind="pipeline.profiles_check",
            payload=job.payload,
            idempotency_key=f"pipeline.profiles_check:{approval_id}:{clock.now().isoformat()}",
            run_after=clock.now() + CHECK_DELAY,
            campaign_id=campaign_id,
            clock=clock,
        )
        return {"waiting_for_person_profiler": len(due)}
    _enqueue_drafts(s, campaign_id, approval_id, clock)
    return {"next": "pipeline.draft_first_touches"}


# Without a qualified Channel Strategist (G7 fallback): the approved brief's ticked channels decide, in order.
# Each lead gets ONE first message: WhatsApp when ticked and the lead has a verified WhatsApp
# contact, else email when ticked, else LinkedIn when ticked and verified.
# (Owner, 10 Nov: ticking WhatsApp on the brief is enough.)
FIRST_TOUCH_ORDER = ("whatsapp", "email", "linkedin")


def _brief_channels(s: Session, campaign_id: str) -> list[str]:
    from paralax.db.models import Brief, Campaign

    camp = s.get(Campaign, campaign_id)
    brief = s.get(Brief, camp.approved_brief_id) if camp is not None and camp.approved_brief_id else None
    allowed = list((brief.limits or {}).get("channels_allowed") or []) if brief is not None else []
    return [c for c in FIRST_TOUCH_ORDER if c in allowed] or [FIRST_TOUCH_CHANNEL]


@handler("pipeline.draft_first_touches")
def draft_first_touches(ctx: JobContext, job: Job) -> dict[str, Any]:
    """Draft one first message per new wave-1 lead on the approved target list.

    Who, per company: the named people (Buyer Mapper) whose card is usable, on a channel where they have a
    VERIFIED contact; the company-level contact only when no named person can be reached that way (then as
    on Day 4). A named person whose card says the identity is uncertain is with a human (PP-005/CW-031) and
    is not drafted; the company-level message goes instead. A lead whose card is still being built (deferred
    by the LinkedIn read cap) or is older than 14 days (PP-035 re-check before first touch) waits; the
    card's job drafts it when it arrives (``payload["late"]``: only leads not drafted yet).

    Which channel: ``payload["channel"]`` forces one. Otherwise the Channel Strategist's plan when it is
    qualified (``_strategist``), else the approved brief's ticked channels (FIRST_TOUCH_ORDER, decision G7):
    on a chat channel (WhatsApp, LinkedIn) only leads with a VERIFIED contact point on it; the gates still
    block anything unverified at send time. One batch (and one sample) per channel.
    """
    from paralax.agents.person_profiler.acceptance import card_needs_recheck
    from paralax.db.models import Person

    s, clock = ctx.session, ctx.clock
    campaign_id = job.payload["campaign_id"]
    forced = job.payload.get("channel")
    late = bool(job.payload.get("late"))
    wave = int(job.payload.get("wave") or 1)  # waves 2 and 3: ``pipeline.next_wave`` (CW-064)
    channels = [str(forced)] if forced else _brief_channels(s, campaign_id)
    leads = list(
        s.scalars(
            select(Lead)
            .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
            .where(
                Lead.campaign_id == campaign_id,
                CampaignCompany.in_approved_target_list.is_(True),
                Lead.state == "new",
                Lead.wave == wave,
            )
            .order_by(Lead.created_at, Lead.id)
        )
    )
    if job.payload.get("approval_id"):
        # rolling approvals: this run drafts only ITS target list's companies, and nobody drafted already
        mine = {cc.id for cc in _list_ccs(s, campaign_id, job.payload["approval_id"])}
        leads = [x for x in leads if x.campaign_company_id in mine and not _already_drafted(s, x)]
    wave_gate = _WaveGate(s, wave, clock) if wave > 1 else None
    if wave_gate is not None:  # only companies whose wave is due; a reply anywhere holds it (company lock)
        leads = [x for x in leads if wave_gate.due(x)]
        leads = [x for x in leads if not _already_drafted(s, x)]
    if late:  # a late run only drafts what is still undrafted
        leads = [lead for lead in leads if not _already_drafted(s, lead)]
    awaiting = _awaiting_cards(s, campaign_id)
    plan_for = _strategist(s, forced)
    plans: dict[str, Any] = {}
    profiler_ok: bool | None = None
    now = clock.now()
    out: dict[str, Any] = {"batches": {}, "copywriter_jobs": 0, "waiting_for_card": [], "not_drafted": []}

    def choose(lead: Lead, *, strict: bool) -> tuple[str, dict[str, Any]] | None:
        """(channel, extra copywriter input) or None. ``strict``: a verified contact on every channel."""
        if plan_for is not None:
            if lead.id not in plans:
                plans[lead.id] = plan_for(lead, clock)
            plan = plans[lead.id]
            if plan is not None:
                ch = plan.first_touch_channel  # None = blocked / nothing verified on a ticked channel
                if ch in channels:  # never a channel the brief doesn't tick
                    return ch, _plan_extras(plan)
                return None
        for ch in channels:  # G7 fallback: the brief's ticked channels in FIRST_TOUCH_ORDER
            if (strict or ch in CHAT_CHANNELS) and not _has_verified_contact(s, lead, ch):
                continue
            return ch, {}
        return None

    picks: list[tuple[Lead, str, dict[str, Any]]] = []
    by_cc: dict[str, list[Lead]] = {}
    for lead in leads:
        by_cc.setdefault(lead.campaign_company_id, []).append(lead)
    for cc_leads in by_cc.values():
        people = {lead.id: s.get(Person, lead.person_id) for lead in cc_leads}
        company = [x for x in cc_leads if people[x.id] is not None and people[x.id].is_company_contact]
        named: list[Lead] = []
        waiting = False
        for lead in cc_leads:
            person = people[lead.id]
            if person is None or person.is_company_contact:
                continue
            card = dict(person.card or {})
            if lead.id in awaiting or person.id in awaiting:
                out["waiting_for_card"].append(lead.id)
                waiting = True
                continue
            if card.get("identity_uncertain") or card.get("decision") == "escalate":
                out["not_drafted"].append({"lead_id": lead.id, "reason": "identity_uncertain_with_a_human"})
                continue
            if card.get("card_version") and card_needs_recheck(card, now=now):
                if profiler_ok is None:
                    profiler_ok = _qualified(ctx, "person_profiler", job)[0]
                if profiler_ok and _recheck_card(s, lead, card, campaign_id, clock):
                    out["waiting_for_card"].append(lead.id)
                    waiting = True
                    continue
            named.append(lead)
        if waiting:  # wait for the people's cards (the company contact is drafted then, if still needed)
            continue
        reached = [(lead, *c) for lead in named if (c := choose(lead, strict=True)) is not None]
        if reached:
            picks += reached
            out["not_drafted"] += [{"lead_id": x.id, "reason": "named_person_reached"} for x in company]
            continue
        for lead in company or named:  # nobody named is reachable: the company-level contact, as on Day 4
            c = choose(lead, strict=False)
            if c is not None:
                picks.append((lead, *c))

    # every company we draft for has a current summary first (the Copywriter builds on its top pain point)
    out["company_summaries"] = _ensure_summaries(ctx, job, {lead.campaign_company_id for lead, _, _ in picks})
    by_channel: dict[str, list[tuple[Lead, dict[str, Any]]]] = {c: [] for c in channels}
    for lead, ch, extra in picks:
        by_channel.setdefault(ch, []).append((lead, extra))
    for channel, chan_leads in by_channel.items():
        if not chan_leads:
            continue
        batch = MessageBatch(
            campaign_id=campaign_id, channel=channel, planned_for=clock.now().date().isoformat()
        )
        s.add(batch)
        s.flush()
        for lead, extra in chan_leads:
            cc = s.get_one(CampaignCompany, lead.campaign_company_id)
            inp = {
                "lead_id": lead.id,
                "step": "jab1",
                "channel": _copy_channel(channel, extra.get("linkedin_kind")),
                "batch_id": batch.id,
            }
            inp.update({k: v for k, v in extra.items() if v is not None})
            if wave_gate is not None:  # not sent before the wave's due date (09:00 local)
                inp["not_before"] = wave_gate.not_before(lead, inp.get("not_before"))
            _agent_job(
                s,
                "copywriter",
                inp,
                key=f"{lead.id}:jab1:{channel}",
                clock=clock,
                campaign_id=campaign_id,
                lead_id=lead.id,
                company_id=cc.company_id,
            )
        enqueue(
            s,
            kind="pipeline.request_sample",
            payload={"campaign_id": campaign_id, "batch_id": batch.id},
            idempotency_key=f"pipeline.request_sample:{batch.id}",
            run_after=clock.now() + CHECK_DELAY,
            campaign_id=campaign_id,
            clock=clock,
        )
        out["batches"][channel] = batch.id
        out["copywriter_jobs"] += len(chan_leads)
    if len(out["batches"]) == 1:  # backwards compatible single-batch result
        out["batch_id"] = next(iter(out["batches"].values()))
    out["channel_strategist"] = plan_for is not None
    if not late:
        _schedule_next_wave(s, campaign_id, wave, wave_gate, job, clock, out)
    return out


def _ensure_summaries(ctx: JobContext, job: Job, cc_ids: set[str]) -> int:
    """Write the company summary for any of these companies that has none, or an outdated one (inline, so the
    Copywriter never runs without one; without the AI it is written from the stored facts). Returns how many
    were written."""
    from paralax.orchestrator.company_summaries import summary_llm
    from paralax.services.company_summary import ensure_summary, is_current

    llm: Any = False  # built once, only when a summary is needed
    written = 0
    for cc_id in sorted(cc_ids):
        cc = ctx.session.get(CampaignCompany, cc_id)
        if cc is None or is_current(ctx.session, cc):
            continue
        if llm is False:
            llm = summary_llm(ctx, job)
        written += int(ensure_summary(ctx.session, cc, llm=llm, clock=ctx.clock)[1])
    return written


# ------------------------------------------------------------------ waves 2 and 3 (CW-064, BM-013)


@handler("pipeline.next_wave")
def next_wave(ctx: JobContext, job: Job) -> dict[str, Any]:
    """Draft wave 2 (or 3) first messages for the companies whose wave is due; the same steps as wave 1
    (cards, channels, a batch and a sample approval per channel, every send gate)."""
    return draft_first_touches(ctx, job)


class _WaveGate:
    """Per company: is this wave due (``agents.copywriter.waves``)? Statuses are kept for the result."""

    def __init__(self, session: Session, wave: int, clock: Clock) -> None:
        from paralax.agents.copywriter import waves

        self.s, self.wave, self.now, self.waves = session, wave, clock.now(), waves
        self.t = waves.timing()
        self.statuses: dict[str, Any] = {}

    def status(self, lead: Lead) -> Any:
        if lead.campaign_company_id not in self.statuses:
            cc = self.s.get_one(CampaignCompany, lead.campaign_company_id)
            self.statuses[cc.id] = self.waves.company_wave_status(self.s, cc, self.wave, self.now, self.t)
        return self.statuses[lead.campaign_company_id]

    def due(self, lead: Lead) -> bool:
        return self.status(lead).status == "due"

    def not_before(self, lead: Lead, planned: Any) -> str:
        nb = self.status(lead).not_before or self.now
        if planned:
            try:
                nb = max(nb, _aware(datetime.fromisoformat(str(planned))))
            except ValueError:
                pass
        return nb.isoformat()


def _schedule_next_wave(
    s: Session, campaign_id: str, wave: int, gate: Any, job: Job, clock: Clock, out: dict[str, Any]
) -> None:
    """Look again for this wave's companies still waiting, and queue the next wave's first look."""
    from paralax.agents.copywriter import waves

    t = gate.t if gate is not None else waves.timing()
    now = clock.now()
    later = (
        s.scalar(
            select(Lead.id)
            .where(Lead.campaign_id == campaign_id, Lead.wave > wave, Lead.state == "new")
            .limit(1)
        )
        is not None
    )
    if gate is not None:
        out["wave"] = wave
        out["wave_status"] = {cc: st.view() for cc, st in gate.statuses.items()}
        out["not_drafted"] += [
            {"campaign_company_id": cc, "reason": f"wave_{wave}_held_reply_company_lock"}
            for cc, st in gate.statuses.items()
            if st.status == "held_reply"
        ]
        checks = int(job.payload.get("checks") or 0)
        again = waves.next_check_at(list(gate.statuses.values()), now, t)
        if out["waiting_for_card"]:  # a card being re-checked: look again on the next working day
            tomorrow = waves.send_from(
                waves.next_working_day(waves.local_date(now, t) + timedelta(days=1), t), t
            )
            again = min(again, tomorrow) if again is not None else tomorrow
        if again is not None and checks < WAVE_MAX_CHECKS:
            _enqueue_wave(s, campaign_id, wave, again, clock, checks + 1)
            out["next_wave_check"] = {"wave": wave, "at": again.isoformat()}
    if wave < 3 and later:
        # the next wave's first look: W2 3 working days from today (W1 cannot have gone out earlier); W3 the
        # earliest day a company here could be eligible (W2 start + 8 days). Its own re-checks take over then.
        today = waves.local_date(now, t)
        starts = [st.due_date for st in (gate.statuses.values() if gate else []) if st.due_date]
        if wave == 1:
            first = waves.add_working_days(today, t.wave2_delay, t)
        else:
            base = min(starts) if starts else today
            first = waves.next_working_day(base + timedelta(days=t.wave3_after_w2), t)
        at = max(waves.send_from(first, t), now)
        _enqueue_wave(s, campaign_id, wave + 1, at, clock, 0, key="first")
        out["next_wave"] = {"wave": wave + 1, "first_check_at": at.isoformat()}


WAVE_MAX_CHECKS = 30  # a wave keeps looking for about six weeks of working days, then stops


def _enqueue_wave(
    s: Session, campaign_id: str, wave: int, at: Any, clock: Clock, checks: int, key: str = ""
) -> Job:
    return enqueue(
        s,
        kind="pipeline.next_wave",
        payload={"campaign_id": campaign_id, "wave": wave, "checks": checks},
        idempotency_key=f"pipeline.next_wave:{campaign_id}:{wave}:{key or _aware(at).date().isoformat()}",
        run_after=at,
        campaign_id=campaign_id,
        clock=clock,
    )


# ------------------------------------------------------------------ INTEGRATION POINT: Channel Strategist
# Contract (confirmed 10 Nov): ``strategist_qualified(session, kb=kb)`` once per job, then per lead
# ``plan_channels(session, lead, clock=clock, qualified=True, kb=kb) -> ChannelPlan | None``. None = not
# qualified -> the brief's ticked channels (FIRST_TOUCH_ORDER, decision G7). ``plan.first_touch_channel``
# None = do not draft this lead. A forced channel (``payload["channel"]``) skips the strategist.


def _strategist(session: Session, forced: Any) -> Any:
    """A per-lead planner ``fn(lead, clock) -> ChannelPlan | None``, or None when the Channel Strategist is
    not installed, not qualified, or a forced channel is given (then the G7 fallback decides)."""
    if forced:
        return None
    try:
        from paralax.agents.channel_strategist.agent import plan_channels, strategist_qualified
        from paralax.agents.knowledge import KnowledgeBase

        kb = KnowledgeBase.load("channel_strategist")
        if not strategist_qualified(session, kb=kb):
            return None
    except Exception:  # noqa: BLE001 - not built / no model configured: the brief's channels decide (G7)
        return None

    def plan_for(lead: Lead, clock: Clock) -> Any:
        return plan_channels(session, lead, clock=clock, qualified=True, kb=kb)

    return plan_for


def _plan_extras(plan: Any) -> dict[str, Any]:
    """What the Copywriter and the send step take from a channel plan."""
    ft = dict(getattr(plan, "first_touch", None) or {})
    nb = getattr(plan, "not_before", None)
    return {
        "linkedin_kind": ft.get("linkedin_kind"),
        "contact_point_id": ft.get("contact_point_id"),
        "not_before": nb.isoformat() if nb is not None else None,
        "sequence_id": getattr(plan, "sequence_id", None),
    }


def _copy_channel(channel: str, linkedin_kind: Any = None) -> str:
    """The Copywriter's channel names: LinkedIn is a connection note unless the plan says message."""
    if channel != "linkedin":
        return channel
    message = str(linkedin_kind or "") in ("message", "linkedin_message")
    return "linkedin_message" if message else "linkedin_note"


def _already_drafted(session: Session, lead: Lead) -> bool:
    if session.scalar(
        select(Message.id).where(Message.lead_id == lead.id, Message.direction == "out").limit(1)
    ):
        return True
    return bool(
        session.scalar(
            select(Job.id)
            .where(Job.kind == "agent.copywriter", Job.lead_id == lead.id, Job.status.in_(OPEN))
            .limit(1)
        )
    )


def _awaiting_cards(session: Session, campaign_id: str) -> set[str]:
    """Person and lead ids whose card is still being built: a deferred card (re-queued for tomorrow) or an
    open pre-first-touch re-check."""
    out: set[str] = set()
    for j in session.scalars(
        select(Job).where(
            Job.campaign_id == campaign_id, Job.kind == "agent.person_profiler", Job.status.in_(OPEN)
        )
    ):
        inp = dict((j.payload or {}).get("input") or {})
        out.update(str(x) for x in inp.get("deferred_person_ids") or [])
        if inp.get("recheck") and inp.get("lead_id"):
            out.add(str(inp["lead_id"]))
    return out


def _recheck_card(session: Session, lead: Lead, card: dict[str, Any], campaign_id: str, clock: Clock) -> bool:
    """PP-035: queue a re-check of a card older than ``freshness.recheck_days`` before the first touch. True
    when the lead must wait for it; False when that re-check already ran (draft with the card we have)."""
    key = f"recheck:{lead.id}:{card.get('built_at')}"
    prior = session.scalars(select(Job).where(Job.idempotency_key == f"agent.person_profiler:{key}")).first()
    if prior is not None and prior.status not in OPEN:
        return False
    cc = session.get_one(CampaignCompany, lead.campaign_company_id)
    _agent_job(
        session,
        "person_profiler",
        {"lead_id": lead.id, "first_touch_due": clock.now().date().isoformat(), "recheck": True},
        key=key,
        clock=clock,
        campaign_id=campaign_id,
        lead_id=lead.id,
        company_id=cc.company_id,
    )
    return True


def _has_verified_contact(session: Session, lead: Lead, channel: str) -> bool:
    from paralax.db.models import ContactPoint

    return (
        session.scalar(
            select(ContactPoint.id).where(
                ContactPoint.person_id == lead.person_id,
                ContactPoint.channel == channel,
                ContactPoint.verification == "verified",
                ContactPoint.erased_at.is_(None),
            )
        )
        is not None
    )


@handler("pipeline.request_sample")
def request_sample(ctx: JobContext, job: Job) -> dict[str, Any]:
    from paralax.services.batches import request_sample_approval

    s, clock = ctx.session, ctx.clock
    campaign_id, batch_id = job.payload["campaign_id"], job.payload["batch_id"]
    # rolling approvals: wait only for THIS batch's drafts, not for another approval's
    batch_open = [
        j
        for j in s.scalars(
            select(Job).where(
                Job.campaign_id == campaign_id, Job.kind == "agent.copywriter", Job.status.in_(OPEN)
            )
        )
        if ((j.payload or {}).get("input") or {}).get("batch_id") in (batch_id, None)
    ]
    if batch_open:
        enqueue(
            s,
            kind="pipeline.request_sample",
            payload=job.payload,
            idempotency_key=f"pipeline.request_sample:{batch_id}:{clock.now().isoformat()}",
            run_after=clock.now() + CHECK_DELAY,
            campaign_id=campaign_id,
            clock=clock,
        )
        return {"waiting_for_copywriter": True}
    batch = s.get_one(MessageBatch, batch_id)
    messages = list(s.scalars(select(Message).where(Message.batch_id == batch.id)))
    if not messages:
        batch.status = "returned"
        return {"no_messages": True}
    approval = request_sample_approval(s, batch, requested_by="pipeline", clock=clock)
    not_before = _not_before_by_lead(s, batch.id)
    for m in messages:
        lead = s.get_one(Lead, m.lead_id)
        cc = s.get_one(CampaignCompany, lead.campaign_company_id)
        nb = not_before.get(lead.id)
        send = enqueue(
            s,
            kind="message.send",
            payload={"message_id": m.id},
            idempotency_key=f"message.send:{m.id}",
            run_after=nb if nb is not None and nb > clock.now() else None,
            lead_id=lead.id,
            campaign_id=campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
        set_waiting(s, send, f"approval:{approval.id}")
    return {"sample_approval_id": approval.id, "messages": len(messages)}


def _not_before_by_lead(session: Session, batch_id: str) -> dict[str, Any]:
    """The Channel Strategist's earliest first-touch time per lead in this batch (``not_before`` on the
    Copywriter job input), so the send job is not due before it."""
    from datetime import datetime

    out: dict[str, Any] = {}
    for j in session.scalars(select(Job).where(Job.kind == "agent.copywriter")):
        inp = dict((j.payload or {}).get("input") or {})
        if inp.get("batch_id") != batch_id or not inp.get("not_before") or not j.lead_id:
            continue
        try:
            out[j.lead_id] = _aware(datetime.fromisoformat(str(inp["not_before"])))
        except ValueError:
            continue
    return out


def install() -> None:
    """Register the agents' job handlers and the pipeline hooks (called when the worker loads handlers)."""
    from paralax.agents.registry import agent_job_handler, register_after_hook

    hooks = {
        "market_mapper": _after_market_mapper,
        "qualifier": _after_qualifier,
        "proxy_researcher": _after_proxy,
        "report_builder": _after_report_builder,
        "buyer_mapper": _after_buyer_mapper,
        "contact_finder": _after_contact_finder,
        "person_profiler": _after_person_profiler,
        "copywriter": _after_copywriter,
    }
    for agent in AGENTS:
        try:
            importlib.import_module(f"paralax.agents.{agent}.agent")
        except ModuleNotFoundError:
            continue  # agent not built yet
        agent_job_handler(agent)
        if agent in hooks:
            register_after_hook(agent, hooks[agent])
    try:
        from paralax.adapters.impl.email_smtp import register_smtp_senders

        register_smtp_senders()
    except ImportError:
        pass
    from paralax.adapters.impl.email_seed import register_seed_sender

    register_seed_sender()


install()
