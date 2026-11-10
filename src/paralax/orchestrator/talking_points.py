"""Job ``talking_points.collect``: dated, cited talking points before the person cards (owner task, 10 Nov).

Payload: ``{"campaign_company_id": ...}`` for one approved company, or ``{"campaign_id": ...}`` for every
approved company of a campaign. Optional: ``force`` (ignore ``refresh_days``), ``config`` (overrides of
``talking_points/config.yaml``, e.g. caps). Findings and events are written in the job's transaction.
"""

from __future__ import annotations

from typing import Any

from paralax.orchestrator.errors import Permanent
from paralax.orchestrator.handlers import JobContext, handler

JOB_KIND = "talking_points.collect"


@handler(JOB_KIND)
def handle_collect(ctx: JobContext, job: Any) -> dict[str, Any]:
    from paralax.talking_points import collect_for_campaign, collect_talking_points

    payload = dict(job.payload or {})
    opts = {"force": bool(payload.get("force")), "config": payload.get("config") or None}
    if payload.get("campaign_company_id"):
        return collect_talking_points(
            ctx.session, str(payload["campaign_company_id"]), clock=ctx.clock, job_id=job.id, **opts
        )
    if payload.get("campaign_id"):
        return {
            "companies": collect_for_campaign(
                ctx.session, str(payload["campaign_id"]), clock=ctx.clock, job_id=job.id, **opts
            )
        }
    raise Permanent("talking_points.collect needs campaign_company_id or campaign_id")
