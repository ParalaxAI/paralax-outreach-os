"""Owned reviewable operations and privacy-minimized prospect lookup exclusions."""

from typing import Any

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class WorkflowOperation(IdMixin, TimestampMixin, Base):
    __tablename__ = "workflow_operations"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("client_projects.id"), index=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id"), default=None, index=True)
    kind: Mapped[str] = mapped_column(String(24))
    request_key: Mapped[str] = mapped_column(String(180), unique=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(24), default="queued")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    error: Mapped[str] = mapped_column(String(300), default="")


class ProspectExclusion(IdMixin, TimestampMixin, Base):
    __tablename__ = "prospect_exclusions"
    project_id: Mapped[str] = mapped_column(ForeignKey("client_projects.id"), index=True)
    label: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(24))
    value_hash: Mapped[str] = mapped_column(String(64), index=True)
    active: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint("project_id", "kind", "value_hash"),)


class ImportRowAudit(IdMixin, TimestampMixin, Base):
    __tablename__ = "import_row_audits"
    operation_id: Mapped[str] = mapped_column(ForeignKey("workflow_operations.id"), index=True)
    row_index: Mapped[int] = mapped_column(Integer)
    client_ref: Mapped[str] = mapped_column(String(120), default="")
    outcome: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(48), default="")
    person_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"), default=None)
    company_domain: Mapped[str] = mapped_column(String(253), default="")
    email_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    __table_args__ = (UniqueConstraint("operation_id", "row_index"),)
