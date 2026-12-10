"""Stand-ins for collaborators built in parallel (evidence, suppression, queue, alerts).

Installed into sys.modules with monkeypatch so tests never depend on those modules existing yet.
"""

from __future__ import annotations

import hashlib
import sys
import types
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from paralax.db.models import Alert, Job, Suppression

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


@dataclass
class AllowItem:
    value: float
    unit: str
    source_field: str
    text: str


@dataclass
class Recorder:
    enqueued: list[dict[str, Any]] = field(default_factory=list)
    allowlist_calls: list[str] = field(default_factory=list)
    allow_items: list[AllowItem] = field(
        default_factory=lambda: [
            AllowItem(2, "minutes", "offer", "under 2 minutes"),
            AllowItem(24, "hours", "offer", "24 hours a day"),
        ]
    )


def install_fakes(monkeypatch) -> Recorder:  # type: ignore[no-untyped-def]
    rec = Recorder()

    evidence = types.ModuleType("paralax.domain.evidence")

    def allowlist_from_brief(brief):  # type: ignore[no-untyped-def]
        rec.allowlist_calls.append(brief.id)
        return list(rec.allow_items)

    evidence.allowlist_from_brief = allowlist_from_brief  # type: ignore[attr-defined]

    suppression = types.ModuleType("paralax.domain.suppression")

    def hash_value(type, value):  # type: ignore[no-untyped-def]  # noqa: A002
        return hashlib.sha256(f"test:{type}:{value.strip().lower()}".encode()).hexdigest()

    def suppress(session, *, type, value, reason, source="", created_by="", clock):  # type: ignore[no-untyped-def]  # noqa: A002
        h = hash_value(type, value)
        existing = session.scalars(
            select(Suppression).where(Suppression.type == type, Suppression.value_hash == h)
        ).first()
        if existing:
            return existing
        s = Suppression(
            type=type, value_hash=h, value_display=value, reason=reason, source=source, created_by=created_by
        )
        session.add(s)
        session.flush()
        return s

    suppression.hash_value = hash_value  # type: ignore[attr-defined]
    suppression.suppress = suppress  # type: ignore[attr-defined]

    def is_suppressed(session, *, contact_values=(), **_ignored):  # type: ignore[no-untyped-def]
        """Small faithful enough stand-in for dashboard flows that check contact-level DNC."""
        matched = []
        for kind, value in contact_values:
            kind = "phone" if kind in {"whatsapp", "sms"} else kind
            row = session.scalars(
                select(Suppression).where(
                    Suppression.type == kind, Suppression.value_hash == hash_value(kind, value)
                )
            ).first()
            if row is not None:
                matched.append(f"suppressed:{kind}:{row.reason}")
        return sorted(set(matched))

    suppression.is_suppressed = is_suppressed  # type: ignore[attr-defined]

    queue = types.ModuleType("paralax.orchestrator.queue")

    def enqueue(
        session,
        *,
        kind,
        payload=None,
        idempotency_key,
        run_after=None,
        priority=100,  # type: ignore[no-untyped-def]
        campaign_id=None,
        lead_id=None,
        company_id=None,
        clock=None,
    ):
        rec.enqueued.append({"kind": kind, "idempotency_key": idempotency_key, "campaign_id": campaign_id})
        job = session.scalars(select(Job).where(Job.idempotency_key == idempotency_key)).first()
        if job:
            return job
        job = Job(
            kind=kind,
            payload=payload or {},
            idempotency_key=idempotency_key,
            run_after=run_after or clock.now(),
            priority=priority,
            campaign_id=campaign_id,
            lead_id=lead_id,
            company_id=company_id,
        )
        session.add(job)
        session.flush()
        return job

    queue.enqueue = enqueue  # type: ignore[attr-defined]

    alerts = types.ModuleType("paralax.alerts.service")

    def open_alerts(session, min_severity="warning"):  # type: ignore[no-untyped-def]
        rows = session.scalars(select(Alert).where(Alert.resolved_at.is_(None))).all()
        return [a for a in rows if SEVERITY_RANK.get(a.severity, 0) >= SEVERITY_RANK[min_severity]]

    def acknowledge_alert(session, alert_id, user_id, clock):  # type: ignore[no-untyped-def]
        a = session.get(Alert, alert_id)
        if a is None:
            raise LookupError("alert not found")
        a.acknowledged_by, a.acknowledged_at = user_id, clock.now()
        return a

    def resolve_alert(session, alert_id, clock):  # type: ignore[no-untyped-def]
        a = session.get(Alert, alert_id)
        if a is None:
            raise LookupError("alert not found")
        a.resolved_at = clock.now()
        return a

    def resolve_open(session, dedupe_key, *, clock):  # type: ignore[no-untyped-def]
        rows = session.scalars(
            select(Alert).where(Alert.dedupe_key == dedupe_key, Alert.resolved_at.is_(None))
        ).all()
        for a in rows:
            a.resolved_at = clock.now()
        return len(rows)

    alerts.resolve_open = resolve_open  # type: ignore[attr-defined]
    alerts.open_alerts = open_alerts  # type: ignore[attr-defined]
    alerts.acknowledge_alert = acknowledge_alert  # type: ignore[attr-defined]
    alerts.resolve_alert = resolve_alert  # type: ignore[attr-defined]

    for name, mod in {
        "paralax.domain.evidence": evidence,
        "paralax.domain.suppression": suppression,
        "paralax.orchestrator.queue": queue,
        "paralax.alerts.service": alerts,
    }.items():
        monkeypatch.setitem(sys.modules, name, mod)
    return rec
