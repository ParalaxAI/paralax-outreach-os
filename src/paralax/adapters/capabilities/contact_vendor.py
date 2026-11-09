"""Paid contact-data vendor (capability ``contact_vendor``): the paid step of the Contact Finder waterfall.

Waterfall (Contact Finder CF-007, CF-034..CF-037): free sources first (the company's own website, Google
listing, listing sites, the person's own publications), then a paid vendor at the ``basic`` tier, and the
``premium`` tier only for Priority 1 companies. A vendor's result is only a CANDIDATE: every email still goes
through the email verifier and every mobile through the WhatsApp live-check (CF-002, CF-036: a vendor's
"verified" is never ours).

Spending is guarded by the agent, not the vendor: no reveal without an approved budget (Gate 4, CF-035),
reveals in batches of <= 50 people (CF-034), no duplicate reveal (CF-037). Implementations report what a
reveal cost so the agent can keep inside the budget. No implementation is bound by default; the step is
skipped until one is (``registry.NO_IMPLICIT_FAKE``). Explee is planned as the first real implementation.

Only the fields below come back; anything else a vendor returns (home city, age, photo ...) is discarded at
the adapter boundary (CF-038).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

Tier = Literal["basic", "premium"]


class VendorQuery(BaseModel):
    company_name: str = ""
    company_domain: str = ""
    person_name: str = ""  # empty for a company-level lookup
    person_title: str = ""
    linkedin_url: str = ""
    channels: list[str] = Field(default_factory=list)  # email | whatsapp | phone
    country: str = "AE"


class VendorDetail(BaseModel):
    channel: Literal["email", "whatsapp", "phone"]
    value: str
    is_personal: bool = False  # a personal (free-mail) address or a personal mobile


class VendorReveal(BaseModel):
    vendor: str
    request_id: str
    tier: Tier = "basic"
    details: list[VendorDetail] = Field(default_factory=list)
    credits_used: float = 0.0
    cost_usd: float = 0.0
    revealed_at: datetime


@runtime_checkable
class ContactVendor(Protocol):
    name: str

    def estimate_cost_usd(self, query: VendorQuery, *, tier: Tier) -> float: ...

    def reveal(self, query: VendorQuery, *, tier: Tier) -> VendorReveal: ...
