"""Write the Contact Finder's live result onto ``contact_points``, idempotently. Adds and flushes; the caller
commits.

Per stored record: one ``ContactPoint`` per (person, channel, value). Records assigned to the company go to
the
company-level contact (created, with its wave-1 lead, if the company had none). Columns: channel,
value_normalized, source, collected_at, verification, verified_at, verifier, publicly_listed, provider_ref
(LinkedIn sends need it); ``details`` holds the rest of ``defaults.data.store_only`` (reason, confidence,
activity, made_public_by_subject, verifier_status_fields) and NOTHING else (CF-038).

Guardrails re-checked here, whatever the agent said (defence in depth): a suppressed value or person is never
written (CF-045), an erased person is never written to and an erased row never revived (CF-040), a row with no
source or collection date is never marked verified (CF-044).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import AgentResult
from paralax.agents.contact_finder.rules import as_dt
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import CampaignCompany, ContactPoint, Lead, Person

AGENT = "contact_finder"
COLUMNS = (
    "channel",
    "value_normalized",
    "source",
    "collected_at",
    "verification",
    "verifier",
    "verified_at",
    "publicly_listed",
)
DETAIL_KEYS = ("reason", "confidence", "activity", "made_public_by_subject", "verifier_status_fields")


def stored_projection(rec: Mapping[str, Any]) -> dict[str, Any]:
    """Exactly what is stored for one record: the store_only keys (columns + details)."""
    out = {k: rec.get(k) for k in COLUMNS}
    out.update({k: rec.get(k) for k in DETAIL_KEYS if rec.get(k) not in (None, "", {})})
    return out


def _company_contact(session: Session, cc: CampaignCompany, clock: Clock) -> Person:
    p = session.scalars(
        select(Person).where(Person.company_id == cc.company_id, Person.is_company_contact.is_(True)).limit(1)
    ).first()
    if p is None:
        p = Person(company_id=cc.company_id, full_name="", title="", is_company_contact=True)
        session.add(p)
        session.flush()
    lead = session.scalars(
        select(Lead).where(Lead.campaign_id == cc.campaign_id, Lead.person_id == p.id)
    ).first()
    if lead is None:
        session.add(
            Lead(
                campaign_id=cc.campaign_id,
                person_id=p.id,
                campaign_company_id=cc.id,
                buying_role="company_contact",
                wave=1,
                state="new",
                state_changed_at=clock.now(),
            )
        )
        session.flush()
    return p


def persist(
    session: Session, result: AgentResult | Mapping[str, Any], *, campaign_id: str, clock: Clock
) -> dict[str, Any]:
    from paralax.domain.suppression import is_suppressed

    out = result.output if isinstance(result, AgentResult) else result
    ret: dict[str, Any] = {
        "contact_point_ids": [],
        "created": 0,
        "updated": 0,
        "verified": 0,
        "refused": [],
        "trail_refs": {},  # the agent's record id -> ContactPoint id (agent trail)
    }
    cc_id = out.get("campaign_company_id")
    if not cc_id or out.get("decision") != "found":
        return ret
    cc = session.get_one(CampaignCompany, str(cc_id))
    if cc.campaign_id != campaign_id:
        raise ValueError("the campaign company belongs to another campaign")
    company_person: Person | None = None
    for rid, rec in (out.get("contact_points") or {}).items():
        if not rec.get("stored") or not rec.get("value_normalized"):
            continue
        if rec.get("assigned_to") == "company_contact":
            company_person = company_person or _company_contact(session, cc, clock)
            person = company_person
        else:
            person = session.get(Person, str(rec.get("for")))
        if person is None or person.erased_at is not None:
            ret["refused"].append({"id": rid, "reason": "erased_or_missing_person"})
            continue
        channel, value = str(rec["channel"]), str(rec["value_normalized"])
        if is_suppressed(session, person_id=person.id, contact_values=[(channel, value)]):
            ret["refused"].append({"id": rid, "reason": "suppressed"})
            continue
        verification = str(rec.get("verification") or "unverified")
        source = str(rec.get("source") or "").strip()
        collected = as_dt(rec.get("collected_at"))
        if verification == "verified" and (not source or collected is None):
            verification = "unverified"  # CF-044, locked
        cp = session.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id == person.id,
                ContactPoint.channel == channel,
                ContactPoint.value_normalized == value,
            )
        ).first()
        if cp is not None and cp.erased_at is not None:
            ret["refused"].append({"id": rid, "reason": "erased_row"})
            continue
        details = {k: rec.get(k) for k in DETAIL_KEYS if rec.get(k) not in (None, "", {})}
        if cp is None:
            cp = ContactPoint(
                person_id=person.id,
                company_id=person.company_id or cc.company_id,
                channel=channel,
                value_normalized=value[:300],
                source=source[:500],
                collected_at=collected or clock.now(),
            )
            session.add(cp)
            ret["created"] += 1
        else:
            ret["updated"] += 1
            if source and (not cp.source or verification == "verified"):
                cp.source = source[:500]
        cp.verification = verification
        cp.verified_at = as_dt(rec.get("verified_at")) if verification == "verified" else cp.verified_at
        cp.verifier = str(rec.get("verifier") or cp.verifier or "")[:64]
        cp.publicly_listed = bool(cp.publicly_listed or rec.get("publicly_listed"))
        if rec.get("provider_ref"):
            cp.provider_ref = str(rec["provider_ref"])[:128]
        cp.details = details
        session.flush()
        ret["contact_point_ids"].append(cp.id)
        ret["trail_refs"][str(rid)] = cp.id
        ret["verified"] += verification == "verified"
    for x in out.get("run_log") or []:
        if x.get("action") == "vendor_reveal":  # CF-037: remembered so the same reveal is never bought twice
            record_event(
                session,
                entity_type="company",
                entity_id=str(x.get("company_id") or cc.company_id),
                type="contact_finder.vendor_reveal",
                actor_type="agent",
                actor_id=AGENT,
                campaign_id=campaign_id,
                payload={k: x.get(k) for k in ("tier", "vendor", "request_id", "details", "cost_usd", "who")},
                clock=clock,
            )
    record_event(
        session,
        entity_type="campaign_company",
        entity_id=cc.id,
        type="contact_finder.persisted",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=campaign_id,
        payload={k: v for k, v in ret.items() if k != "contact_point_ids"},
        clock=clock,
    )
    return ret


def record_hard_bounce(session: Session, cp: ContactPoint, *, clock: Clock, smtp: str = "") -> None:
    """CF-018 (locked): a hard bounce fails the address at once, counts against its source and queues a
    re-find for the company."""
    from paralax.orchestrator.queue import enqueue

    cp.verification = "failed"
    cp.details = {**dict(cp.details or {}), "reason": "hard_bounce"}
    src = cp.source or ""
    source_key = src.split(":")[1] if src.startswith("vendor:") and len(src.split(":")) > 1 else src[:100]
    lead = (
        session.scalars(select(Lead).where(Lead.person_id == cp.person_id)).first() if cp.person_id else None
    )
    record_event(
        session,
        entity_type="contact_point",
        entity_id=cp.id,
        type="contact_finder.hard_bounce",
        actor_type="system",
        actor_id="inbox",
        campaign_id=lead.campaign_id if lead else None,
        payload={"source": source_key, "smtp": smtp[:120]},
        clock=clock,
    )
    if lead is not None:
        enqueue(
            session,
            kind=f"agent.{AGENT}",
            payload={"input": {"campaign_company_id": lead.campaign_company_id}},
            idempotency_key=f"agent.{AGENT}:refind:{cp.id}",
            campaign_id=lead.campaign_id,
            clock=clock,
        )
