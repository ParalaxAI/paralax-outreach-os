"""A small campaign world for Channel Strategist tests (test data only, fictional .example values)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.core.clock import FrozenClock
from paralax.db.models import (
    AccountPool,
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Lead,
    Person,
    SendingAccount,
)

VALUES = {
    "email": "feras@dunelinemotors.example",
    "whatsapp": "+971501230001",
    "linkedin": "linkedin.com/in/feras-fixture",
    "phone": "+97142220001",
}


@dataclass
class W:
    campaign: Campaign
    brief: Brief
    company: Company
    cc: CampaignCompany
    person: Person
    lead: Lead
    cps: dict[str, ContactPoint] = field(default_factory=dict)
    pools: dict[str, AccountPool] = field(default_factory=dict)
    accounts: dict[str, SendingAccount] = field(default_factory=dict)


def build(
    session: Session,
    clock: FrozenClock,
    *,
    ticked: tuple[str, ...] = ("email", "whatsapp", "linkedin"),
    contacts: dict[str, dict[str, Any]] | None = None,
    accounts: tuple[str, ...] = ("email", "whatsapp", "linkedin"),
    title: str = "Sales Manager",
    priority: int = 2,
    options: dict[str, bool] | None = None,
) -> W:
    s, now = session, clock.now()
    camp = Campaign(name="Fixture dealers", status="active", options=dict(options or {}))
    s.add(camp)
    s.flush()
    brief = Brief(
        campaign_id=camp.id,
        version=1,
        geography="UAE",
        limits={"channels_allowed": list(ticked)},
        approved_at=now - timedelta(days=1),
    )
    s.add(brief)
    s.flush()
    camp.approved_brief_id = brief.id
    company = Company(name="Dune Line Motors", normalized_domain="dunelinemotors.example", country="AE")
    s.add(company)
    s.flush()
    cc = CampaignCompany(
        campaign_id=camp.id, company_id=company.id, priority=priority, in_approved_target_list=True
    )
    s.add(cc)
    s.flush()
    person = Person(company_id=company.id, full_name="Feras Fixture", title=title)
    s.add(person)
    s.flush()
    lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id, state="new", wave=1)
    s.add(lead)
    s.flush()
    w = W(campaign=camp, brief=brief, company=company, cc=cc, person=person, lead=lead)
    spec = (
        contacts
        if contacts is not None
        else {
            "whatsapp": {"verification": "verified", "publicly_listed": True},
            "email": {"verification": "verified"},
            "linkedin": {"verification": "verified", "provider_ref": "ACoAAFixture"},
        }
    )
    for ch, kw in spec.items():
        cp = ContactPoint(
            person_id=person.id,
            company_id=company.id,
            channel=ch,
            value_normalized=kw.pop("value", VALUES[ch]),
            source="https://dunelinemotors.example/team",
            verified_at=now - timedelta(days=1),
            verifier="fake",
            **kw,
        )
        s.add(cp)
        w.cps[ch] = cp
    for ch in accounts:
        pool = AccountPool(channel=ch, name=f"{ch} pool", status="active")
        s.add(pool)
        s.flush()
        acc = SendingAccount(
            pool_id=pool.id,
            channel=ch,
            provider="fake",
            address=f"{ch}-sender@paralax.example" if ch == "email" else f"{ch}-sender-1",
            status="active",
            current_daily_volume=25,
            timezone="Asia/Dubai",
        )
        s.add(acc)
        w.pools[ch], w.accounts[ch] = pool, acc
    s.flush()
    return w
