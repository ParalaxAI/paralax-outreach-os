"""Campaigns, versioned Direction Briefs, and the offer-number allow-list (guardrail 4)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Date, Float, ForeignKey, Integer, Select, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class Campaign(IdMixin, TimestampMixin, Base):
    __tablename__ = "campaigns"
    name: Mapped[str] = mapped_column(String(200))
    # draft | brief_pending | brief_returned | active | paused | done
    status: Mapped[str] = mapped_column(String(24), default="draft")
    timezone: Mapped[str] = mapped_column(String(48), default="Asia/Dubai")
    target_countries: Mapped[list[Any]] = mapped_column(default=lambda: ["AE"])
    send_windows: Mapped[dict[str, Any]] = mapped_column(default=dict)
    lawful_basis: Mapped[str] = mapped_column(Text, default="")  # PDPL record
    # Owner switches for accepted risks (services.campaign_options); {} = owner defaults.
    options: Mapped[dict[str, Any]] = mapped_column(default=dict)
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), default=None)
    approved_brief_id: Mapped[str | None] = mapped_column(String(36), default=None)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("client_projects.id"), default=None, index=True)
    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("project_profile_versions.id"), default=None
    )
    segment: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")


ARCHIVED = "archived"


def listed_campaigns() -> Select[tuple[Campaign]]:
    """Campaigns shown in lists and filters: every one except archived ones."""
    return select(Campaign).where(Campaign.status != ARCHIVED)


class Brief(IdMixin, TimestampMixin, Base):
    __tablename__ = "briefs"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    direction: Mapped[str] = mapped_column(Text, default="")
    offer: Mapped[str] = mapped_column(Text, default="")
    offer_price_hint: Mapped[str] = mapped_column(String(200), default="")
    geography: Mapped[str] = mapped_column(String(200), default="")
    goal_number: Mapped[float | None] = mapped_column(Float, default=None)
    goal_metric: Mapped[str] = mapped_column(String(120), default="")
    goal_date: Mapped[date | None] = mapped_column(Date, default=None)
    limits: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Who the messages come from (owner note 2026-11-09): the Copywriter signs with these, no placeholder.
    sender_name: Mapped[str] = mapped_column(String(120), default="")
    sender_company: Mapped[str] = mapped_column(String(120), default="Paralax AI")
    sender_signature: Mapped[str] = mapped_column(Text, default="")  # plain text, no links (message 1 rule)
    # "How should we research?" (owner decision M1): optional owner instructions for the Research Planner.
    research_guidance: Mapped[str] = mapped_column(Text, default="")
    validation: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"ok": bool, "reasons": [...]}
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    created_by: Mapped[str | None] = mapped_column(String(36), default=None)
    approved_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (UniqueConstraint("campaign_id", "version", name="uq_briefs_campaign_version"),)


class CampaignAttachment(IdMixin, TimestampMixin, Base):
    """A file the owner uploaded with a send-only campaign's list (owner, 10 Dec 2026): notes, briefs, PDFs or
    images that came in the same .zip. The bytes live in the blob store (``var/blobs``, a volume the Docker
    deploy keeps and backs up); this row says which campaign, which upload and the original name. Admins only
    may download them."""

    __tablename__ = "campaign_attachments"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100), default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    blob_key: Mapped[str] = mapped_column(String(160))
    sha256: Mapped[str] = mapped_column(String(64))
    source_upload: Mapped[str] = mapped_column(String(255), default="")  # the .zip it came in
    uploaded_by: Mapped[str | None] = mapped_column(String(36), default=None)


class NumberAllowlist(IdMixin, TimestampMixin, Base):
    """Numbers we may state because they come from OUR approved brief/offer, e.g. 'under 2 minutes'."""

    __tablename__ = "number_allowlist"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    brief_id: Mapped[str] = mapped_column(ForeignKey("briefs.id"))
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(32), default="")
    source_field: Mapped[str] = mapped_column(String(32))  # offer | direction | goal | price
    text: Mapped[str] = mapped_column(String(200), default="")
