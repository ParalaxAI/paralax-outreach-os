"""Shared fixtures for the Proxy Researcher and Report Builder tests: a campaign with companies, fake reviews
and fake websites (no network)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.capabilities.reviews import Review
from paralax.adapters.impl.places_fake import FakePlaces
from paralax.adapters.impl.reviews_fake import FakeReviews
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.agents.base import AdapterLookup, AgentContext
from paralax.agents.defaults import effective_defaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.core.clock import FrozenClock
from paralax.db.models import Brief, Campaign, CampaignCompany, Company, Industry
from paralax.llm import FakeLLM

COMPLAINTS = [
    "Waited two days for a reply to book",
    "Nobody answered my calls",
    "Kept waiting an hour past my appointment",
    "Reception never called me back",
]


def reviews_for(place: str, now: datetime, *, n: int = 25, answered_every: int = 2) -> list[Review]:
    out = []
    for i in range(n):
        neg = i % 5 == 0
        published = now - timedelta(days=10 + i * 12)
        answered = i % answered_every == 0
        out.append(
            Review(
                review_id=f"{place}-r{i:02d}",
                place_id=place,
                rating=1 if neg else 5,
                text=COMPLAINTS[i % len(COMPLAINTS)] if neg else "Friendly doctor, clean clinic",
                published_at=published,
                owner_response_text="Thank you for your feedback" if answered else None,
                owner_response_at=published + timedelta(days=3) if answered else None,
            )
        )
    return out


def site_pages(domain: str, *, whatsapp: bool = True, slot: str | None = "2026-11-12T10:00:00+04:00") -> dict:
    home = '<a href="tel:+97143330000">Call</a>'
    if whatsapp:
        home += '<a href="https://wa.me/971500000001">WhatsApp us</a>'
    home += f'<a href="https://calendly.com/{domain.split(".")[0]}/consult">Book online</a>'
    pages = {
        f"https://{domain}/": home,
        f"https://{domain}/contact": '<form><input name="email"><textarea name="message"></textarea></form>',
    }
    booking = "<h1>Pick a time</h1>"
    if slot:
        booking += f'<button data-slot="{slot}">slot</button>'
    pages[f"https://calendly.com/{domain.split('.')[0]}/consult"] = booking
    return pages


@dataclass
class World:
    session: Session
    clock: FrozenClock
    campaign: Campaign
    brief: Brief
    industry: Industry
    companies: list[Company] = field(default_factory=list)
    ccs: list[CampaignCompany] = field(default_factory=list)
    pages: dict[str, Any] = field(default_factory=dict)
    reviews: dict[str, list[Review]] = field(default_factory=dict)

    def adapters(self, **override: Any) -> AdapterLookup:
        base = {
            "places": FakePlaces([]),
            "reviews": FakeReviews(self.reviews),
            "web_fetch": FakeWebFetcher(self.pages, clock=self.clock),
        }
        base.update(override)
        return AdapterLookup({k: v for k, v in base.items() if v is not None})

    def ctx(self, agent: str, *, adapters: Any = None, llm: Any = None, mode: str = "live") -> AgentContext:
        kb = KnowledgeBase.load(agent)
        return AgentContext(
            session=self.session,
            clock=self.clock,
            settings=None,
            campaign_id=self.campaign.id,
            job_id=None,
            adapters=adapters if adapters is not None else self.adapters(),
            llm=llm or FakeLLM(),
            knowledge=kb,
            defaults=effective_defaults(self.session, agent, campaign_id=self.campaign.id, kb=kb),
            agent_name=agent,
            mode=mode,
        )


def build_world(
    session: Session,
    clock: FrozenClock,
    *,
    n: int = 1,
    industry: str = "Dental clinics",
    review_scraping: bool = True,
    reviews_per_place: int = 25,
) -> World:
    campaign = Campaign(name="Clinics test", status="active", options={"review_scraping": review_scraping})
    session.add(campaign)
    session.flush()
    brief = Brief(
        campaign_id=campaign.id,
        offer="An AI booking assistant that answers patients in seconds",
        direction="Clinics that lose patients to slow booking",
        approved_at=clock.now(),
    )
    ind = Industry(campaign_id=campaign.id, name=industry)
    session.add_all([brief, ind])
    session.flush()
    campaign.approved_brief_id = brief.id
    w = World(session=session, clock=clock, campaign=campaign, brief=brief, industry=ind)
    for i in range(n):
        domain = f"clinic{i}.example"
        c = Company(
            name=f"Clinic {chr(65 + i)} Dental",
            website=f"https://{domain}",
            normalized_domain=domain,
            country="AE",
            external_ids={"google_place_id": f"place{i}"},
            size_signals={"rating": 4.3, "user_rating_count": 40 + i},
        )
        session.add(c)
        session.flush()
        cc = CampaignCompany(campaign_id=campaign.id, company_id=c.id, industry_id=ind.id, priority=1 + i % 2)
        session.add(cc)
        session.flush()
        w.companies.append(c)
        w.ccs.append(cc)
        w.pages.update(site_pages(domain, whatsapp=i % 2 == 0))
        w.reviews[f"place{i}"] = reviews_for(
            f"place{i}", clock.now(), n=reviews_per_place, answered_every=2 + i % 3
        )
    return w
