"""Shared types for the send gates. Every gate is `check(ctx: SendContext) -> list[GateBlock]`.

Gates FAIL CLOSED: a missing reference, an unknown value or an exception is a block, never a pass.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from paralax.services.campaign_limits import AccountLimits, CampaignLimits


@dataclass(frozen=True)
class GateBlock:
    gate: str
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {"gate": self.gate, "reason": self.reason}


@dataclass
class GateReport:
    allowed: bool
    blocks: list[GateBlock]
    checked: list[str]

    def reasons(self, gate: str | None = None) -> list[str]:
        return [b.reason for b in self.blocks if gate is None or b.gate == gate]

    @property
    def blocked_gates(self) -> set[str]:
        return {b.gate for b in self.blocks}


@dataclass
class SendContext:
    """Everything a gate needs, loaded by `runner.build_context`. Missing objects are None."""

    message: Any
    now: datetime
    session: Session | None = None
    lead: Any = None
    person: Any = None
    company: Any = None
    campaign_company: Any = None
    campaign: Any = None
    brief: Any = None  # the APPROVED brief only (None if the campaign has none)
    batch: Any = None
    contact_point: Any = None
    sending_account: Any = None
    pool: Any = None
    thread: Any = None
    claims: Sequence[Any] = ()
    findings_by_id: Mapping[str, Any] = field(default_factory=dict)
    allowlist: Sequence[Any] = ()
    prior_messages_same_company: Sequence[Any] = ()  # other outbound messages to anyone at this company
    prior_outbound_to_lead: Sequence[Any] = ()  # this lead's already-sent outbound messages, oldest first
    last_inbound_at: datetime | None = None  # latest inbound from this lead on this channel
    lead_has_inbound: bool = False  # this lead has ever replied (any channel)
    other_company_names: Sequence[str] = ()  # other companies in the same campaign
    policies: Mapping[str, Any] = field(default_factory=dict)  # approved defaults: default_key -> value
    kill_switches: Sequence[Any] = ()  # engaged kill switches
    is_first_touch: bool = True
    is_reply: bool = False
    # channel extras
    linkedin_connected: bool = False
    linkedin_kind: str = "message"  # connection_note | message | inmail
    linkedin_invites_today: int | None = None
    linkedin_invites_week: int | None = None
    linkedin_pending_invites: int | None = None  # notes sent in the last 21 days and not accepted
    attachments: Sequence[Any] = ()
    recipients: Sequence[str] = ()
    is_group: bool = False
    provider_thread_id: str | None = None  # the platform chat id the adapter would send into, if any
    extras: Mapping[str, Any] = field(default_factory=dict)
    # owner-set limits (services/campaign_limits.py, 12 Dec 2026): the sending account's and the campaign's.
    # None (a context built outside the runner) = today's defaults.
    account_limits: AccountLimits | None = None
    campaign_limits: CampaignLimits | None = None


def blocks(gate: str, reasons: Sequence[str]) -> list[GateBlock]:
    seen: list[str] = []
    for r in reasons:
        if r not in seen:
            seen.append(r)
    return [GateBlock(gate, r) for r in seen]
