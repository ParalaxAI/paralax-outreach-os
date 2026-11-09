"""A dealer on the approved target list, as the Market Mapper and Qualifier leave it, for the Buyer Mapper
tests.

Its own website has a team page naming the owner, a sales manager and a sales executive. Helpers build the
fake tools (web fetcher, the LLM's page extraction, the budgeted LinkedIn reader on a Sales Navigator pool
account) and run the agent live.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
from paralax.adapters.impl.linkedin_profile_fake import FakeProfileReader
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.agents.base import AdapterLookup, AgentContext
from paralax.agents.buyer_mapper.agent import BuyerMapper
from paralax.agents.defaults import effective_defaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import (
    AccountPool,
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    Lead,
    Person,
    SendingAccount,
)
from paralax.llm import FakeLLM

SITE = "https://dunelinemotors.example"
TEAM = f"{SITE}/our-team"
LI_FERAS = "https://www.linkedin.com/in/fixture-feras"
HOME_HTML = f'<html><body><h1>Dune Line Motors</h1><a href="{TEAM}">Our team</a></body></html>'
TEAM_HTML = """<html><body><h1>Our team</h1>
<p>Feras Haddad, Owner &amp; General Manager</p>
<p>Nebras Haddad, Sales Manager</p>
<p>Sameer Khan, Sales Executive</p>
</body></html>"""

EXTRACTED = {
    "people": [
        {"name": "Feras Haddad", "title": "Owner & General Manager", "source_url": TEAM},
        {"name": "Nebras Haddad", "title": "Sales Manager", "source_url": TEAM},
        {"name": "Sameer Khan", "title": "Sales Executive", "source_url": TEAM},
        {"name": "Ghost Person", "title": "CEO", "source_url": TEAM},  # not on the page: must be dropped
    ]
}


def build(
    session: Session, *, approved: bool = True, linkedin_reading: bool = True, priority: int = 1
) -> dict[str, Any]:
    camp = Campaign(
        name="UAE dealers", status="active", options={"linkedin_profile_reading": linkedin_reading}
    )
    session.add(camp)
    session.flush()
    brief = Brief(campaign_id=camp.id, offer="WhatsApp lead handling: instant first reply to every enquiry")
    session.add(brief)
    session.flush()
    camp.approved_brief_id = brief.id
    co = Company(
        name="Dune Line Motors",
        normalized_domain="dunelinemotors.example",
        website=SITE,
        phones=["+97143334444"],
        city="Dubai",
        country="AE",
    )
    session.add(co)
    session.flush()
    cc = CampaignCompany(
        campaign_id=camp.id,
        company_id=co.id,
        priority=priority,
        status="qualified",
        in_approved_target_list=approved,
    )
    session.add(cc)
    session.flush()
    company_contact = Person(company_id=co.id, full_name="", is_company_contact=True)
    session.add(company_contact)
    session.flush()
    session.add(
        Lead(
            campaign_id=camp.id,
            person_id=company_contact.id,
            campaign_company_id=cc.id,
            buying_role="company_contact",
        )
    )
    pool = AccountPool(name="LinkedIn", channel="linkedin", status="active")
    session.add(pool)
    session.flush()
    acct = SendingAccount(
        pool_id=pool.id,
        channel="linkedin",
        provider="fake",
        address="li-owner-salesnav",
        display_name="Owner (Sales Navigator)",
        status="active",
        current_daily_volume=200,
        timezone="Asia/Dubai",
    )
    session.add(acct)
    session.flush()
    return {"campaign": camp, "company": co, "cc": cc, "account": acct, "company_contact": company_contact}


def tools(
    session: Session,
    clock: Any,
    campaign_id: str,
    *,
    pages: dict[str, str] | None = None,
    profiles: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    fetcher = FakeWebFetcher(pages if pages is not None else {SITE: HOME_HTML, TEAM: TEAM_HTML}, clock=clock)
    inner = FakeProfileReader(
        profiles
        if profiles is not None
        else {
            LI_FERAS: {
                "result": "found",
                "current_positions": [{"company": "Dune Line Motors", "company_link": True}],
            }
        }
    )
    reader = BudgetedProfileReader(
        inner, implementation="fake", session=session, campaign_id=campaign_id, clock=clock
    )
    return {"web_fetch": fetcher, "linkedin_profile": reader, "_inner_reader": inner}


def ctx(
    session: Session, clock: Any, campaign_id: str, adapters: dict[str, Any], llm: Any = None
) -> AgentContext:
    kb = KnowledgeBase.load("buyer_mapper")
    return AgentContext(
        session=session,
        clock=clock,
        settings=None,
        campaign_id=campaign_id,
        job_id=None,
        adapters=AdapterLookup({k: v for k, v in adapters.items() if not k.startswith("_")}),
        llm=llm if llm is not None else FakeLLM({"buyer_mapper.extract_people": EXTRACTED}),
        knowledge=kb,
        defaults=effective_defaults(session, "buyer_mapper", campaign_id=campaign_id, kb=kb),
        agent_name="buyer_mapper",
    )


def run(
    session: Session, clock: Any, w: dict[str, Any], adapters: dict[str, Any], llm: Any = None, **inp: Any
) -> Any:
    from paralax.agents.buyer_mapper import research

    research.SLEEP = lambda _s: None  # no real pacing waits in tests
    c = ctx(session, clock, w["campaign"].id, adapters, llm)
    return BuyerMapper().run(c, {"campaign_company_id": w["cc"].id, **inp})
