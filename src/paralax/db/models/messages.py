"""Sequences (plans as data), batches, messages, evidence links, the send outbox, and threads."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class Sequence(IdMixin, TimestampMixin, Base):
    __tablename__ = "sequences"
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"))
    plan: Mapped[dict[str, Any]] = mapped_column(default=dict)  # steps, channels, delays, applied decisions
    current_step: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | paused | done | cancelled


class MessageBatch(IdMixin, TimestampMixin, Base):
    __tablename__ = "message_batches"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    channel: Mapped[str] = mapped_column(String(16))
    planned_for: Mapped[str] = mapped_column(String(10), default="")  # YYYY-MM-DD in campaign tz
    # drafting | sample_pending | released | returned
    status: Mapped[str] = mapped_column(String(24), default="drafting")
    sample_approval_id: Mapped[str | None] = mapped_column(String(36), default=None)


class Message(IdMixin, TimestampMixin, Base):
    __tablename__ = "messages"
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"))
    sequence_step: Mapped[int] = mapped_column(Integer, default=0)
    channel: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(4), default="out")  # out | in
    sending_account_id: Mapped[str | None] = mapped_column(ForeignKey("sending_accounts.id"), default=None)
    contact_point_id: Mapped[str | None] = mapped_column(ForeignKey("contact_points.id"), default=None)
    thread_id: Mapped[str | None] = mapped_column(ForeignKey("threads.id"), default=None)
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(8), default="en")
    variant_id: Mapped[str] = mapped_column(String(64), default="")
    playbook_version_id: Mapped[str | None] = mapped_column(String(36), default=None)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("message_batches.id"), default=None)
    is_first_touch: Mapped[bool] = mapped_column(Boolean, default=False)
    # LinkedIn only: connection_note | message | inmail. Stored so the send gates see the same kind the
    # Copywriter drafted for (empty = not LinkedIn / unknown; the gates then treat it as "message").
    linkedin_kind: Mapped[str] = mapped_column(String(24), default="")
    # Personalised video (owner, 16 Nov 2026), WhatsApp only: an MP4 sent as a video, never a link.
    # ``video_template`` is the kind the system chose for the company's category (car, re, or a 3D world key);
    # ``video_enabled`` is the owner's tick in the approval; ``video_file`` is the blob key of the MP4.
    video_template: Mapped[str] = mapped_column(String(32), default="")
    video_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    video_file: Mapped[str] = mapped_column(String(160), default="")
    video_sha256: Mapped[str] = mapped_column(String(64), default="")
    # draft | checked | in_sample | approved | scheduled | sending | sent | delivered
    # | failed | bounced | blocked
    status: Mapped[str] = mapped_column(String(16), default="draft")
    gate_results: Mapped[dict[str, Any]] = mapped_column(default=dict)
    applied_decision_ids: Mapped[list[Any]] = mapped_column(default=list)
    provider_message_id: Mapped[str] = mapped_column(String(200), default="")
    sent_at: Mapped[datetime | None] = mapped_column(default=None)
    received_at: Mapped[datetime | None] = mapped_column(default=None)


class MessageClaim(IdMixin, TimestampMixin, Base):
    """Links a claim in a message to its evidence: a finding, or our own offer (allow-list)."""

    __tablename__ = "message_claims"
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id"))
    claim_text: Mapped[str] = mapped_column(Text)
    about: Mapped[str] = mapped_column(String(16), default="prospect")  # prospect | offer
    finding_id: Mapped[str | None] = mapped_column(ForeignKey("findings.id"), default=None)
    allowlist_id: Mapped[str | None] = mapped_column(ForeignKey("number_allowlist.id"), default=None)


class SendAttempt(IdMixin, TimestampMixin, Base):
    """Outbox: intent is written before the provider call. Unknown outcomes are reconciled, never resent."""

    __tablename__ = "send_attempts"
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id"))
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="intent")  # intent | sent | failed | unknown
    provider_response: Mapped[dict[str, Any]] = mapped_column(default=dict)
    attempted_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None] = mapped_column(default=None)


class Thread(IdMixin, TimestampMixin, Base):
    __tablename__ = "threads"
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"))
    channel: Mapped[str] = mapped_column(String(16))
    sending_account_id: Mapped[str | None] = mapped_column(ForeignKey("sending_accounts.id"), default=None)
    provider_thread_id: Mapped[str] = mapped_column(String(300), default="")
    last_inbound_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (
        UniqueConstraint("channel", "provider_thread_id", name="uq_threads_channel_provider_thread"),
    )


class ForeignThread(IdMixin, TimestampMixin, Base):
    """Chats that existed on a shared provider account before we connected (e.g. DubiCars). Never adopted."""

    __tablename__ = "foreign_threads"
    channel: Mapped[str] = mapped_column(String(16))
    provider_account_ref: Mapped[str] = mapped_column(String(128), default="")
    provider_thread_id: Mapped[str] = mapped_column(String(300))
    note: Mapped[str] = mapped_column(Text, default="")
    # who the chat is with (normalised phone, LinkedIn handle or provider id): a first message to that person
    # from this account would land inside the existing chat, so the target gate refuses it
    attendee_value: Mapped[str] = mapped_column(String(300), default="", index=True)

    __table_args__ = (UniqueConstraint("channel", "provider_thread_id", name="uq_foreign_threads_pair"),)
