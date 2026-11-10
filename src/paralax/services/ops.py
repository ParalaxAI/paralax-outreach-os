"""Operational views and actions for the dashboard: health, queue counts, kill switches, alerts, suppression.

Collaborators built elsewhere (alerts service, suppression) are imported lazily so the dashboard keeps
working while they are being built. No commits here; the caller owns the transaction.
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event
from paralax.db.models import Heartbeat, Job, KillSwitch, Suppression, User

log = logging.getLogger(__name__)

SUPPRESSION_TYPES = ("email", "phone", "linkedin", "domain", "company")
JOB_STATUSES = ("queued", "running", "waiting", "succeeded", "failed", "dead", "cancelled")


def _lazy(module: str, attr: str) -> Any:
    return getattr(importlib.import_module(module), attr)


# ---------------------------------------------------------------- health


@dataclass
class HeartbeatView:
    process: str
    role: str
    host: str
    version: str
    last_beat_at: datetime
    age_seconds: float
    stale: bool


def heartbeats(
    session: Session, *, stale_after_seconds: int, clock: Clock | None = None
) -> list[HeartbeatView]:
    now = (clock or SystemClock()).now()
    out = []
    for hb in session.scalars(select(Heartbeat).order_by(Heartbeat.role, Heartbeat.process)).all():
        age = (now - hb.last_beat_at).total_seconds()
        out.append(
            HeartbeatView(
                process=hb.process,
                role=hb.role,
                host=hb.host,
                version=hb.version,
                last_beat_at=hb.last_beat_at,
                age_seconds=age,
                stale=age > stale_after_seconds,
            )
        )
    return out


def queue_counts(session: Session) -> dict[str, int]:
    rows = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    counts = {s: 0 for s in JOB_STATUSES}
    for status, n in rows:
        counts[status] = int(n)
    return counts


# ---------------------------------------------------------------- kill switches


def kill_switches(session: Session) -> list[KillSwitch]:
    return list(session.scalars(select(KillSwitch).order_by(KillSwitch.scope, KillSwitch.scope_ref)).all())


def global_kill_switch(session: Session) -> KillSwitch | None:
    return session.scalars(
        select(KillSwitch).where(KillSwitch.scope == "global").order_by(KillSwitch.created_at).limit(1)
    ).first()


def set_global_kill_switch(
    session: Session, *, engaged: bool, user: User, reason: str = "", clock: Clock | None = None
) -> KillSwitch:
    """Engage or release the GLOBAL kill switch (admins only; the caller checks the role)."""
    if user.role != "admin":
        raise PermissionError("Only an admin can change the global kill switch.")
    clock = clock or SystemClock()
    ks = global_kill_switch(session)
    if ks is None:
        ks = KillSwitch(scope="global", scope_ref="", engaged=engaged)
        session.add(ks)
    ks.engaged = engaged
    ks.reason = (reason or "").strip()
    ks.set_by = user.id
    session.flush()
    record_event(
        session,
        entity_type="kill_switch",
        entity_id=ks.id,
        type="kill_switch.engaged" if engaged else "kill_switch.released",
        actor_type="user",
        actor_id=user.id,
        payload={"scope": "global", "reason": ks.reason},
        clock=clock,
    )
    session.flush()
    return ks


GO_LIVE_HOLD = "go_live_hold"


def go_live_hold(session: Session) -> KillSwitch | None:
    return session.scalars(
        select(KillSwitch).where(KillSwitch.scope == GO_LIVE_HOLD).order_by(KillSwitch.created_at).limit(1)
    ).first()


def is_held(session: Session) -> bool:
    """True while the go-live hold is on: no gated message and no mystery-shop enquiry reaches a real company.
    Tests to the owner's own test number (`paralax whatsapp-test`) are not affected."""
    ks = go_live_hold(session)
    return bool(ks and ks.engaged)


def set_go_live_hold(
    session: Session,
    *,
    held: bool,
    user: User | None,
    reason: str = "",
    clock: Clock | None = None,
    actor: str = "",
) -> KillSwitch:
    """Hold (or release) everything that would reach a real company. Releasing is the owner's go-live: only
    an admin user can do it, from Home. Holding may also come from the CLI (``actor``)."""
    if not held and (user is None or user.role != "admin"):
        raise PermissionError("Only an admin can switch Go live on.")
    if user is not None and user.role != "admin":
        raise PermissionError("Only an admin can change the go-live hold.")
    clock = clock or SystemClock()
    ks = go_live_hold(session)
    if ks is None:
        ks = KillSwitch(scope=GO_LIVE_HOLD, scope_ref="", engaged=held)
        session.add(ks)
    ks.engaged = held
    ks.reason = (reason or "").strip()
    ks.set_by = user.id if user is not None else (actor or "cli")
    session.flush()
    record_event(
        session,
        entity_type="kill_switch",
        entity_id=ks.id,
        type="go_live.held" if held else "go_live.released",
        actor_type="user" if user is not None else "system",
        actor_id=user.id if user is not None else (actor or "cli"),
        payload={"scope": GO_LIVE_HOLD, "reason": ks.reason},
        clock=clock,
    )
    session.flush()
    return ks


# ---------------------------------------------------------------- alerts (lazy)


def safe_open_alerts(session: Session, min_severity: str = "warning") -> list[Any]:
    """Open alerts from the alerts service; empty if that service is not available yet."""
    try:
        open_alerts = _lazy("paralax.alerts.service", "open_alerts")
    except (ImportError, AttributeError):
        return []
    try:
        return list(open_alerts(session, min_severity=min_severity))
    except Exception:  # the banner must never take a page down
        log.exception("open_alerts failed")
        session.rollback()
        return []


def acknowledge_alert(session: Session, alert_id: str, *, user: User, clock: Clock | None = None) -> Any:
    fn = _lazy("paralax.alerts.service", "acknowledge_alert")
    return fn(session, alert_id, user.id, clock or SystemClock())


def resolve_alert(session: Session, alert_id: str, *, clock: Clock | None = None) -> Any:
    fn = _lazy("paralax.alerts.service", "resolve_alert")
    return fn(session, alert_id, clock or SystemClock())


# ---------------------------------------------------------------- suppression


def add_suppression(
    session: Session, *, type: str, value: str, reason: str, user: User, clock: Clock | None = None
) -> Any:
    """Suppress a contact everywhere. There is deliberately no remove function."""
    type = (type or "").strip().lower()
    value = (value or "").strip()
    if type not in SUPPRESSION_TYPES:
        raise ValueError(f"Unknown suppression type '{type}'.")
    if not value:
        raise ValueError("A value is required.")
    reason = ((reason or "").strip() or "manual")[:64]
    suppress = _lazy("paralax.domain.suppression", "suppress")
    return suppress(
        session,
        type=type,
        value=value,
        reason=reason,
        source="dashboard",
        created_by=user.id,
        clock=clock or SystemClock(),
    )


def recent_suppressions(session: Session, limit: int = 200) -> list[Suppression]:
    return list(
        session.scalars(select(Suppression).order_by(Suppression.created_at.desc()).limit(limit)).all()
    )
