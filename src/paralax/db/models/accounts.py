"""Users and sending capacity.

Pools of accounts per channel, adaptive volumes, platform limits (decisions #13/#14).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="member")  # admin | member
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(default=None)


class AccountPool(IdMixin, TimestampMixin, Base):
    __tablename__ = "account_pools"
    channel: Mapped[str] = mapped_column(String(16))  # email | whatsapp | linkedin
    name: Mapped[str] = mapped_column(String(120))
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id"), default=None)
    rotation_strategy: Mapped[str] = mapped_column(String(32), default="healthiest_with_capacity")
    status: Mapped[str] = mapped_column(String(24), default="active")  # active | paused_for_review
    complaint_threshold: Mapped[float] = mapped_column(Float, default=0.001)


class SendingDomain(IdMixin, TimestampMixin, Base):
    __tablename__ = "sending_domains"
    domain: Mapped[str] = mapped_column(String(253), unique=True)
    pool_id: Mapped[str] = mapped_column(ForeignKey("account_pools.id"))
    provider: Mapped[str] = mapped_column(String(64), default="")
    spf_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    dkim_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    dmarc_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    # The DKIM selector the mail provider signs with (e.g. "google"); empty = try the common ones.
    dkim_selector: Mapped[str] = mapped_column(String(63), default="", server_default="")
    default_daily_volume: Mapped[int] = mapped_column(Integer, default=25)
    current_daily_volume: Mapped[int] = mapped_column(Integer, default=25)
    approved_raise_decision_id: Mapped[str | None] = mapped_column(String(36), default=None)
    reputation: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(24), default="active")


class SendingAccount(IdMixin, TimestampMixin, Base):
    __tablename__ = "sending_accounts"
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), default=None)
    pool_id: Mapped[str] = mapped_column(ForeignKey("account_pools.id"))
    domain_id: Mapped[str | None] = mapped_column(ForeignKey("sending_domains.id"), default=None)
    channel: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(32))  # own_smtp | mailforge | zapmail | unipile | fake ...
    address: Mapped[str] = mapped_column(String(254))  # email address, E.164 number, or LinkedIn handle
    display_name: Mapped[str] = mapped_column(String(120), default="")
    provider_account_ref: Mapped[str] = mapped_column(String(128), default="")
    secret_ref: Mapped[str] = mapped_column(String(64), default="")  # NAME of the env var, never the value
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)  # smtp host/port etc. (no secrets)
    prewarmed: Mapped[bool] = mapped_column(Boolean, default=False)
    # warming | active | resting | paused | suspended | banned | retired
    status: Mapped[str] = mapped_column(String(16), default="active")
    warmup_state: Mapped[dict[str, Any]] = mapped_column(default=dict)
    default_daily_volume: Mapped[int] = mapped_column(Integer, default=25)
    current_daily_volume: Mapped[int] = mapped_column(Integer, default=25)
    approved_raise_decision_id: Mapped[str | None] = mapped_column(String(36), default=None)
    platform_limit: Mapped[dict[str, Any]] = mapped_column(
        default=dict
    )  # e.g. {"daily": 500, "weekly_invites": 100}
    health: Mapped[dict[str, Any]] = mapped_column(default=dict)
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    rested_until: Mapped[datetime | None] = mapped_column(default=None)
    subscription_status: Mapped[str] = mapped_column(String(24), default="active")
    renews_at: Mapped[datetime | None] = mapped_column(default=None)
    monthly_cost: Mapped[float] = mapped_column(Float, default=0.0)
    timezone: Mapped[str] = mapped_column(String(48), default="Asia/Dubai")
    last_health_check_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (UniqueConstraint("channel", "address", name="uq_sending_accounts_channel_address"),)


class CapacityPlan(IdMixin, TimestampMixin, Base):
    __tablename__ = "capacity_plans"
    channel: Mapped[str] = mapped_column(String(16))
    needed_daily_volume: Mapped[int] = mapped_column(Integer, default=0)
    current_capacity: Mapped[int] = mapped_column(Integer, default=0)
    options: Mapped[list[Any]] = mapped_column(default=list)
    recommendation: Mapped[str] = mapped_column(Text, default="")
    decision_id: Mapped[str | None] = mapped_column(String(36), default=None)


class AccountAction(IdMixin, Base):
    """One non-send action on a sending account: a LinkedIn profile read or a Sales Navigator search.

    Sends are counted from ``messages``; sends plus these actions make the account's ONE daily activity
    budget (``current_daily_volume``). ``status`` is ``done``, or ``deferred`` when a read was refused
    because every reading account was at its cap (``sending_account_id`` is then empty). Owner decision
    2026-11-09 (CO-057 replaced): one Sales Navigator account sends and reads.
    """

    __tablename__ = "account_actions"
    sending_account_id: Mapped[str | None] = mapped_column(ForeignKey("sending_accounts.id"), default=None)
    kind: Mapped[str] = mapped_column(String(24))  # profile_read | sn_search
    status: Mapped[str] = mapped_column(String(12), default="done")  # done | deferred
    agent: Mapped[str] = mapped_column(String(48), default="")
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    lead_id: Mapped[str | None] = mapped_column(String(36), default=None)
    reason: Mapped[str] = mapped_column(Text, default="")  # why Sales Navigator data was not enough
    occurred_at: Mapped[datetime]

    __table_args__ = (
        Index("ix_account_actions_account_time", "sending_account_id", "occurred_at"),
        Index("ix_account_actions_campaign_time", "campaign_id", "occurred_at"),
    )


class WhatsAppNumberCheck(IdMixin, Base):
    """One "is this number on WhatsApp?" lookup (Contact Finder CF-022; owner decision 10 Nov 2026).

    Doubles as the result cache (keyed by the salted phone hash, never the number: a cached live or
    not-live answer is reused until it expires) and as the checker account's pacing ledger (its own daily
    cap and random gaps, separate from sending). ``status``: live | not_live | error. The profile name is
    kept only as verification evidence and is wiped on erasure.
    """

    __tablename__ = "whatsapp_number_checks"
    number_hash: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(12))
    profile_name: Mapped[str] = mapped_column(String(200), default="")
    is_business: Mapped[bool] = mapped_column(Boolean, default=False)
    sending_account_id: Mapped[str | None] = mapped_column(ForeignKey("sending_accounts.id"), default=None)
    provider: Mapped[str] = mapped_column(String(32), default="")
    error: Mapped[str] = mapped_column(String(64), default="")
    agent: Mapped[str] = mapped_column(String(48), default="")
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    checked_at: Mapped[datetime]
    next_allowed_at: Mapped[datetime]  # this account's next lookup may not start before (random gap)

    __table_args__ = (Index("ix_whatsapp_number_checks_account_time", "sending_account_id", "checked_at"),)
