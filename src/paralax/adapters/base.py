"""Adapter middleware. Every external call is timed and metered into ``adapter_calls``."""

from __future__ import annotations

import time
from collections.abc import Callable

from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.models import AdapterCall


def metered_call[T](
    session: Session,
    *,
    capability: str,
    implementation: str,
    fn: Callable[[], T],
    campaign_id: str | None = None,
    job_id: str | None = None,
    cost_usd: float = 0.0,
    units: float = 0.0,
    clock: Clock,
) -> T:
    """Run ``fn()``; write an AdapterCall row (ok or error_class) and re-raise any error.

    The row is added to ``session``; it is committed with the caller's transaction.
    """
    started_at = clock.now()
    t0 = time.perf_counter()
    ok, error_class = True, ""
    try:
        return fn()
    except Exception as exc:
        ok, error_class = False, type(exc).__name__[:64]
        raise
    finally:
        session.add(
            AdapterCall(
                capability=capability,
                implementation=implementation,
                campaign_id=campaign_id,
                job_id=job_id,
                started_at=started_at,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                ok=ok,
                error_class=error_class,
                units=units,
                cost_usd=cost_usd,
            )
        )
