"""Analytics: from leads discovered to conversion, in plain counts (owner request, 12 Nov 2026). Read-only.

Two funnels, because companies and people are different units:

- Companies: discovered → qualified (P1/P2) → approved targets → reached (anyone there got a first message)
  → replied (anyone there replied) → meeting (anyone there booked).
- People: found → reachable (a verified contact) → reached out (first message sent) → replied → interested
  (warm or further) → meeting booked → client won.

"Reached out" means the person's first outgoing message was sent or delivered; "replied" means any inbound
message from them. Lead states come from ``domain.lead_states`` (written only by ``transition_lead``).
The Results page keeps the Analyst's statistical view (mature cohorts, ranges); this page is the plain tally.
The Home office's funnel screen uses ``summary()`` from here, so both always agree.
The lead-insight sections under the funnels (priority, exclusions, reply rates, response speed, stage by
stage, cost, agent work) are in ``services.analytics_insights``, built from the same facts.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, CampaignCompany, ContactPoint, Lead, Message, Person

SENT = ("sent", "delivered")
INTERESTED = ("warm", "meeting_booked", "proposal_sent", "won")
MEETING = ("meeting_booked", "proposal_sent", "won")
WEEKS = 8
CHANNEL_WORDS = {"whatsapp": "WhatsApp", "email": "Email", "linkedin": "LinkedIn", "phone": "Phone"}


def pct(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


@dataclass
class _Facts:
    ccs: list[CampaignCompany]
    leads: list[Lead]
    first_out: dict[str, tuple[datetime, str]]  # lead id -> (first sent at, channel)
    first_in: dict[str, datetime]  # lead id -> first reply at
    reachable: set[str]  # lead ids with a verified contact


def _facts(db: Session, campaign_id: str | None) -> _Facts:
    q_cc = select(CampaignCompany)
    q_lead = select(Lead)
    if campaign_id:
        q_cc = q_cc.where(CampaignCompany.campaign_id == campaign_id)
        q_lead = q_lead.where(Lead.campaign_id == campaign_id)
    ccs = list(db.scalars(q_cc))
    leads = list(db.scalars(q_lead))
    lead_ids = {lead.id for lead in leads}

    first_out: dict[str, tuple[datetime, str]] = {}
    first_in: dict[str, datetime] = {}
    if lead_ids:
        for lead_id, channel, sent_at, created in db.execute(
            select(Message.lead_id, Message.channel, Message.sent_at, Message.created_at).where(
                Message.direction == "out", Message.status.in_(SENT), Message.lead_id.in_(lead_ids)
            )
        ):
            at = sent_at or created
            if lead_id not in first_out or at < first_out[lead_id][0]:
                first_out[lead_id] = (at, channel)
        for lead_id, received, created in db.execute(
            select(Message.lead_id, Message.received_at, Message.created_at).where(
                Message.direction == "in", Message.lead_id.in_(lead_ids)
            )
        ):
            at = received or created
            if lead_id not in first_in or at < first_in[lead_id]:
                first_in[lead_id] = at

    # reachable: the person has a verified contact, or (company-level contacts like info@) the company has one
    person_ids = {lead.person_id for lead in leads}
    company_of_cc = {cc.id: cc.company_id for cc in ccs}
    verified_people: set[str] = set()
    verified_companies: set[str] = set()
    company_contacts: set[str] = set()
    if person_ids:
        company_contacts = {
            pid
            for (pid,) in db.execute(
                select(Person.id).where(Person.id.in_(person_ids), Person.is_company_contact.is_(True))
            )
        }
        for pid, cid in db.execute(
            select(ContactPoint.person_id, ContactPoint.company_id).where(
                ContactPoint.verification == "verified", ContactPoint.erased_at.is_(None)
            )
        ):
            if pid:
                verified_people.add(pid)
            elif cid:
                verified_companies.add(cid)
    reachable = {
        lead.id
        for lead in leads
        if lead.person_id in verified_people
        or (
            lead.person_id in company_contacts
            and company_of_cc.get(lead.campaign_company_id) in verified_companies
        )
    }
    return _Facts(ccs, leads, first_out, first_in, reachable)


def _stages(rows: list[tuple[str, str, int]]) -> list[dict[str, Any]]:
    first = rows[0][2] if rows else 0
    out = []
    prev = None
    for key, label, n in rows:
        out.append(
            {
                "key": key,
                "label": label,
                "n": n,
                "of_prev": pct(n, prev) if prev is not None else None,
                "of_first": pct(n, first),
                "share": (n / first) if first else 0.0,
            }
        )
        prev = n
    return out


def summary(db: Session, campaign_id: str | None = None) -> dict[str, Any]:
    """Both funnels and the headline rates."""
    f = _facts(db, campaign_id)
    reached = set(f.first_out)
    replied = set(f.first_in)
    by_cc: dict[str, list[Lead]] = defaultdict(list)
    for lead in f.leads:
        by_cc[lead.campaign_company_id].append(lead)

    def booked(lead: Lead) -> bool:
        return lead.state in MEETING

    def any_lead(cc_id: str, pred) -> bool:  # type: ignore[no-untyped-def]
        return any(pred(lead) for lead in by_cc.get(cc_id, ()))

    companies = _stages(
        [
            ("discovered", "Companies discovered", len(f.ccs)),
            ("qualified", "Qualified (P1/P2)", sum(1 for c in f.ccs if c.priority in (1, 2))),
            ("approved", "Approved targets", sum(1 for c in f.ccs if c.in_approved_target_list)),
            ("reached", "Reached out", sum(1 for c in f.ccs if any_lead(c.id, lambda x: x.id in reached))),
            ("replied", "Replied", sum(1 for c in f.ccs if any_lead(c.id, lambda x: x.id in replied))),
            ("meeting", "Meeting booked", sum(1 for c in f.ccs if any_lead(c.id, booked))),
        ]
    )
    interested = sum(1 for lead in f.leads if lead.state in INTERESTED)
    meetings = sum(1 for lead in f.leads if lead.state in MEETING)
    won = sum(1 for lead in f.leads if lead.state == "won")
    people = _stages(
        [
            ("found", "People found", len(f.leads)),
            ("reachable", "With a verified contact", len(f.reachable)),
            ("reached", "Reached out", len(reached)),
            ("replied", "Replied", len(replied & reached)),
            ("interested", "Interested", interested),
            ("meeting", "Meeting booked", meetings),
            ("won", "Client won", won),
        ]
    )
    n_reached = len(reached)
    return {
        "companies": companies,
        "people": people,
        "headline": {
            "discovered": len(f.ccs),
            "people": len(f.leads),
            "reached": n_reached,
            "replied": len(replied & reached),
            "meetings": meetings,
            "won": won,
            "reply_rate": pct(len(replied & reached), n_reached),
            "meeting_rate": pct(meetings, n_reached),
        },
        "_facts": f,
    }


def page(
    db: Session, now: datetime, *, campaign_id: str | None = None, tz: str = "Asia/Kolkata"
) -> dict[str, Any]:
    """Everything the Analytics page shows."""
    campaigns = list(db.scalars(select(Campaign).order_by(Campaign.created_at.desc())))
    chosen = next((c for c in campaigns if c.id == campaign_id), None)
    s = summary(db, chosen.id if chosen else None)
    f: _Facts = s.pop("_facts")

    # by first-message channel
    reached_by: Counter[str] = Counter(ch for _at, ch in f.first_out.values())
    replied_by: Counter[str] = Counter(f.first_out[lid][1] for lid in f.first_in if lid in f.first_out)
    channels = [
        {
            "channel": CHANNEL_WORDS.get(ch, ch.capitalize()),
            "reached": n,
            "replied": replied_by.get(ch, 0),
            "rate": pct(replied_by.get(ch, 0), n),
        }
        for ch, n in reached_by.most_common()
    ]

    # the last 8 weeks (Monday to Sunday, in the dashboard's time zone)
    zone = ZoneInfo(tz)
    today = now.astimezone(zone).date()
    this_monday = today - timedelta(days=today.weekday())
    starts = [this_monday - timedelta(weeks=k) for k in range(WEEKS - 1, -1, -1)]

    def week_of(at: datetime) -> int | None:
        d = at.astimezone(zone).date()
        idx = (d - starts[0]).days // 7
        return idx if 0 <= idx < WEEKS else None

    reached_w = [0] * WEEKS
    replied_w = [0] * WEEKS
    for at, _ch in f.first_out.values():
        if (i := week_of(at)) is not None:
            reached_w[i] += 1
    for at in f.first_in.values():
        if (i := week_of(at)) is not None:
            replied_w[i] += 1
    top = max(reached_w) or 1
    weeks = [
        {
            "label": f"{d.day} {d.strftime('%b')}",
            "reached": reached_w[i],
            "replied": replied_w[i],
            "share": reached_w[i] / top,
            "current": d == this_monday,
        }
        for i, d in enumerate(starts)
    ]

    per_campaign = []
    if chosen is None:
        for c in campaigns:
            h = summary(db, c.id)["headline"]
            per_campaign.append({"campaign": c, **h})

    from paralax.services import analytics_insights  # it imports this module

    return {
        "campaigns": campaigns,
        "campaign": chosen,
        **s,
        "channels": channels,
        "weeks": weeks,
        "weeks_total_reached": sum(reached_w),
        "per_campaign": per_campaign,
        "insights": analytics_insights.insights(db, now, f, campaign_id=chosen.id if chosen else None),
    }
