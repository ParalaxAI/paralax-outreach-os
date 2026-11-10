"""Test world for the whatsapp_enquiry method (the mystery shop): a car-dealer campaign, one company with a
verified published WhatsApp number, a dedicated mystery-shop number and a fake WhatsApp provider."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.capabilities.chat import ChatMessage, ChatSummary, wa_attendee
from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.agents.proxy_researcher.methods import whatsapp_enquiry as we
from paralax.core.clock import FrozenClock
from paralax.db.models import (
    AccountPool,
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Industry,
    SendingAccount,
)

# Tue 10 Nov 2026 10:30 Dubai (06:30 UTC): inside the core band (Mon-Thu 10:00-12:00)
TUE_1030 = datetime(2026, 11, 10, 6, 30, tzinfo=UTC)
SAT_1030 = datetime(2026, 11, 14, 6, 30, tzinfo=UTC)
MS_REF = "paralax-971500000099"
COMPANY_NUMBER = "+971501112222"
LISTING_URL = "https://dealer.example/used-cars"
LISTING_PAGE = (
    "<html><body><h1>Used cars</h1><ul>"
    "<li>2021 Toyota Land Cruiser GXR - AED 189,000 - 64,000 km</li>"
    "<li>Nissan Patrol LE 2019 - AED 145,000</li></ul></body></html>"
)
LISTING = "2021 Toyota Land Cruiser GXR"


@dataclass
class MSWorld:
    session: Session
    clock: FrozenClock
    campaign: Campaign
    company: Company
    cc: CampaignCompany
    pool: AccountPool
    account: SendingAccount
    cp: ContactPoint
    fake: FakeChatProvider
    web: FakeWebFetcher | None = None
    extra_ccs: list[CampaignCompany] = field(default_factory=list)

    def req(self, cc: CampaignCompany | None = None, **params: Any) -> we.EnquiryRequest:
        return we.EnquiryRequest(
            session=self.session,
            clock=self.clock,
            campaign_company_id=(cc or self.cc).id,
            params=params,
            adapters={"whatsapp_sender": self.fake, "web_fetch": self.web},
        )

    def start(self, cc: CampaignCompany | None = None, **params: Any) -> we.EnquiryStart:
        return we.start(self.req(cc, **params))

    def chat(self) -> ChatSummary:
        return ChatSummary(
            chat_id=self.enquiry().provider_chat_id,
            account_id=MS_REF,
            channel="whatsapp",
            attendee_provider_id=wa_attendee(COMPANY_NUMBER),
        )

    def enquiry(self) -> Any:
        from sqlalchemy import select

        from paralax.db.models import ResearchEnquiry

        return self.session.scalars(select(ResearchEnquiry).order_by(ResearchEnquiry.created_at)).first()

    def reply(
        self, text: str, *, after: timedelta | None = None, at: datetime | None = None
    ) -> dict[str, int]:
        """The company answers in the chat; routed exactly like the poller / webhook do."""
        when = at or (self.clock.now() + (after or timedelta()))
        self.clock.set(when)
        msg = ChatMessage(
            message_id=f"in-{when.timestamp()}-{len(text)}",
            chat_id=self.enquiry().provider_chat_id,
            sender_id=wa_attendee(COMPANY_NUMBER),
            text=text,
            sent_at=when,
        )
        return we.route_inbound(
            self.session, self.account, self.chat(), [msg], clock=self.clock, sender=self.fake
        )

    def tick(self, at: datetime | None = None) -> dict[str, int]:
        if at is not None:
            self.clock.set(at)
        return we.tick_account(self.session, self.account, clock=self.clock, sender=self.fake)

    def sent_texts(self) -> list[str]:
        return [r["text"] for r in self.enquiry().transcript if r["dir"] == "out"]


def add_company(w: MSWorld, name: str, number: str, *, industry: Industry | None = None) -> CampaignCompany:
    s = w.session
    site = f"https://{name.lower().replace(' ', '')}.example"
    c = Company(name=name, country="AE", website=site)
    if w.web is not None:
        w.web.pages.setdefault(f"{site}/used-cars", LISTING_PAGE)
    s.add(c)
    s.flush()
    cc = CampaignCompany(campaign_id=w.campaign.id, company_id=c.id, industry_id=w.cc.industry_id)
    s.add(cc)
    s.add(
        ContactPoint(
            company_id=c.id,
            channel="whatsapp",
            value_normalized=number,
            source=f"https://{name.lower().replace(' ', '')}.example/contact",
            verification="verified",
            publicly_listed=True,
        )
    )
    s.flush()
    w.extra_ccs.append(cc)
    return cc


def build_ms_world(
    session: Session,
    *,
    now: datetime = TUE_1030,
    industry: str = "Used car dealers",
    roles: list[str] | None = None,
    published_hours: dict[str, Any] | None = None,
    approve_scripts: bool = True,
    listing_page: str | None = LISTING_PAGE,
) -> MSWorld:
    clock = FrozenClock(now)
    campaign = Campaign(name="Dealers test", status="active")
    session.add(campaign)
    session.flush()
    brief = Brief(
        campaign_id=campaign.id,
        offer="An AI assistant that answers buyers on WhatsApp in seconds",
        direction="Dealers that lose buyers to slow replies",
        approved_at=now,
    )
    ind = Industry(campaign_id=campaign.id, name=industry)
    session.add_all([brief, ind])
    session.flush()
    campaign.approved_brief_id = brief.id
    ext: dict[str, Any] = {}
    if published_hours:
        ext = {"published_hours": published_hours, "published_hours_source": "https://dealer.example/contact"}
    company = Company(name="Falcon Motors", country="AE", website="https://dealer.example", external_ids=ext)
    session.add(company)
    session.flush()
    cc = CampaignCompany(campaign_id=campaign.id, company_id=company.id, industry_id=ind.id, priority=1)
    pool = AccountPool(channel="whatsapp", name="mystery shop")
    session.add_all([cc, pool])
    session.flush()
    account = SendingAccount(
        pool_id=pool.id,
        channel="whatsapp",
        provider="fake",
        address="+971500000099",
        display_name="Research",
        provider_account_ref=MS_REF,
        config={"roles": roles if roles is not None else ["mystery_shop"]},
        status="active",
        current_daily_volume=25,
        health={"foreign_snapshot_at": (now - timedelta(days=2)).isoformat(), "foreign_snapshot_count": 0},
    )
    cp = ContactPoint(
        company_id=company.id,
        channel="whatsapp",
        value_normalized=COMPANY_NUMBER,
        source="https://dealer.example/contact",
        verification="verified",
        publicly_listed=True,
    )
    session.add_all([account, cp])
    session.flush()
    fake = FakeChatProvider(channel="whatsapp", now=now)
    fake.add_account(MS_REF)
    web = FakeWebFetcher({LISTING_URL: listing_page} if listing_page else {}, clock=clock)
    if approve_scripts:
        approve_all_scripts(session, clock)
    return MSWorld(session, clock, campaign, company, cc, pool, account, cp, fake, web)


def approve_all_scripts(session: Session, clock: Any) -> None:
    """The owner has approved every script exactly as it is in the defaults (PR-048)."""
    from paralax.db.models import Approval
    from paralax.services import enquiry_scripts

    enquiry_scripts.request_all(session, clock=clock)
    for a in session.query(Approval).filter_by(kind=enquiry_scripts.KIND, status="pending"):
        a.status, a.decided_at = "approved", clock.now()
    session.flush()
