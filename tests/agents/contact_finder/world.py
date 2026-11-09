"""A dealer on the approved target list, as the Market Mapper leaves it, for the Contact Finder tests.

The company-level contact has: a WhatsApp number from the dealer's own website (wa.me link), a mobile and a
landline from its Google listing, and a role email from the website. Plus helpers to run the agent live
(fake tools, test qualification) and to add WhatsApp checker accounts.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.impl.email_verifier_fake import FakeEmailVerifier
from paralax.adapters.impl.whatsapp_check_fake import FakeWhatsAppChecker
from paralax.agents.base import AdapterLookup, AgentContext
from paralax.agents.contact_finder.agent import ContactFinder
from paralax.agents.defaults import effective_defaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import (
    AccountPool,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Lead,
    Person,
    SendingAccount,
)
from paralax.llm import FakeLLM

SITE = "https://dunelinemotors.example"
PLACES = "https://www.google.com/maps/place/?q=place_id:fixture-duneline"
WA_SITE = "+971501110000"  # wa.me link on the dealer's site
MOBILE_LISTED = "+971502220000"  # mobile on the Google listing
LANDLINE = "+97143334444"
ROLE_EMAIL = "info@dunelinemotors.example"


def build(session: Session, *, approved: bool = True) -> dict[str, Any]:
    camp = Campaign(name="UAE dealers", status="active")
    session.add(camp)
    session.flush()
    co = Company(
        name="Dune Line Motors",
        normalized_domain="dunelinemotors.example",
        website=SITE,
        phones=[MOBILE_LISTED, LANDLINE],
        country="AE",
        sources=[{"kind": "places", "url": PLACES}, {"kind": "website", "url": SITE}],
    )
    session.add(co)
    session.flush()
    cc = CampaignCompany(
        campaign_id=camp.id,
        company_id=co.id,
        priority=1,
        status="qualified",
        in_approved_target_list=approved,
    )
    session.add(cc)
    session.flush()
    person = Person(company_id=co.id, full_name="", is_company_contact=True)
    session.add(person)
    session.flush()
    lead = Lead(
        campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id, buying_role="company_contact"
    )
    session.add(lead)
    rows = [
        ("whatsapp", WA_SITE, f"{SITE}/contact", True),
        ("phone", MOBILE_LISTED, PLACES, True),
        ("phone", LANDLINE, PLACES, True),
        ("email", ROLE_EMAIL, f"{SITE}/contact", True),
    ]
    for ch, val, src, listed in rows:
        session.add(
            ContactPoint(
                person_id=person.id,
                company_id=co.id,
                channel=ch,
                value_normalized=val,
                source=src,
                publicly_listed=listed,
            )
        )
    session.flush()
    return {"campaign": camp, "company": co, "cc": cc, "person": person, "lead": lead}


def ctx(session: Session, clock: Any, campaign_id: str, adapters: dict[str, Any]) -> AgentContext:
    kb = KnowledgeBase.load("contact_finder")
    return AgentContext(
        session=session,
        clock=clock,
        settings=None,
        campaign_id=campaign_id,
        job_id=None,
        adapters=AdapterLookup(adapters),
        llm=FakeLLM(),
        knowledge=kb,
        defaults=effective_defaults(session, "contact_finder", campaign_id=campaign_id, kb=kb),
        agent_name="contact_finder",
    )


def fakes(
    clock: Any, *, wa: dict[str, dict[str, Any]] | None = None, emails: dict[str, str] | None = None
) -> dict:
    return {
        "email_verifier": FakeEmailVerifier(emails, clock=clock),
        "whatsapp_check": FakeWhatsAppChecker(wa or {}, clock=clock),
    }


def run(session: Session, clock: Any, w: dict[str, Any], adapters: dict[str, Any], **inp: Any) -> Any:
    c = ctx(session, clock, w["campaign"].id, adapters)
    return ContactFinder().run(c, {"campaign_company_id": w["cc"].id, **inp})


def whatsapp_account(
    session: Session, *, address: str, roles: list[str] | None = None, age_hours: float = 48, now: datetime
) -> SendingAccount:
    pool = session.query(AccountPool).filter_by(channel="whatsapp").first()
    if pool is None:
        pool = AccountPool(name="WhatsApp", channel="whatsapp")
        session.add(pool)
        session.flush()
    acct = SendingAccount(
        pool_id=pool.id,
        channel="whatsapp",
        provider="waha",
        address=address,
        provider_account_ref=f"paralax-{address.strip('+')}",
        config={"roles": roles} if roles else {},
        status="active",
    )
    session.add(acct)
    session.flush()
    acct.created_at = now - timedelta(hours=age_hours)
    session.flush()
    return acct


NOW = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)
