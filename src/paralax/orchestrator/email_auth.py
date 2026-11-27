"""``email.auth_check``: the daily SPF/DKIM/DMARC check of every sending domain (``services.email_auth``).

Queued once a day by the scheduler. Under ``PARALAX_ENV=test`` it makes no DNS lookups (tests never touch the
network; adapters default to fakes there too) unless the job payload says ``force``.
"""

from __future__ import annotations

from typing import Any

from paralax.orchestrator.handlers import JobContext, handler


@handler("email.auth_check")
def handle_email_auth_check(ctx: JobContext, job: Any) -> dict[str, Any]:
    from paralax.services.email_auth import refresh_domains

    payload = dict(job.payload or {})
    if getattr(ctx.settings, "paralax_env", "") == "test" and not payload.get("force"):
        return {"skipped": "test environment: no DNS lookups"}
    return refresh_domains(ctx.session, clock=ctx.clock, domain_ids=payload.get("domain_ids"))
