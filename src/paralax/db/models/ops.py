"""Running the system: the durable job queue, heartbeats, kill switches, adapter bindings and metering."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class Job(IdMixin, TimestampMixin, Base):
    __tablename__ = "jobs"
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    # queued | running | succeeded | failed | dead | cancelled | waiting
    status: Mapped[str] = mapped_column(String(16), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=100)  # lower runs first
    run_after: Mapped[datetime]
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    lease_owner: Mapped[str | None] = mapped_column(String(64), default=None)
    lease_expires_at: Mapped[datetime | None] = mapped_column(default=None)
    last_error: Mapped[str] = mapped_column(Text, default="")
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    lead_id: Mapped[str | None] = mapped_column(String(36), default=None)
    company_id: Mapped[str | None] = mapped_column(String(36), default=None)
    parent_job_id: Mapped[str | None] = mapped_column(String(36), default=None)
    waiting_for: Mapped[str | None] = mapped_column(String(64), default=None)  # e.g. "decision:<id>"
    result: Mapped[dict[str, Any]] = mapped_column(default=dict)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (Index("ix_jobs_claim", "status", "run_after", "priority"),)


class Heartbeat(IdMixin, Base):
    __tablename__ = "heartbeats"
    process: Mapped[str] = mapped_column(String(64), unique=True)  # e.g. "worker:hostname:pid"
    role: Mapped[str] = mapped_column(String(16))  # web | worker | scheduler
    host: Mapped[str] = mapped_column(String(120), default="")
    version: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[datetime]
    last_beat_at: Mapped[datetime]


class KillSwitch(IdMixin, TimestampMixin, Base):
    __tablename__ = "kill_switches"
    scope: Mapped[str] = mapped_column(String(16))  # global | channel | account | campaign
    scope_ref: Mapped[str] = mapped_column(String(64), default="")
    engaged: Mapped[bool] = mapped_column(Boolean, default=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    set_by: Mapped[str] = mapped_column(String(64), default="")


class AdapterBinding(IdMixin, TimestampMixin, Base):
    __tablename__ = "adapter_bindings"
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    capability: Mapped[str] = mapped_column(String(48))
    implementation: Mapped[str] = mapped_column(String(48))
    mode: Mapped[str] = mapped_column(String(16), default="primary")  # primary | fallback | booster
    priority: Mapped[int] = mapped_column(Integer, default=100)
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)  # no secrets
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class AdapterCall(IdMixin, Base):
    __tablename__ = "adapter_calls"
    capability: Mapped[str] = mapped_column(String(48))
    implementation: Mapped[str] = mapped_column(String(48))
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    job_id: Mapped[str | None] = mapped_column(String(36), default=None)
    started_at: Mapped[datetime]
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error_class: Mapped[str] = mapped_column(String(64), default="")
    units: Mapped[float] = mapped_column(Float, default=0.0)
    # AI calls: input tokens the provider read from its prompt cache (part of units, billed at a lower rate)
    cached_units: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
