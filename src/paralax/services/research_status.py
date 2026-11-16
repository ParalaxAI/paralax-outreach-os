"""Read-only: for each company in a campaign, what did the research actually measure?

A company can look "researched" while nothing was measured: no Google place id, no website, the WhatsApp
enquiry deferred or still waiting for a reply. This lists, per company, the methods that ran, the ones skipped
(with the reason), the findings stored, the enquiry state and whether the Qualifier has scored it, and labels
the company ``nothing_measured`` when it has no measured finding. It changes nothing."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.report_builder.pages import peer_progress
from paralax.db.models import CampaignCompany, Company, Finding, Job, Report, ResearchEnquiry


def _enquiry_label(row: ResearchEnquiry | None) -> str:
    if row is None:
        return "none"
    if (row.extra or {}).get("finalized_at"):
        return f"finished ({row.stop_reason or row.status})"
    return "waiting for a reply" if row.status == "open" else row.status


def research_status(session: Session, campaign_id: str) -> list[dict[str, Any]]:
    ccs = list(
        session.scalars(
            select(CampaignCompany)
            .where(CampaignCompany.campaign_id == campaign_id)
            .order_by(CampaignCompany.id)
        )
    )
    names = {
        c.id: c.name
        for c in session.scalars(select(Company).where(Company.id.in_([cc.company_id for cc in ccs])))
    }
    last_run: dict[str, Job] = {}
    for job in session.scalars(
        select(Job)
        .where(
            Job.campaign_id == campaign_id,
            Job.kind == "agent.proxy_researcher",
            Job.status == "succeeded",
        )
        .order_by(Job.finished_at)
    ):
        cc_id = (job.payload.get("input") or {}).get("campaign_company_id")
        if cc_id:
            last_run[cc_id] = job  # the newest run per company wins
    enquiries = {
        e.campaign_company_id: e
        for e in session.scalars(select(ResearchEnquiry).where(ResearchEnquiry.campaign_id == campaign_id))
    }
    rb_defaults = dict(KnowledgeBase.load("report_builder").defaults)
    out: list[dict[str, Any]] = []
    for cc in ccs:
        total = int(
            session.scalar(
                select(func.count(Finding.id)).where(
                    Finding.company_id == cc.company_id, Finding.campaign_id == campaign_id
                )
            )
            or 0
        )
        measured = int(
            session.scalar(
                select(func.count(Finding.id)).where(
                    Finding.company_id == cc.company_id,
                    Finding.campaign_id == campaign_id,
                    Finding.kind == "measured",
                )
            )
            or 0
        )
        run = last_run.get(cc.id)
        methods = ((run.result or {}).get("output") or {}).get("methods") or {} if run is not None else {}
        enquiry = enquiries.get(cc.id)
        report = session.scalars(
            select(Report).where(Report.campaign_company_id == cc.id).order_by(Report.version.desc())
        ).first()
        out.append(
            {
                "campaign_company_id": cc.id,
                "company": names.get(cc.company_id, cc.company_id),
                "researched": run is not None,
                "methods_run": list(methods.get("run") or []) + list(methods.get("started") or []),
                "methods_skipped": [
                    f"{m.get('method')}: {m.get('reason')}"
                    for m in (methods.get("skipped") or []) + (methods.get("unavailable") or [])
                    if isinstance(m, dict)
                ],
                "findings": total,
                "measured": measured,
                "enquiry": _enquiry_label(enquiry),
                "report_version": report.version if report is not None else None,
                "rank_progress": (
                    peer_progress(report.peers or 0, rb_defaults)["text"] if report is not None else ""
                ),
                "priority": cc.priority,
                "status": cc.status,
                "flag": (
                    "not_researched"
                    if run is None
                    else "waiting_for_enquiry"
                    if enquiry is not None and not (enquiry.extra or {}).get("finalized_at")
                    else "nothing_measured"
                    if measured == 0
                    else ""
                ),
            }
        )
    return out
