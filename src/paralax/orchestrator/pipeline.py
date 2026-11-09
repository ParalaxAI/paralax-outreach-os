"""Campaign pipeline: chains the agents after a brief is approved (Day 2 MVP, email).

    research.start
      → agent.market_mapper {campaign_id}                      (companies, company contacts)
      → agent.qualifier {campaign_company_id}  per company     (scores, priority)
      → agent.proxy_researcher {campaign_company_id}  P1/P2    (findings + evidence)
      → pipeline.research_check  (all research done?)  → agent.report_builder {campaign_id}
      → Gate 2: target-list approval (P1/P2 with a report)    [human]
      → pipeline.find_contacts: agent.contact_finder {campaign_company_id} per APPROVED company
        (verified WhatsApp numbers, emails, LinkedIn ids; source + collected_at)
      → pipeline.contacts_check (no contact search due soon?)
      → pipeline.draft_first_touches: batch + agent.copywriter per lead (jab1, email by default)
      → pipeline.request_sample: when all drafts exist → Gate 3 sample approval   [human]
      → message.send per message (account from the pool → all gates → outbox)

Each agent's after-run hook persists its domain rows (agents/<name>/persist.py) and enqueues the next step
in the same transaction. `settings.pipeline_mode == "stub"` keeps the Day-1 demo pipeline (demo DB, tests).
"""

from __future__ import annotations

import importlib
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import CampaignCompany, Job, Lead, Message, MessageBatch, Report
from paralax.orchestrator.handlers import JobContext, handler
from paralax.orchestrator.queue import enqueue, set_waiting

AGENTS = ("market_mapper", "qualifier", "proxy_researcher", "report_builder", "contact_finder", "copywriter")
RESEARCH_KINDS = ("agent.market_mapper", "agent.qualifier", "agent.proxy_researcher")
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
    return enqueue(
        session,
        kind=f"agent.{agent}",
        payload={"input": inp},
        idempotency_key=f"agent.{agent}:{key}",
        run_after=run_after,
        clock=clock,
        **ids,
    )


# ------------------------------------------------------------------------------------------- entry


@handler("research.start")
def research_start(ctx: JobContext, job: Job) -> dict[str, Any]:
    campaign_id = job.payload.get("campaign_id") or job.campaign_id
    if getattr(ctx.settings, "pipeline_mode", "real") == "stub":
        from paralax.orchestrator.stub_pipeline import research_start as stub

        return {"mode": "stub", **stub(ctx, job)}
    _agent_job(
        ctx.session,
        "market_mapper",
        {"campaign_id": campaign_id},
        key=campaign_id,
        clock=ctx.clock,
        campaign_id=campaign_id,
    )
    return {"mode": "real", "next": "agent.market_mapper"}


# ------------------------------------------------------------------------------------------- hooks


def _after_market_mapper(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    s, clock, campaign_id = jctx.session, jctx.clock, job.campaign_id
    out = _persist("market_mapper")(s, result, campaign_id=campaign_id, clock=clock) or {}
    ccs = out.get("campaign_company_ids") or [
        cc.id for cc in s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id))
    ]
    for cc_id in ccs:
        cc = s.get(CampaignCompany, cc_id)
        _agent_job(
            s,
            "qualifier",
            {"campaign_company_id": cc_id},
            key=cc_id,
            clock=clock,
            campaign_id=campaign_id,
            company_id=cc.company_id if cc else None,
        )
    _schedule_research_check(s, campaign_id, clock)
    return {"persisted": out, "qualifier_jobs": len(ccs)}


def _after_qualifier(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    s, clock = jctx.session, jctx.clock
    out = _persist("qualifier")(s, result, campaign_id=job.campaign_id, clock=clock) or {}
    cc_id = (job.payload.get("input") or {}).get("campaign_company_id")
    cc = s.get(CampaignCompany, cc_id) if cc_id else None
    research = False
    if cc is not None and cc.priority in (1, 2):
        _agent_job(
            s,
            "proxy_researcher",
            {"campaign_company_id": cc.id},
            key=cc.id,
            clock=clock,
            campaign_id=job.campaign_id,
            company_id=cc.company_id,
        )
        research = True
    _schedule_research_check(s, job.campaign_id, clock)
    return {"persisted": out, "proxy_research": research}


def _after_proxy(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    out = (
        _persist("proxy_researcher")(jctx.session, result, campaign_id=job.campaign_id, clock=jctx.clock)
        or {}
    )
    _schedule_research_check(jctx.session, job.campaign_id, jctx.clock)
    return {"persisted": out}


def _after_report_builder(jctx: Any, job: Job, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    from paralax.services.target_lists import request_target_list_approval

    s, clock, campaign_id = jctx.session, jctx.clock, job.campaign_id
    out = _persist("report_builder")(s, result, campaign_id=campaign_id, clock=clock) or {}
    out["peer_count_findings"] = _store_peer_count_findings(s, campaign_id, clock)
    reported = {r.campaign_company_id for r in s.scalars(select(Report))}
    targets = [
        cc.id
        for cc in s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id))
        if cc.priority in (1, 2) and cc.id in reported
    ]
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
    return {"persisted": out, "targets": len(targets), "target_list_approval_id": approval.id}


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
    return {"persisted": persisted, "follow_up": follow}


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
    if _open_jobs(ctx.session, campaign_id, RESEARCH_KINDS):
        return {"waiting": True}
    _agent_job(
        ctx.session,
        "report_builder",
        {"campaign_id": campaign_id},
        key=campaign_id,
        clock=ctx.clock,
        campaign_id=campaign_id,
    )
    return {"report_builder": "queued"}


def _contact_finder_installed() -> bool:
    from paralax.agents.registry import list_agents

    return "contact_finder" in list_agents()


def _enqueue_drafts(session: Session, campaign_id: str, approval_id: str, clock: Clock) -> Job:
    return enqueue(
        session,
        kind="pipeline.draft_first_touches",
        payload={"campaign_id": campaign_id},
        idempotency_key=f"pipeline.draft_first_touches:{approval_id}",
        campaign_id=campaign_id,
        clock=clock,
    )


@handler("pipeline.find_contacts")
def find_contacts(ctx: JobContext, job: Job) -> dict[str, Any]:
    """After Gate 2: the Contact Finder for every company on the APPROVED target list, before the Copywriter,
    so first touches (WhatsApp first) go to verified contacts with a source and a date."""
    s, clock = ctx.session, ctx.clock
    campaign_id, approval_id = job.payload["campaign_id"], job.payload.get("approval_id") or job.id
    if not _contact_finder_installed():
        _enqueue_drafts(s, campaign_id, approval_id, clock)
        return {"contact_finder": "not installed", "next": "pipeline.draft_first_touches"}
    ccs = list(
        s.scalars(
            select(CampaignCompany).where(
                CampaignCompany.campaign_id == campaign_id, CampaignCompany.in_approved_target_list.is_(True)
            )
        )
    )
    for cc in ccs:
        _agent_job(
            s,
            "contact_finder",
            {"campaign_company_id": cc.id},
            key=f"{cc.id}:{approval_id}",
            clock=clock,
            campaign_id=campaign_id,
            company_id=cc.company_id,
        )
    enqueue(
        s,
        kind="pipeline.contacts_check",
        payload={"campaign_id": campaign_id, "approval_id": approval_id},
        idempotency_key=f"pipeline.contacts_check:{approval_id}:{clock.now().isoformat()}",
        run_after=clock.now() + CHECK_DELAY,
        campaign_id=campaign_id,
        clock=clock,
    )
    return {"contact_finder_jobs": len(ccs)}


def _aware(dt: Any) -> Any:
    from datetime import UTC

    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


@handler("pipeline.contacts_check")
def contacts_check(ctx: JobContext, job: Job) -> dict[str, Any]:
    """Draft once no contact search for the campaign is due within CONTACTS_WAIT."""
    s, clock = ctx.session, ctx.clock
    campaign_id, approval_id = job.payload["campaign_id"], job.payload["approval_id"]
    horizon = clock.now() + CONTACTS_WAIT
    due = [
        j
        for j in s.scalars(
            select(Job).where(
                Job.campaign_id == campaign_id, Job.kind == "agent.contact_finder", Job.status.in_(OPEN)
            )
        )
        if j.run_after is None or _aware(j.run_after) <= horizon
    ]
    if due:
        enqueue(
            s,
            kind="pipeline.contacts_check",
            payload=job.payload,
            idempotency_key=f"pipeline.contacts_check:{approval_id}:{clock.now().isoformat()}",
            run_after=clock.now() + CHECK_DELAY,
            campaign_id=campaign_id,
            clock=clock,
        )
        return {"waiting_for_contact_finder": len(due)}
    _enqueue_drafts(s, campaign_id, approval_id, clock)
    return {"next": "pipeline.draft_first_touches"}


# Until the Channel Strategist (Day 5): the approved brief's ticked channels decide, in this order.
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

    ``payload["channel"]`` forces one channel. Otherwise the approved brief's ticked channels decide (see
    FIRST_TOUCH_ORDER). On a chat channel (WhatsApp, LinkedIn) only leads with a VERIFIED contact point on it
    are drafted; the gates still block anything unverified at send time. One batch (and one sample) per
    channel.
    """
    s, clock = ctx.session, ctx.clock
    campaign_id = job.payload["campaign_id"]
    forced = job.payload.get("channel")
    channels = [str(forced)] if forced else _brief_channels(s, campaign_id)
    leads = list(
        s.scalars(
            select(Lead)
            .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
            .where(
                Lead.campaign_id == campaign_id,
                CampaignCompany.in_approved_target_list.is_(True),
                Lead.state == "new",
                Lead.wave == 1,
            )
        )
    )
    by_channel: dict[str, list[Lead]] = {c: [] for c in channels}
    for lead in leads:
        for ch in channels:
            if ch in CHAT_CHANNELS and not _has_verified_contact(s, lead, ch):
                continue
            by_channel[ch].append(lead)
            break
    out: dict[str, Any] = {"batches": {}, "copywriter_jobs": 0}
    for channel, chan_leads in by_channel.items():
        if not chan_leads:
            continue
        batch = MessageBatch(
            campaign_id=campaign_id, channel=channel, planned_for=clock.now().date().isoformat()
        )
        s.add(batch)
        s.flush()
        for lead in chan_leads:
            cc = s.get_one(CampaignCompany, lead.campaign_company_id)
            _agent_job(
                s,
                "copywriter",
                {"lead_id": lead.id, "step": "jab1", "channel": channel, "batch_id": batch.id},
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
    return out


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
    if _open_jobs(s, campaign_id, ("agent.copywriter",)):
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
    for m in messages:
        lead = s.get_one(Lead, m.lead_id)
        cc = s.get_one(CampaignCompany, lead.campaign_company_id)
        send = enqueue(
            s,
            kind="message.send",
            payload={"message_id": m.id},
            idempotency_key=f"message.send:{m.id}",
            lead_id=lead.id,
            campaign_id=campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
        set_waiting(s, send, f"approval:{approval.id}")
    return {"sample_approval_id": approval.id, "messages": len(messages)}


def install() -> None:
    """Register the agents' job handlers and the pipeline hooks (called when the worker loads handlers)."""
    from paralax.agents.registry import agent_job_handler, register_after_hook

    hooks = {
        "market_mapper": _after_market_mapper,
        "qualifier": _after_qualifier,
        "proxy_researcher": _after_proxy,
        "report_builder": _after_report_builder,
        "contact_finder": _after_contact_finder,
        "copywriter": _after_copywriter,
    }
    for agent in AGENTS:
        try:
            importlib.import_module(f"paralax.agents.{agent}.agent")
        except ModuleNotFoundError:
            continue  # agent not built yet
        agent_job_handler(agent)
        register_after_hook(agent, hooks[agent])
    try:
        from paralax.adapters.impl.email_smtp import register_smtp_senders

        register_smtp_senders()
    except ImportError:
        pass
    from paralax.adapters.impl.email_seed import register_seed_sender

    register_seed_sender()


install()
