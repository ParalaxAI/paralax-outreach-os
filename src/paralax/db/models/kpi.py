"""KPI definitions/snapshots, playbook versions and eval runs (training harness)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class KpiDefinition(IdMixin, TimestampMixin, Base):
    __tablename__ = "kpi_definitions"
    agent: Mapped[str] = mapped_column(String(48))
    key: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    target: Mapped[float | None] = mapped_column(Float, default=None)
    direction: Mapped[str] = mapped_column(String(8), default="up")  # up | down
    unit: Mapped[str] = mapped_column(String(16), default="ratio")


class KpiSnapshot(IdMixin, Base):
    __tablename__ = "kpi_snapshots"
    kpi_key: Mapped[str] = mapped_column(String(80))
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    computed_at: Mapped[datetime]
    value: Mapped[float | None] = mapped_column(Float, default=None)
    numerator: Mapped[float] = mapped_column(Float, default=0.0)
    denominator: Mapped[float] = mapped_column(Float, default=0.0)
    event_ids_sample: Mapped[list[Any]] = mapped_column(default=list)


class PlaybookVersion(IdMixin, TimestampMixin, Base):
    __tablename__ = "playbook_versions"
    agent: Mapped[str] = mapped_column(String(48))
    version: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(64))
    git_sha: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(16), default="active")  # draft | candidate | active | retired
    approved_by: Mapped[str | None] = mapped_column(String(36), default=None)


class EvalRun(IdMixin, Base):
    __tablename__ = "eval_runs"
    agent: Mapped[str] = mapped_column(String(48))
    playbook_version_id: Mapped[str | None] = mapped_column(String(36), default=None)
    model_config_hash: Mapped[str] = mapped_column(String(64), default="")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    results: Mapped[dict[str, Any]] = mapped_column(default=dict)
    run_at: Mapped[datetime]
