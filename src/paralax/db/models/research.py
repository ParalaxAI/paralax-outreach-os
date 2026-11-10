"""Proxy Researcher enquiries sent from the dedicated mystery-shop number (method ``whatsapp_enquiry``).

One row per enquiry to one company (company level: the company's own published WhatsApp number, never a
person). The row holds the frozen story snapshot (PR-010), the chat transcript as it arrives (text only: no
media, no audio, PR-031 / A4), the queued outbound lines with their earliest send time, the stop reason and
the ids of the findings written when the enquiry closed. It is NOT a lead and NOT a thread: replies on the
mystery-shop number never reach the Conversation Manager.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class ResearchEnquiry(IdMixin, TimestampMixin, Base):
    __tablename__ = "research_enquiries"
    method: Mapped[str] = mapped_column(String(32), default="whatsapp_enquiry")
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    campaign_company_id: Mapped[str] = mapped_column(ForeignKey("campaign_companies.id"))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"))
    contact_point_id: Mapped[str | None] = mapped_column(ForeignKey("contact_points.id"), default=None)
    sending_account_id: Mapped[str] = mapped_column(ForeignKey("sending_accounts.id"))
    channel: Mapped[str] = mapped_column(String(16), default="whatsapp")
    target: Mapped[str] = mapped_column(String(64), default="")  # the company's published number, E.164
    target_source_url: Mapped[str] = mapped_column(String(1000), default="")  # where the company publishes it
    provider_chat_id: Mapped[str] = mapped_column(String(200), default="", index=True)
    archetype_id: Mapped[str] = mapped_column(String(64), default="")
    script_id: Mapped[str] = mapped_column(String(64), default="")
    script_version: Mapped[str] = mapped_column(String(16), default="")
    snapshot: Mapped[dict[str, Any]] = mapped_column(default=dict)  # frozen story + script (PR-010)
    # open | handed_over | closed
    status: Mapped[str] = mapped_column(String(16), default="open")
    stop_reason: Mapped[str] = mapped_column(String(48), default="")
    outbound_count: Mapped[int] = mapped_column(Integer, default=0)
    questions_asked: Mapped[int] = mapped_column(Integer, default=0)
    transcript: Mapped[list[Any]] = mapped_column(default=list)  # [{dir, at_utc, text, kind?, id}]
    pending: Mapped[list[Any]] = mapped_column(default=list)  # queued outbound: [{kind, text, due_at}]
    sent_at: Mapped[datetime | None] = mapped_column(default=None)
    last_inbound_at: Mapped[datetime | None] = mapped_column(default=None)
    disclosed_at: Mapped[datetime | None] = mapped_column(default=None)
    window_ends_at: Mapped[datetime | None] = mapped_column(default=None)
    closed_at: Mapped[datetime | None] = mapped_column(default=None)
    finding_ids: Mapped[list[Any]] = mapped_column(default=list)
    extra: Mapped[dict[str, Any]] = mapped_column(default=dict)

    __table_args__ = (
        Index("ix_research_enquiries_account_sent", "sending_account_id", "sent_at"),
        Index("ix_research_enquiries_company", "company_id", "sent_at"),
        Index("ix_research_enquiries_target", "target"),
    )
