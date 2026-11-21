"""Job handler ``company.summarize``: write (or refresh) one company's summary (services/company_summary.py).

Queued by the Report Builder's after-run hook for each P1/P2 company it reported on; drafting
(``pipeline.draft_first_touches``) also makes sure every lead's company has a current summary first.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from paralax.db.models import CampaignCompany, Job
from paralax.orchestrator.handlers import JobContext, handler

# Tests swap this for a FakeLLM factory: fn(job_ctx, job) -> LLM.
LLM_FACTORY: Callable[[JobContext, Job], Any] | None = None


def summary_llm(ctx: JobContext, job: Job) -> Any:
    """The LLM for a summary: the test factory, else the one the Report Builder's handler would use."""
    if LLM_FACTORY is not None:
        return LLM_FACTORY(ctx, job)
    try:
        from paralax.agents.registry import agent_llm

        return agent_llm(ctx, "report_builder", job)
    except Exception:  # noqa: BLE001 - no model configured: the summary is written from the facts alone
        return None


@handler("company.summarize")
def summarize(ctx: JobContext, job: Job) -> dict[str, Any]:
    from paralax.services.company_summary import ensure_summary

    cc = ctx.session.get(CampaignCompany, str((job.payload or {}).get("campaign_company_id", "")))
    if cc is None:
        return {"skipped": "company gone"}
    row, created = ensure_summary(
        ctx.session, cc, llm=summary_llm(ctx, job), clock=ctx.clock, accept_fallback=False
    )
    return {
        "summary_id": row.id,
        "version": row.version,
        "created": created,
        "generated_by": row.generated_by,
    }
