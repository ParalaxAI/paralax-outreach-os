"""Findings (each with source + timestamp), evidence blobs, and per-company reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class Finding(IdMixin, TimestampMixin, Base):
    __tablename__ = "findings"
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id"), default=None)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"))
    person_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"), default=None)
    kind: Mapped[str] = mapped_column(String(16))  # measured | public_fact | estimate | hook
    # mystery_shop | google_reviews | website_check | booking_flow_test | social_comments | job_posts | ...
    method: Mapped[str] = mapped_column(String(48))
    metric_key: Mapped[str] = mapped_column(String(80), default="")
    value_num: Mapped[float | None] = mapped_column(Float, default=None)
    unit: Mapped[str] = mapped_column(String(32), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    observed_at: Mapped[datetime]
    archetype: Mapped[str] = mapped_column(String(64), default="")
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    captured_by: Mapped[str] = mapped_column(String(64), default="")  # agent name / job id
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    stale_after: Mapped[datetime | None] = mapped_column(default=None)
    extra: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Evidence(IdMixin, TimestampMixin, Base):
    __tablename__ = "evidence"
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id"))
    type: Mapped[str] = mapped_column(
        String(24)
    )  # screenshot | transcript | url_snapshot | review | post | log
    blob_key: Mapped[str] = mapped_column(String(500), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    captured_at: Mapped[datetime]


class Report(IdMixin, TimestampMixin, Base):
    __tablename__ = "reports"
    campaign_company_id: Mapped[str] = mapped_column(ForeignKey("campaign_companies.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    data_as_of: Mapped[datetime]
    rank: Mapped[int | None] = mapped_column(Integer, default=None)
    peers: Mapped[int | None] = mapped_column(Integer, default=None)
    headline_finding_id: Mapped[str | None] = mapped_column(String(36), default=None)
    headline: Mapped[str] = mapped_column(Text, default="")
    body_html: Mapped[str] = mapped_column(Text, default="")
    blob_key: Mapped[str] = mapped_column(String(500), default="")
