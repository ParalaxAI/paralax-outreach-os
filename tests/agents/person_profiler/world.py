"""A dealer on the approved target list with two named people (as the Buyer Mapper leaves them), a company
moment stored as a finding, and a LinkedIn pool account for budgeted profile reads. Test data only: every
name,
company and URL is fictional (``fixture`` / ``.example``)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
from paralax.adapters.impl.linkedin_profile_fake import FakeProfileReader
from paralax.agents.base import AdapterLookup, AgentContext
from paralax.agents.defaults import effective_defaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.person_profiler.agent import PersonProfiler
from paralax.db.models import (
    AccountPool,
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    Finding,
    Lead,
    Person,
    SendingAccount,
)
from paralax.llm import FakeLLM

OWNER_URL = "https://www.linkedin.com/in/fixture-khalid-am"
PRESS = "https://www.gulfnews.example/motoring/dune-line-second-showroom"


def owner_profile(clock: Any, *, company: str = "Dune Line Motors") -> dict[str, Any]:
    today = clock.now().date()
    return {
        "provider_id": "ACoAAFIXTURE01",
        "name": "Khalid Al Mansoori",
        "headline": "Owner at Dune Line Motors",
        "current_positions": [{"company": company, "title": "Owner", "start": "2014-03"}],
        "work_experience": [{"company": "Gulf Fixture Finance", "title": "Credit analyst", "current": False}],
        "posts": [
            {
                "url": "https://www.linkedin.com/posts/fixture-khalid-am_weekend",
                "date": (today - timedelta(days=20)).isoformat(),
                "kind": "authored",
                "text": "Weekend enquiries doubled since we listed on two portals",
            },
            {
                "url": "https://www.linkedin.com/posts/fixture-khalid-am_grad",
                "date": (today - timedelta(days=5)).isoformat(),
                "kind": "authored",
                "text": "Proud father: my son graduated today",
            },
            {
                "url": "https://www.linkedin.com/posts/fixture-khalid-am_ramadan",
                "date": (today - timedelta(days=30)).isoformat(),
                "kind": "authored",
                "text": "Ramadan Kareem to all our customers",
            },
        ],
    }


def build(session: Session, clock: Any, *, approved: bool = True, reading: bool = True) -> dict[str, Any]:
    now = clock.now()
    camp = Campaign(name="UAE dealers", status="active", options={"linkedin_profile_reading": reading})
    session.add(camp)
    session.flush()
    brief = Brief(campaign_id=camp.id, offer="WhatsApp lead handling: instant first reply to enquiries")
    session.add(brief)
    session.flush()
    camp.approved_brief_id = brief.id
    co = Company(name="Dune Line Motors", normalized_domain="dunelinemotors.example", country="AE")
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
    owner = Person(
        company_id=co.id,
        full_name="Khalid Al Mansoori",
        title="Owner",
        profile_url=OWNER_URL,
        card={"channel_plan": ["whatsapp", "email"], "primary_channel": "whatsapp"},
    )
    manager = Person(
        company_id=co.id,
        full_name="Sara Haddad",
        title="Sales Manager",
        card={
            "sources": [
                {
                    "sid": "bm1",
                    "type": "company_website",
                    "url": "https://dunelinemotors.example/team",
                    "about": "person",
                    "note": "names her as sales manager",
                },
                {
                    "sid": "bm2",
                    "type": "own_professional_post",
                    "kind": "authored",
                    "url": "https://www.linkedin.com/posts/fixture-sara_training",
                    "published_at": (now - timedelta(days=12)).date().isoformat(),
                    "about": "person",
                    "excerpt": "training two new sales staff on WhatsApp replies",
                },
            ]
        },
    )
    session.add_all([owner, manager])
    session.flush()
    lead_o = Lead(campaign_id=camp.id, person_id=owner.id, campaign_company_id=cc.id, wave=1, state="new")
    lead_m = Lead(campaign_id=camp.id, person_id=manager.id, campaign_company_id=cc.id, wave=2, state="new")
    session.add_all([lead_o, lead_m])
    session.add(
        Finding(
            campaign_id=camp.id,
            company_id=co.id,
            kind="hook",
            method="press",
            text="Dune Line Motors opens second showroom in Al Quoz",
            observed_at=now - timedelta(days=38),
            source_url=PRESS,
            extra={"source_type": "press_trade_media"},
        )
    )
    session.add(  # a measurement: the Copywriter's proof, never a person hook
        Finding(
            campaign_id=camp.id,
            company_id=co.id,
            kind="measured",
            method="mystery_shop",
            text="WhatsApp reply took 4 hours",
            observed_at=now - timedelta(days=3),
            source_url="https://evidence.example/1",
        )
    )
    pool = AccountPool(channel="linkedin", name="LinkedIn pool")
    session.add(pool)
    session.flush()
    account = SendingAccount(
        pool_id=pool.id,
        channel="linkedin",
        provider="fake",
        address="fixture-salesnav",
        display_name="Ali",
        status="active",
        current_daily_volume=200,
    )
    session.add(account)
    session.flush()
    return {
        "campaign": camp,
        "company": co,
        "cc": cc,
        "owner": owner,
        "manager": manager,
        "lead_o": lead_o,
        "lead_m": lead_m,
        "account": account,
    }


def reader(session: Session, clock: Any, w: dict[str, Any], profiles: dict[str, Any] | None = None) -> Any:
    fake = FakeProfileReader(profiles if profiles is not None else {OWNER_URL: owner_profile(clock)})
    return BudgetedProfileReader(
        fake, implementation="fake", session=session, campaign_id=w["campaign"].id, clock=clock
    ), fake


def ctx(session: Session, clock: Any, campaign_id: str, adapters: dict[str, Any]) -> AgentContext:
    kb = KnowledgeBase.load("person_profiler")
    return AgentContext(
        session=session,
        clock=clock,
        settings=None,
        campaign_id=campaign_id,
        job_id=None,
        adapters=AdapterLookup(adapters),
        llm=FakeLLM(),
        knowledge=kb,
        defaults=effective_defaults(session, "person_profiler", campaign_id=campaign_id, kb=kb),
        agent_name="person_profiler",
    )


def run(session: Session, clock: Any, w: dict[str, Any], adapters: dict[str, Any], **inp: Any) -> Any:
    c = ctx(session, clock, w["campaign"].id, adapters)
    if "lead_id" not in inp:
        inp.setdefault("campaign_company_id", w["cc"].id)
    return PersonProfiler().run(c, inp)
