"""Watchdog: stale worker/scheduler heartbeats -> ``worker_down``; old code version -> ``stale_version``."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.adapters.capabilities.notifier import Notifier
from paralax.alerts.service import find_open_alert, latest_alert, raise_alert, resolve_open
from paralax.core.clock import Clock
from paralax.core.config import Settings
from paralax.core.version import code_version
from paralax.db.models import Heartbeat

WATCHED_ROLES = ("worker", "scheduler")


def check(
    session: Session, clock: Clock, settings: Settings, notifier: Notifier | None = None
) -> dict[str, Any]:
    """Raise/resolve heartbeat alerts. Returns a summary. Flushes; the caller commits."""
    now = clock.now()
    stale_after = timedelta(seconds=settings.heartbeat_stale_seconds)
    current = code_version()
    summary: dict[str, list[str]] = {"down": [], "recovered": [], "stale_version": []}

    for hb in session.scalars(select(Heartbeat).where(Heartbeat.role.in_(WATCHED_ROLES))):
        down_key = f"worker_down:{hb.process}"
        age = now - hb.last_beat_at
        if age > stale_after:
            summary["down"].append(hb.process)
            prior = latest_alert(session, down_key)
            # Already reported this outage and a human resolved it: don't re-alert until it beats again.
            if prior is not None and prior.resolved_at is not None and prior.last_seen_at > hb.last_beat_at:
                continue
            raise_alert(
                session,
                severity="critical",
                kind="worker_down",
                dedupe_key=down_key,
                subject=f"{hb.role.capitalize()} down: {hb.process}",
                message=(
                    f"No heartbeat from {hb.process} (role {hb.role}, host {hb.host}, version {hb.version}) "
                    f"since {hb.last_beat_at.isoformat()} ({int(age.total_seconds())}s ago; "
                    f"threshold {settings.heartbeat_stale_seconds}s)."
                ),
                clock=clock,
                notifier=notifier,
            )
            continue

        if find_open_alert(session, down_key) is not None:
            resolve_open(session, down_key, clock=clock)
            summary["recovered"].append(hb.process)

        if hb.role != "worker":
            continue
        version_key = f"stale_version:{hb.process}"
        if hb.version != current:
            summary["stale_version"].append(hb.process)
            prior = latest_alert(session, version_key)
            resolved_same = (
                prior is not None
                and prior.resolved_at is not None
                and f"runs version {hb.version};" in prior.message
            )
            if resolved_same:
                continue  # a human resolved the alert for this exact version
            raise_alert(
                session,
                severity="critical",
                kind="stale_version",
                dedupe_key=version_key,
                subject=f"Worker on old code: {hb.process}",
                message=f"{hb.process} runs version {hb.version}; current code is {current}. Restart it.",
                clock=clock,
                notifier=notifier,
            )
        elif find_open_alert(session, version_key) is not None:
            resolve_open(session, version_key, clock=clock)

    session.flush()
    return summary
