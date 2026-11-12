"""Alert centre. Repeats are grouped by ``dedupe_key``; new critical alerts are emailed once."""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.adapters.capabilities.notifier import Notifier
from paralax.core.clock import Clock
from paralax.core.logging import redact
from paralax.db.models import Alert

log = logging.getLogger(__name__)

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


def _rank(severity: str) -> int:
    try:
        return SEVERITY_RANK[severity]
    except KeyError:
        raise ValueError(f"unknown severity {severity!r}; use one of {sorted(SEVERITY_RANK)}") from None


def find_open_alert(session: Session, dedupe_key: str) -> Alert | None:
    return session.scalars(
        select(Alert)
        .where(Alert.dedupe_key == dedupe_key, Alert.resolved_at.is_(None))
        .order_by(Alert.last_seen_at.desc())
        .limit(1)
    ).first()


def latest_alert(session: Session, dedupe_key: str) -> Alert | None:
    """Most recent alert for a key, resolved or not."""
    return session.scalars(
        select(Alert).where(Alert.dedupe_key == dedupe_key).order_by(Alert.last_seen_at.desc()).limit(1)
    ).first()


def _email_body(alert: Alert, now: datetime) -> str:
    return (
        f"{alert.subject}\n\n"
        f"{alert.message}\n\n"
        f"severity: {alert.severity}\nkind: {alert.kind}\nkey: {alert.dedupe_key}\n"
        f"first seen: {now.isoformat()}\n\n"
        "Open the Paralax dashboard alert centre to acknowledge or resolve it."
    )


def raise_alert(
    session: Session,
    *,
    severity: str,
    kind: str,
    dedupe_key: str,
    subject: str,
    message: str = "",
    clock: Clock,
    notifier: Notifier | None = None,
) -> Alert:
    """Create or group an alert. Never raises because of the notifier."""
    _rank(severity)
    now = clock.now()
    existing = find_open_alert(session, dedupe_key)
    if existing is not None:
        existing.occurrences += 1
        existing.last_seen_at = now
        if message:
            existing.message = message
        if _rank(severity) > _rank(existing.severity):
            existing.severity = severity
            if severity == "critical" and existing.emailed_at is None:
                _email_critical(existing, notifier, now)  # a warning that became critical is emailed once
        session.flush()
        return existing

    alert = Alert(
        severity=severity,
        kind=kind,
        dedupe_key=dedupe_key[:200],
        subject=subject[:300],
        message=message,
        occurrences=1,
        last_seen_at=now,
    )
    session.add(alert)
    session.flush()
    log.warning("alert raised [%s] %s: %s", severity, kind, subject)

    if severity == "critical":
        _email_critical(alert, notifier, now)
        session.flush()
    return alert


def _email_critical(alert: Alert, notifier: Notifier | None, now: datetime) -> None:
    """Email a critical alert. Never raises. With no alert email configured (log-only notifier) the alert
    keeps ``emailed_at`` as before but says so in ``email_error``: never mistaken for a sent email."""
    try:
        if notifier is None:
            from paralax.adapters.notifier_factory import get_notifier

            notifier = get_notifier()
        notifier.send(alert.subject, _email_body(alert, now))
        alert.emailed_at = now
        if type(notifier).__name__ == "LogOnlyNotifier":
            alert.email_error = "alert email not configured: shown on the dashboard only"
    except Exception as exc:  # a notifier failure must never break the caller
        alert.email_error = redact(f"{type(exc).__name__}: {exc}")[:2000]
        log.error("alert email failed for %s: %s", alert.dedupe_key, alert.email_error)


def _load(session: Session, alert: Alert | str) -> Alert:
    if isinstance(alert, Alert):
        return alert if alert in session else session.get_one(Alert, alert.id)
    return session.get_one(Alert, alert)


def acknowledge_alert(session: Session, alert: Alert | str, *, user_id: str | None, clock: Clock) -> Alert:
    a = _load(session, alert)
    if a.acknowledged_at is None:
        a.acknowledged_at = clock.now()
        a.acknowledged_by = user_id
    session.flush()
    return a


def resolve_alert(session: Session, alert: Alert | str, *, clock: Clock) -> Alert:
    a = _load(session, alert)
    if a.resolved_at is None:
        a.resolved_at = clock.now()
    session.flush()
    return a


def resolve_open(session: Session, dedupe_key: str, *, clock: Clock) -> int:
    """Resolve every open alert with this key. Returns how many."""
    rows = session.scalars(select(Alert).where(Alert.dedupe_key == dedupe_key, Alert.resolved_at.is_(None)))
    n = 0
    for a in rows:
        a.resolved_at = clock.now()
        n += 1
    session.flush()
    return n


def open_alerts(session: Session, min_severity: str = "warning") -> list[Alert]:
    """Unresolved alerts at or above ``min_severity``, most severe then most recent first."""
    floor = _rank(min_severity)
    levels = [s for s, r in SEVERITY_RANK.items() if r >= floor]
    rows = list(session.scalars(select(Alert).where(Alert.resolved_at.is_(None), Alert.severity.in_(levels))))
    rows.sort(key=lambda a: (-_rank(a.severity), -a.last_seen_at.timestamp()))
    return rows
