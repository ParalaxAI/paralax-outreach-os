"""Store what the Analyst measures: the KPI catalogue in ``kpi_definitions`` (AN-002), one ``kpi_snapshots``
row per KPI and campaign whenever its numbers change (numerator, denominator, event ids: AN-001), an
``analyst.kpi_status_changed`` event when a status moves (the ``kpi_fail`` trigger reads it), and the review
itself as an ``analyst.review_completed`` event plus a ``decision_log`` row. Adds and flushes; the caller
commits. Never deletes or rewrites anything (AN-058).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.analyst import engine as en
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import DecisionLog, Event, KpiDefinition, KpiSnapshot

AGENT = "analyst"
# KPIs outside the catalogue that the dashboard shows and snapshots (funnel and health).
EXTRA_DEFINITIONS: dict[str, dict[str, Any]] = {
    "funnel__reply_rate": {
        "agent": "analyst",
        "unit": "person",
        "direction": "up",
        "description": "people who replied / people contacted (matured cohort)",
    },
    "funnel__positive_reply_rate": {
        "agent": "analyst",
        "unit": "person",
        "direction": "up",
        "description": "people with a positive reply / people contacted (matured)",
    },
    "funnel__meeting_rate": {
        "agent": "analyst",
        "unit": "person",
        "direction": "up",
        "description": "people with meeting.booked / people contacted (35-day maturity)",
    },
    "conversation_manager__median_response_working_minutes": {
        "agent": "conversation_manager",
        "unit": "reply",
        "direction": "down",
        "target": 15.0,
        "description": "median working minutes to respond",
    },
}


def _unit(v: Any) -> str:
    return str(v or "ratio")[:16]


def seed_kpi_definitions(session: Session, d: Any) -> int:
    """Upsert the catalogue (``defaults.yaml`` ``kpis:``). Returns rows created or changed."""
    changed = 0
    rows = {r.key: r for r in session.scalars(select(KpiDefinition))}
    items = {**{k: {**v, "agent": en.agent_of(k)} for k, v in en.catalogue(d).items()}, **EXTRA_DEFINITIONS}
    for key, spec in items.items():
        target = spec.get("target", spec.get("target_band"))
        direction = "down" if str(spec.get("direction")) == "down" else "up"
        desc = spec.get("description") or " / ".join(
            str(x) for x in (spec.get("numerator"), spec.get("denominator")) if x
        )
        desc = f"{desc} [{spec.get('rule', '')} {spec.get('method', '')}]".strip()
        row = rows.get(key)
        values = {
            "agent": str(spec.get("agent")),
            "description": desc,
            "target": float(target) if target is not None else None,
            "direction": direction,
            "unit": _unit(spec.get("unit")),
        }
        if row is None:
            session.add(KpiDefinition(key=key, **values))
            changed += 1
        elif any(getattr(row, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(row, k, v)
            changed += 1
    session.flush()
    return changed


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, str) and "/" in v:  # a Katz arm "k/n": store the rate
        k, _, n = v.partition("/")
        try:
            return float(k) / float(n) if float(n) else 0.0
        except ValueError:
            return None
    return None


def snapshot_rows(
    cards: Iterable[Mapping[str, Any]], funnel: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    rows = [dict(c) for c in cards]
    overall = (funnel or {}).get("overall") or {}
    for name, key in (
        ("reply", "funnel__reply_rate"),
        ("positive", "funnel__positive_reply_rate"),
        ("meeting", "funnel__meeting_rate"),
    ):
        r = overall.get(name)
        if r:
            rows.append({"key": key, **r})
    return rows


def write_snapshots(
    session: Session,
    campaign_id: str,
    cards: Iterable[Mapping[str, Any]],
    *,
    clock: Clock,
    funnel: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """One snapshot per measurable KPI whose numbers changed since its last snapshot. Returns key -> the
    latest snapshot id (new or unchanged) for evidence links. Not-measurable KPIs get no snapshot."""
    out: dict[str, str] = {}
    for c in snapshot_rows(cards, funnel):
        if c.get("status") == "not_measurable":
            continue
        num, den = _num(c.get("numerator")), _num(c.get("denominator"))
        if num is None or den is None:
            continue
        value = c.get("value")
        value = float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None
        last = session.scalars(
            select(KpiSnapshot)
            .where(KpiSnapshot.kpi_key == c["key"], KpiSnapshot.campaign_id == campaign_id)
            .order_by(KpiSnapshot.computed_at.desc(), KpiSnapshot.id.desc())
            .limit(1)
        ).first()
        if last is not None and (last.numerator, last.denominator, last.value) == (num, den, value):
            out[c["key"]] = last.id
            continue
        snap = KpiSnapshot(
            kpi_key=str(c["key"]),
            campaign_id=campaign_id,
            computed_at=clock.now(),
            value=value,
            numerator=num,
            denominator=den,
            event_ids_sample=list(c.get("event_ids_sample") or [])[:20],
        )
        session.add(snap)
        session.flush()
        out[c["key"]] = snap.id
    return out


def previous_statuses(session: Session, campaign_id: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for ev in session.scalars(
        select(Event)
        .where(Event.type == "analyst.kpi_status_changed", Event.campaign_id == campaign_id)
        .order_by(Event.occurred_at, Event.id)
    ):
        p = ev.payload or {}
        out[str(p.get("key"))] = str(p.get("to"))
    return out


def record_status_changes(
    session: Session, campaign_id: str, cards: Iterable[Mapping[str, Any]], *, clock: Clock
) -> list[dict[str, str]]:
    prev = previous_statuses(session, campaign_id)
    changes = []
    for c in cards:
        key, status = str(c.get("key")), str(c.get("status"))
        if prev.get(key) == status:
            continue
        change = {"key": key, "from": prev.get(key), "to": status}
        record_event(
            session,
            entity_type="campaign",
            entity_id=campaign_id,
            type="analyst.kpi_status_changed",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={
                **change,
                "numerator": str(c.get("numerator")),
                "denominator": str(c.get("denominator")),
                "interval": c.get("interval"),
            },
            clock=clock,
        )
        changes.append(change)
    session.flush()
    return changes


def last_review(session: Session, campaign_id: str) -> Event | None:
    return session.scalars(
        select(Event)
        .where(Event.type == "analyst.review_completed", Event.campaign_id == campaign_id)
        .order_by(Event.occurred_at.desc(), Event.id.desc())
        .limit(1)
    ).first()


def record_review(
    session: Session,
    campaign_id: str,
    review: Mapping[str, Any],
    *,
    clock: Clock,
    playbook_version_id: str | None = None,
    job_id: str | None = None,
) -> Event:
    proposal = review.get("proposal") or {}
    trig = review.get("trigger") or {}
    session.add(
        DecisionLog(
            agent=AGENT,
            job_id=job_id,
            campaign_id=campaign_id,
            inputs_summary=json.dumps({"trigger": trig, "counters": review.get("counters")}, default=str)[
                :2000
            ],
            options_considered=[p for p in [proposal.get("default_key")] if p],
            choice=(
                f"review on {trig.get('kind')}:{trig.get('ref')}; weakest link "
                f"{(review.get('weakest_link') or {}).get('agent') or 'none established'}; proposal "
                f"{proposal.get('default_key') or 'none'}"
            )[:2000],
            reasoning=str(review.get("text") or "")[:4000],
            confidence=1.0,
            kind="proposal" if proposal else "within_defaults",
            playbook_version_id=playbook_version_id,
        )
    )
    ev = record_event(
        session,
        entity_type="campaign",
        entity_id=campaign_id,
        type="analyst.review_completed",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=campaign_id,
        payload=json.loads(json.dumps(dict(review), default=str)),
        job_id=job_id,
        clock=clock,
    )
    session.flush()
    return ev
