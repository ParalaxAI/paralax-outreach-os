"""Job ``retention.run`` (daily, queued by the scheduler): ``services.retention.run_retention``.

``payload.dry_run`` (bool) runs it without writing anything; ``payload.months`` overrides RETENTION_MONTHS.
"""

from __future__ import annotations

from typing import Any

from paralax.orchestrator.handlers import JobContext, handler


@handler("retention.run")
def handle_retention(ctx: JobContext, job: Any) -> dict[str, Any]:
    from paralax.services.retention import run_retention

    payload = dict(job.payload or {})
    months = payload.get("months") or getattr(ctx.settings, "retention_months", None)
    res = run_retention(ctx.session, clock=ctx.clock, months=months, dry_run=bool(payload.get("dry_run")))
    return res.as_dict()
