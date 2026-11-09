"""Market: industries, companies (global, deduped), the campaign account, people, leads and contact points."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


def _utcnow() -> datetime:
    from datetime import UTC

    return datetime.now(UTC)


class Industry(IdMixin, TimestampMixin, Base):
    __tablename__ = "industries"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    name: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(Text, default="")


class Company(IdMixin, TimestampMixin, Base):
    __tablename__ = "companies"
    name: Mapped[str] = mapped_column(String(300))
    normalized_domain: Mapped[str | None] = mapped_column(String(253), default=None, index=True)
    website: Mapped[str] = mapped_column(String(500), default="")
    phones: Mapped[list[Any]] = mapped_column(default=list)
    address: Mapped[str] = mapped_column(Text, default="")
    city: Mapped[str] = mapped_column(String(120), default="")
    country: Mapped[str] = mapped_column(String(2), default="")  # ISO-3166 alpha-2; drives compliance pack
    external_ids: Mapped[dict[str, Any]] = mapped_column(default=dict)  # e.g. {"google_place_id": ...}
    size_signals: Mapped[dict[str, Any]] = mapped_column(default=dict)
    sources: Mapped[list[Any]] = mapped_column(default=list)


class CampaignCompany(IdMixin, TimestampMixin, Base):
    """A company inside one campaign (the 'account')."""

    __tablename__ = "campaign_companies"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"))
    industry_id: Mapped[str | None] = mapped_column(ForeignKey("industries.id"), default=None)
    priority: Mapped[int | None] = mapped_column(Integer, default=None)  # 1..3
    scores: Mapped[dict[str, Any]] = mapped_column(
        default=dict
    )  # {"size": {"value":..,"finding_id":..}, ...}
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), default=None)
    company_lock_at: Mapped[datetime | None] = mapped_column(default=None)  # any reply pauses everyone here
    status: Mapped[str] = mapped_column(String(24), default="mapped")
    in_approved_target_list: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (UniqueConstraint("campaign_id", "company_id", name="uq_campaign_companies_pair"),)


class Person(IdMixin, TimestampMixin, Base):
    __tablename__ = "people"
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), default=None)
    full_name: Mapped[str] = mapped_column(String(200), default="")  # empty for company-level contacts
    title: Mapped[str] = mapped_column(String(200), default="")
    profile_url: Mapped[str] = mapped_column(String(500), default="")
    language_pref: Mapped[str] = mapped_column(String(8), default="en")
    is_company_contact: Mapped[bool] = mapped_column(Boolean, default=False)  # e.g. info@ mailbox
    card: Mapped[dict[str, Any]] = mapped_column(default=dict)  # person card (hooks with sources)
    erased_at: Mapped[datetime | None] = mapped_column(default=None)


class Lead(IdMixin, TimestampMixin, Base):
    """One person in one campaign. Its state follows domain.lead_states."""

    __tablename__ = "leads"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    person_id: Mapped[str] = mapped_column(ForeignKey("people.id"))
    campaign_company_id: Mapped[str] = mapped_column(ForeignKey("campaign_companies.id"))
    buying_role: Mapped[str] = mapped_column(String(32), default="")
    wave: Mapped[int] = mapped_column(Integer, default=1)
    relevance: Mapped[float] = mapped_column(Float, default=1.0)
    state: Mapped[str] = mapped_column(String(24), default="new")
    state_changed_at: Mapped[datetime | None] = mapped_column(default=None)
    recycle_count: Mapped[int] = mapped_column(Integer, default=0)
    next_action_at: Mapped[datetime | None] = mapped_column(default=None)
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), default=None)
    referred_by_lead_id: Mapped[str | None] = mapped_column(String(36), default=None)

    __table_args__ = (UniqueConstraint("campaign_id", "person_id", name="uq_leads_campaign_person"),)


class ContactPoint(IdMixin, TimestampMixin, Base):
    __tablename__ = "contact_points"
    person_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"), default=None)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), default=None)
    channel: Mapped[str] = mapped_column(String(16))  # email | whatsapp | phone | linkedin
    value_normalized: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(500), default="")  # required (decision D3): where it came from
    collected_at: Mapped[datetime] = mapped_column(default=_utcnow)  # when we got it (decision D3)
    # unverified | verified | failed | risky
    verification: Mapped[str] = mapped_column(String(16), default="unverified")
    verified_at: Mapped[datetime | None] = mapped_column(default=None)
    verifier: Mapped[str] = mapped_column(String(64), default="")
    publicly_listed: Mapped[bool] = mapped_column(Boolean, default=False)  # WhatsApp first-touch rule
    erased_at: Mapped[datetime | None] = mapped_column(default=None)
    # The platform's own id for this contact (Unipile LinkedIn ``provider_id``, e.g. "ACoAA..."): invitations,
    # chats and InMails are addressed to it, not to the profile URL in ``value_normalized``.
    provider_ref: Mapped[str] = mapped_column(String(128), default="")
    # LinkedIn: set when this person ACCEPTED our connection request (orchestrator.chat_sends.
    # mark_linkedin_connected), with the sending account they are connected to. Gates read it as
    # ``linkedin_connected``; a plain LinkedIn message is blocked until it is set.
    linkedin_connected_at: Mapped[datetime | None] = mapped_column(default=None)
    linkedin_connected_account_id: Mapped[str | None] = mapped_column(String(36), default=None)
    # The Contact Finder's verification detail, limited to its defaults' data.store_only keys (CF-038):
    # reason, confidence, activity, made_public_by_subject, verifier_status_fields.
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)
