"""Control and audit.

Events, approvals, agent decisions (Gate 4), policies, human tasks, suppression, alerts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from paralax.db.base import Base, IdMixin, TimestampMixin


class Event(IdMixin, Base):
    """Append-only log. Every state change, send, gate block and human decision lands here."""

    __tablename__ = "events"
    occurred_at: Mapped[datetime] = mapped_column(index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    actor_type: Mapped[str] = mapped_column(String(16))  # agent | user | system
    actor_id: Mapped[str] = mapped_column(String(64), default="")
    job_id: Mapped[str | None] = mapped_column(String(36), default=None)


class Approval(IdMixin, TimestampMixin, Base):
    __tablename__ = "approvals"
    kind: Mapped[str] = mapped_column(
        String(24)
    )  # brief | target_list | message_sample | decision | escalation
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    subject_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(36))
    snapshot_hash: Mapped[str] = mapped_column(String(64), default="")
    snapshot: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # pending | approved | rejected | changes_requested | superseded
    status: Mapped[str] = mapped_column(String(24), default="pending")
    requested_by: Mapped[str] = mapped_column(String(64), default="")
    decided_by: Mapped[str | None] = mapped_column(String(36), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
    notes: Mapped[str] = mapped_column(Text, default="")


class DecisionLog(IdMixin, TimestampMixin, Base):
    __tablename__ = "decision_log"
    agent: Mapped[str] = mapped_column(String(48))
    job_id: Mapped[str | None] = mapped_column(String(36), default=None)
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    lead_id: Mapped[str | None] = mapped_column(String(36), default=None)
    company_id: Mapped[str | None] = mapped_column(String(36), default=None)
    inputs_summary: Mapped[str] = mapped_column(Text, default="")
    options_considered: Mapped[list[Any]] = mapped_column(default=list)
    choice: Mapped[str] = mapped_column(Text, default="")
    reasoning: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    kind: Mapped[str] = mapped_column(
        String(24), default="within_defaults"
    )  # within_defaults | proposal | blocked
    playbook_version_id: Mapped[str | None] = mapped_column(String(36), default=None)


class Decision(IdMixin, TimestampMixin, Base):
    """A Gate 4 proposal: a departure from a default. Nothing happens until a human approves."""

    __tablename__ = "decisions"
    decision_log_id: Mapped[str | None] = mapped_column(ForeignKey("decision_log.id"), default=None)
    agent: Mapped[str] = mapped_column(String(48))
    job_id: Mapped[str | None] = mapped_column(String(36), default=None)
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    scope_type: Mapped[str] = mapped_column(String(16))  # lead | company | segment | campaign | global
    scope_ref: Mapped[dict[str, Any]] = mapped_column(default=dict)
    default_key: Mapped[str] = mapped_column(String(120))
    default_value: Mapped[Any] = mapped_column(JSON, default=None)
    proposed_value: Mapped[Any] = mapped_column(JSON, default=None)
    reasoning: Mapped[str] = mapped_column(Text, default="")
    evidence_finding_ids: Mapped[list[Any]] = mapped_column(default=list)
    expected_effect: Mapped[str] = mapped_column(Text, default="")
    cost_estimate: Mapped[str] = mapped_column(String(200), default="")
    risk: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | approved | rejected
    approval_id: Mapped[str | None] = mapped_column(String(36), default=None)


class Policy(IdMixin, TimestampMixin, Base):
    """An approved default: an approved decision widened to a segment, a campaign, or globally."""

    __tablename__ = "policies"
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)  # None = global
    scope_filter: Mapped[dict[str, Any]] = mapped_column(default=dict)
    default_key: Mapped[str] = mapped_column(String(120))
    value: Mapped[Any] = mapped_column(JSON, default=None)
    source_decision_id: Mapped[str | None] = mapped_column(String(36), default=None)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(36), default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(default=None)


class HumanTask(IdMixin, TimestampMixin, Base):
    __tablename__ = "human_tasks"
    kind: Mapped[str] = mapped_column(
        String(32)
    )  # escalation_reply | record_video | make_call | manual_review
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    lead_id: Mapped[str | None] = mapped_column(String(36), default=None)
    reason: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime | None] = mapped_column(default=None)
    assigned_to: Mapped[str | None] = mapped_column(String(36), default=None)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | done | dismissed
    result: Mapped[str] = mapped_column(Text, default="")


class HandoverCheck(IdMixin, TimestampMixin, Base):
    __tablename__ = "handover_checks"
    from_agent: Mapped[str] = mapped_column(String(48))
    to_agent: Mapped[str] = mapped_column(String(48))
    subject_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(36))
    passed: Mapped[bool] = mapped_column(Boolean)
    reasons: Mapped[list[Any]] = mapped_column(default=list)


class Suppression(IdMixin, TimestampMixin, Base):
    """Do-not-contact. Keyed by salted hash so it survives erasure. Never deleted."""

    __tablename__ = "suppressions"
    type: Mapped[str] = mapped_column(String(16))  # email | phone | linkedin | domain | company | person
    value_hash: Mapped[str] = mapped_column(String(64))
    value_display: Mapped[str] = mapped_column(String(300), default="")  # wiped on erasure
    reason: Mapped[str] = mapped_column(String(64))  # opt_out | blocked | reported | manual | erasure | ...
    source: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")

    __table_args__ = (UniqueConstraint("type", "value_hash", name="uq_suppressions_type_hash"),)


class ErasureRequest(IdMixin, TimestampMixin, Base):
    __tablename__ = "erasure_requests"
    subject: Mapped[str] = mapped_column(String(300))
    requested_at: Mapped[datetime]
    completed_at: Mapped[datetime | None] = mapped_column(default=None)
    tables_scrubbed: Mapped[list[Any]] = mapped_column(default=list)


class CompliancePack(IdMixin, TimestampMixin, Base):
    __tablename__ = "compliance_packs"
    country: Mapped[str] = mapped_column(String(2))
    version: Mapped[int] = mapped_column(Integer, default=1)
    rules: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(16), default="active")
    reviewed_by: Mapped[str] = mapped_column(String(120), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (UniqueConstraint("country", "version", name="uq_compliance_packs_country_version"),)


class Alert(IdMixin, TimestampMixin, Base):
    __tablename__ = "alerts"
    severity: Mapped[str] = mapped_column(String(16))  # info | warning | critical
    kind: Mapped[str] = mapped_column(String(48))  # worker_down | account_banned | sending_paused | ...
    dedupe_key: Mapped[str] = mapped_column(String(200), index=True)
    subject: Mapped[str] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text, default="")
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    last_seen_at: Mapped[datetime]
    acknowledged_by: Mapped[str | None] = mapped_column(String(36), default=None)
    acknowledged_at: Mapped[datetime | None] = mapped_column(default=None)
    resolved_at: Mapped[datetime | None] = mapped_column(default=None)
    emailed_at: Mapped[datetime | None] = mapped_column(default=None)
    email_error: Mapped[str] = mapped_column(Text, default="")


class LawfulBasisRecord(IdMixin, TimestampMixin, Base):
    """PDPL accountability record, one per lead (Day 5; ``compliance/lawful_basis.py``).

    Why we may process this person's data: the lawful basis (legitimate interest, B2B), the purpose, the data
    categories, where each contact point came from and when, and until when we keep it. Created with the lead
    (a flush hook) and refreshed when the lead is first contacted. A first message is blocked without one
    (Gate 8, fail closed). It holds no contact values; on erasure the sources are scrubbed too.
    """

    __tablename__ = "lawful_basis_records"
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"), unique=True)
    # relationship only so the unit of work inserts the lead first (the record is added in the same flush)
    lead: Mapped[Any] = relationship("Lead", lazy="raise_on_sql")
    person_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    lawful_basis: Mapped[str] = mapped_column(String(48), default="legitimate_interest_b2b")
    purpose: Mapped[str] = mapped_column(Text, default="")
    data_categories: Mapped[list[Any]] = mapped_column(default=list)
    # [{"contact_point_id", "channel", "source", "collected_at"}] (no contact values)
    contact_sources: Mapped[list[Any]] = mapped_column(default=list)
    last_contact_at: Mapped[datetime | None] = mapped_column(default=None)
    retention_until: Mapped[datetime | None] = mapped_column(default=None)
    erased_at: Mapped[datetime | None] = mapped_column(default=None)
