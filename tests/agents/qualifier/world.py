"""A mapped dealer with a careers page, for the Qualifier tests: DB rows, fake website, a FakeLLM."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.db.models import Brief, Campaign, CampaignCompany, Company, Industry
from paralax.llm import FakeLLM

SITE = "https://dunelinemotors.example"
HOME = """<html><body><h1>Dune Line Motors</h1>
<a href="/careers">Careers</a> <a href="/about">About us</a> <a href="https://wa.me/97165557700">WhatsApp
us</a>
<p>Every listing: WhatsApp us or call. No online chat.</p></body></html>"""
CAREERS = """<html><body><h2>Sales Coordinator</h2>
<p>Respond to online enquiries and reply to WhatsApp leads; follow up leads daily.</p><p>Posted 2026-11-02</p>
</body></html>"""
ABOUT = """<html><body><p>We run 4 branches across the UAE with 395 cars in stock.</p></body></html>"""

EXTRACTION = {
    "size_signals": [
        {
            "signal_type": "branch_count",
            "value": 4,
            "excerpt": "We run 4 branches across the UAE",
            "source_url": f"{SITE}/about",
        },
        {
            "signal_type": "headcount",
            "value": 900,
            "excerpt": "We employ 900 people",
            "source_url": f"{SITE}/about",
        },
    ],
    "job_posts": [
        {
            "title": "Sales Coordinator",
            "excerpt": "Respond to online enquiries and reply to WhatsApp leads; follow up leads daily.",
            "published_at": "2026-11-02",
            "language": "en",
            "source_url": f"{SITE}/careers",
        },
    ],
    "observations": [
        {"excerpt": "Every listing: WhatsApp us or call. No online chat.", "source_url": SITE},
    ],
}


def judge(system: str, user: str, schema: Any) -> dict:
    items = []
    for line in user.splitlines():
        m = re.match(r"- (\S+) \[(\w+)\] (.*)", line)
        if not m:
            continue
        sid, _, text = m.groups()
        low = text.lower()
        if "instant" in low and "chat" in low:
            items.append(
                {"id": sid, "problem_not_visible": True, "how_judged": f"{sid}: instant chat on site"}
            )
        elif any(w in low for w in ("whatsapp", "phone", "call", "no online booking", "gold rate")):
            items.append(
                {
                    "id": sid,
                    "model_dependence": True,
                    "how_judged": f"{sid}: enquiries go to WhatsApp/phone with no instant reply (QL-020)",
                }
            )
        else:
            items.append({"id": sid, "how_judged": f"{sid}: no company-specific sign"})
    return {"items": items}


def llm() -> FakeLLM:
    return FakeLLM(
        {
            "qualifier.classify_offer": {
                "offer_type": "speed_to_lead",
                "problem": "slow_reply",
                "how_judged": "answers enquiries in seconds",
            },
            "qualifier.extract_signals": EXTRACTION,
            "qualifier.judge_signals": judge,
        }
    )


def fetcher(clock: Any) -> FakeWebFetcher:
    return FakeWebFetcher({SITE: HOME, f"{SITE}/careers": CAREERS, f"{SITE}/about": ABOUT}, clock=clock)


def mapped_company(
    session: Session,
    *,
    name: str = "Dune Line Motors",
    industry: str = "used_car_dealers",
    campaign: Campaign | None = None,
    website: str | None = SITE,
) -> CampaignCompany:
    if campaign is None:
        campaign = Campaign(name="Dealers", status="active")
        session.add(campaign)
        session.flush()
        b = Brief(
            campaign_id=campaign.id,
            version=1,
            direction="Dealers lose buyers because WhatsApp enquiries wait hours for a first reply",
            offer="AI agent that answers every enquiry in seconds",
            geography="UAE",
            goal_number=10,
            goal_metric="meetings booked",
            goal_date=date(2026, 12, 15),
            limits={"channels": ["email"], "do_not_target": ["Falcons GT"]},
        )
        session.add(b)
        session.flush()
        campaign.approved_brief_id = b.id
    ind = session.query(Industry).filter_by(campaign_id=campaign.id, name=industry).first()
    if ind is None:
        ind = Industry(campaign_id=campaign.id, name=industry, reason="first reply wins the viewing")
        session.add(ind)
        session.flush()
    c = Company(
        name=name,
        normalized_domain=website.split("//")[1] if website else None,
        website=website or "",
        phones=["+97165557700"],
        city="Sharjah",
        country="AE",
        external_ids={"google_place_ids": [f"pl-{name}"]},
        size_signals={
            "signals": [
                {
                    "kind": "places_user_rating_count",
                    "value": 240,
                    "source_url": "https://maps.google.com/?cid=1",
                    "observed_at": "2026-11-08T06:00:00+00:00",
                }
            ],
            "emirate": "Sharjah",
        },
        sources=[],
    )
    session.add(c)
    session.flush()
    cc = CampaignCompany(campaign_id=campaign.id, company_id=c.id, industry_id=ind.id, status="mapped")
    session.add(cc)
    session.flush()
    return cc
