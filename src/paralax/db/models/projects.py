"""Internal selling-business profiles, creation drafts and reusable public source snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class ClientProject(IdMixin, TimestampMixin, Base):
    __tablename__ = "client_projects"
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(253), default="", index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="draft")


class ProjectProfileVersion(IdMixin, TimestampMixin, Base):
    __tablename__ = "project_profile_versions"
    project_id: Mapped[str] = mapped_column(ForeignKey("client_projects.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict[str, Any]] = mapped_column(default=dict)
    content_hash: Mapped[str] = mapped_column(String(64))
    approved_at: Mapped[datetime | None] = mapped_column(default=None)
    __table_args__ = (UniqueConstraint("project_id", "version"),)


class CreationSession(IdMixin, TimestampMixin, Base):
    __tablename__ = "creation_sessions"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(80), unique=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("client_projects.id"), index=True)
    profile_id: Mapped[str | None] = mapped_column(ForeignKey("project_profile_versions.id"), default=None)
    status: Mapped[str] = mapped_column(String(24), default="queued")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    inputs: Mapped[dict[str, Any]] = mapped_column(default=dict)
    draft: Mapped[dict[str, Any]] = mapped_column(default=dict)
    progress: Mapped[list[Any]] = mapped_column(default=list)
    campaign_ids: Mapped[list[Any]] = mapped_column(default=list)
    error: Mapped[str] = mapped_column(Text, default="")


class CompanySourceObservation(IdMixin, TimestampMixin, Base):
    __tablename__ = "company_source_observations"
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    source: Mapped[str] = mapped_column(String(48))
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    observed_at: Mapped[datetime]
    attributes: Mapped[dict[str, Any]] = mapped_column(default=dict)


class SiteResource(Base):
    """One lock/refresh identity per canonical URL; snapshots remain immutable."""

    __tablename__ = "site_resources"
    url: Mapped[str] = mapped_column(String(1000), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), default=None, index=True)
    erased_at: Mapped[datetime | None] = mapped_column(default=None)


class SiteSnapshot(IdMixin, Base):
    __tablename__ = "site_snapshots"
    resource_url: Mapped[str] = mapped_column(ForeignKey("site_resources.url"), index=True)
    fetched_url: Mapped[str] = mapped_column(String(1000))
    page_kind: Mapped[str] = mapped_column(String(24), default="home")
    status: Mapped[str] = mapped_column(String(24))
    text: Mapped[str] = mapped_column(Text, default="")
    html: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    fetched_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    policy_version: Mapped[str] = mapped_column(String(32), default="public-v1")


class WorkflowBudget(Base):
    __tablename__ = "workflow_budgets"
    scope: Mapped[str] = mapped_column(String(100), primary_key=True)
    limit_usd: Mapped[Any] = mapped_column(Numeric(16, 6))
    committed_usd: Mapped[Any] = mapped_column(Numeric(16, 6), default=0)


class SnapshotHostPace(Base):
    __tablename__ = "snapshot_host_pacing"
    host: Mapped[str] = mapped_column(String(300), primary_key=True)
    next_request_at: Mapped[datetime]


class CompanyEmbedding(IdMixin, Base):
    __tablename__ = "company_embeddings"
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    model: Mapped[str] = mapped_column(String(100))
    content_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[Any]] = mapped_column(default=list)
    fetched_at: Mapped[datetime]
    __table_args__ = (UniqueConstraint("company_id", "model", "content_hash"),)


class BudgetReservation(IdMixin, TimestampMixin, Base):
    __tablename__ = "budget_reservations"
    request_key: Mapped[str] = mapped_column(String(200), unique=True)
    scopes: Mapped[list[Any]] = mapped_column(default=list)
    reserved_usd: Mapped[Any] = mapped_column(Numeric(16, 6))
    actual_usd: Mapped[Any | None] = mapped_column(Numeric(16, 6), default=None)
    status: Mapped[str] = mapped_column(String(24), default="reserved")
    provider_ref: Mapped[str] = mapped_column(String(200), default="")
    payload_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
