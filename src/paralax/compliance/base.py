"""Per-country compliance packs (Gate 8). No pack for the resolved country -> the gate blocks (fail closed).

Country resolution order (BUILD_PLAN "Compliance"): the company's location FIRST; else the phone
country code of a phone/WhatsApp contact; else the email ccTLD; else None.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol

from paralax.domain.normalize import email_domain, phone_region


class OutboundContext(Protocol):
    """What a pack reads. `orchestrator.gates.base.SendContext` satisfies this structurally."""

    message: Any
    contact_point: Any
    sending_account: Any
    now: datetime
    is_first_touch: bool
    is_reply: bool
    attachments: Sequence[Any]
    recipients: Sequence[str]
    prior_outbound_to_lead: Sequence[Any]
    last_inbound_at: datetime | None
    linkedin_connected: bool
    linkedin_kind: str
    linkedin_invites_today: int | None
    linkedin_invites_week: int | None
    policies: Mapping[str, Any]


class CompliancePack(ABC):
    country: str
    rules: Mapping[str, Any]

    @abstractmethod
    def check_outbound(self, ctx: OutboundContext) -> list[str]:
        """Block reasons for an outbound message (empty = compliant)."""

    @abstractmethod
    def allowed_now(self, dt_utc: datetime, *, is_reply: bool = False, channel: str = "") -> bool:
        """Is sending allowed at this instant? Naive datetimes are never allowed. ``is_reply``: a reply to
        someone who wrote to us first (packs may give replies their own window). ``channel``: packs may
        allow some channels on more days (e.g. email at the weekend)."""

    @abstractmethod
    def opt_out_line(self, language: str) -> str: ...

    def opt_out_required(self) -> bool:
        """Does every outgoing message carry the opt-out line? Packs may switch it off (owner decision)."""
        return True

    @abstractmethod
    def detect_opt_out(self, text: str) -> bool:
        """Is this inbound text an opt-out request?"""


# email ccTLDs that are not the ISO code
_CCTLD_TO_ISO = {"uk": "GB"}
# two-letter TLDs that are used generically, not as a country signal
_GENERIC_CCTLDS = frozenset(
    {"io", "ai", "co", "me", "tv", "cc", "ly", "gg", "to", "fm", "ws", "so", "sh", "im"}
)


def resolve_country(company: Any, contact_point: Any) -> str | None:
    country = (getattr(company, "country", "") or "").strip().upper() if company is not None else ""
    if len(country) == 2 and country.isalpha():
        return country
    if contact_point is None:
        return None
    channel = (getattr(contact_point, "channel", "") or "").lower()
    value = getattr(contact_point, "value_normalized", "") or ""
    if channel in {"phone", "whatsapp", "sms"}:
        return phone_region(value)
    if channel == "email":
        dom = email_domain(value)
        tld = dom.rsplit(".", 1)[-1] if "." in dom else ""
        if len(tld) == 2 and tld.isalpha() and tld not in _GENERIC_CCTLDS:
            return _CCTLD_TO_ISO.get(tld, tld.upper())
    return None


_REGISTRY: dict[str, CompliancePack] = {}


def register_pack(pack: CompliancePack) -> None:
    _REGISTRY[pack.country.upper()] = pack


def get_pack(country: str | None) -> CompliancePack | None:
    if not country:
        return None
    if not _REGISTRY:
        _load_builtin()
    return _REGISTRY.get(country.strip().upper())


def _load_builtin() -> None:
    from paralax.compliance.uae import UAEPack

    register_pack(UAEPack())
