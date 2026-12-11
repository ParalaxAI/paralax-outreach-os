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
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Lead, Message, Person
from paralax.db.models.campaigns import ARCHIVED, listed_campaigns
from paralax.domain.send_only import is_send_only
from paralax.services import traffic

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
    first_in: dict[str, datetime]  # lead id -> first reply at (real replies: no auto-replies, no tests)
    reachable: set[str]  # lead ids with a verified contact
    bounced: dict[str, str] = field(default_factory=dict)  # lead id -> channel; bounced and never delivered
    opted_out: set[str] = field(default_factory=set)  # lead ids who asked to stop or unsubscribed
    # LinkedIn connection requests (owner, 12 Dec 2026): lead ids whose request was sent / was accepted
    invited: set[str] = field(default_factory=set)
    accepted: set[str] = field(default_factory=set)


def _facts(db: Session, campaign_id: str | None, exclude: set[str] | None = None) -> _Facts:
    q_cc = select(CampaignCompany)
    q_lead = select(Lead)
    if campaign_id:
        q_cc = q_cc.where(CampaignCompany.campaign_id == campaign_id)
        q_lead = q_lead.where(Lead.campaign_id == campaign_id)
    else:  # all campaigns: archived ones (test runs, abandoned campaigns) are left out of the totals
        archived = select(Campaign.id).where(Campaign.status == ARCHIVED)
        q_cc = q_cc.where(CampaignCompany.campaign_id.notin_(archived))
        q_lead = q_lead.where(Lead.campaign_id.notin_(archived))
        if exclude:  # e.g. "Sending messages" campaigns, which have their own view (owner, 12 Dec 2026)
            q_cc = q_cc.where(CampaignCompany.campaign_id.notin_(exclude))
            q_lead = q_lead.where(Lead.campaign_id.notin_(exclude))
    ccs = list(db.scalars(q_cc))
    leads = list(db.scalars(q_lead))
    lead_ids = {lead.id for lead in leads}

    first_out: dict[str, tuple[datetime, str]] = {}
    first_in: dict[str, datetime] = {}
    bounced: dict[str, str] = {}
    opted_out: set[str] = set()
    invited: set[str] = set()
    accepted: set[str] = set()
    if lead_ids:
        test_ids = traffic.test_message_ids(db)  # testing-mode sends to the owner are not outreach
        for mid, lead_id, channel, status, sent_at, created in db.execute(
            select(
                Message.id,
                Message.lead_id,
                Message.channel,
                Message.status,
                Message.sent_at,
                Message.created_at,
            ).where(
                Message.direction == "out",
                Message.status.in_((*SENT, "bounced")),
                Message.lead_id.in_(lead_ids),
            )
        ):
            if mid in test_ids:
                continue
            if status == "bounced":
                bounced.setdefault(lead_id, channel)
                continue
            at = sent_at or created
            if lead_id not in first_out or at < first_out[lead_id][0]:
                first_out[lead_id] = (at, channel)
        for m in traffic.real_replies(db, lead_ids):
            at = m.received_at or m.created_at
            if m.lead_id not in first_in or at < first_in[m.lead_id]:
                first_in[m.lead_id] = at
        bounced = {lid: ch for lid, ch in bounced.items() if lid not in first_out}
        opted_out = traffic.opted_out_leads(db, lead_ids)
        for lead_id, connected_at in db.execute(
            select(Message.lead_id, ContactPoint.linkedin_connected_at)
            .join(ContactPoint, ContactPoint.id == Message.contact_point_id)
            .where(
                Message.lead_id.in_(lead_ids),
                Message.direction == "out",
                Message.channel == "linkedin",
                Message.linkedin_kind == "connection_note",
                Message.status.in_(SENT),
            )
        ):
            invited.add(lead_id)
            if connected_at is not None:
                accepted.add(lead_id)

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
    return _Facts(ccs, leads, first_out, first_in, reachable, bounced, opted_out, invited, accepted)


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


def summary(db: Session, campaign_id: str | None = None, exclude: set[str] | None = None) -> dict[str, Any]:
    """Both funnels and the headline rates."""
    f = _facts(db, campaign_id, exclude)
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
    people_rows = [
        ("found", "People found", len(f.leads)),
        ("reachable", "With a verified contact", len(f.reachable)),
        ("reached", "Reached out", len(reached)),
    ]
    if f.invited & reached:
        # LinkedIn connection requests (owner, 12 Dec 2026): how many of them were accepted
        people_rows.append(("accepted", "Accepted (LinkedIn requests)", len(f.accepted & reached)))
    people = _stages(
        [
            *people_rows,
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
            "bounced": len(f.bounced),
            "bounce_rate": pct(len(f.bounced), n_reached + len(f.bounced)),
            "opted_out": len(f.opted_out & reached),
        },
        "_facts": f,
    }


# The headline tiles that open a list. Each list is built from the same facts as its tile, so the row count
# always equals the number on the tile.
LISTS: dict[str, tuple[str, str]] = {
    "companies": ("Companies discovered", "Every company found, and the furthest step anyone there reached."),
    "reached": ("People reached out to", "Everyone whose first message was sent or delivered, newest first."),
    "meetings": ("Meetings booked", "Everyone who booked a meeting, or went on to a proposal or a win."),
}
_STEP_WORDS = ["Discovered", "Qualified", "Approved target", "Reached out", "Replied", "Meeting booked"]


def drilldown(db: Session, show: str, campaign_id: str | None = None) -> dict[str, Any] | None:
    """The rows behind one headline tile (``LISTS``); None for an unknown list."""
    if show not in LISTS:
        return None
    campaigns = list(db.scalars(listed_campaigns().order_by(Campaign.created_at.desc())))
    chosen = next((c for c in campaigns if c.id == campaign_id), None)
    f = _facts(db, chosen.id if chosen else None)
    camp_of = {c.id: c for c in campaigns}
    cc_of = {cc.id: cc for cc in f.ccs}
    company_ids = {cc.company_id for cc in f.ccs}
    companies: dict[str, Company] = {}
    if company_ids:
        companies = {c.id: c for c in db.scalars(select(Company).where(Company.id.in_(company_ids)))}
    title, blurb = LISTS[show]
    out: dict[str, Any] = {
        "show": show,
        "title": title,
        "blurb": blurb,
        "lists": LISTS,
        "campaigns": campaigns,
        "campaign": chosen,
    }

    if show == "companies":
        from paralax.services.analytics_insights import industry_names  # it imports this module

        industry_of = industry_names(db, f.ccs)
        by_cc: dict[str, list[Lead]] = defaultdict(list)
        for lead in f.leads:
            by_cc[lead.campaign_company_id].append(lead)
        rows = []
        for cc in f.ccs:
            leads = by_cc.get(cc.id, [])
            reached = sum(1 for x in leads if x.id in f.first_out)
            replied = sum(1 for x in leads if x.id in f.first_in and x.id in f.first_out)
            met = any(x.state in MEETING for x in leads)
            step = 0
            for i, hit in enumerate(
                (cc.priority in (1, 2), cc.in_approved_target_list, reached > 0, replied > 0, met), start=1
            ):
                if hit:
                    step = i
            company = companies.get(cc.company_id)
            rows.append(
                {
                    "cc": cc,
                    "company": company,
                    "campaign": camp_of.get(cc.campaign_id),
                    "industry": industry_of.get(cc.id, ""),
                    "people": len(leads),
                    "reached": reached,
                    "step": step,
                    "step_label": _STEP_WORDS[step],
                }
            )
        rows.sort(
            key=lambda r: (
                -r["step"],
                r["cc"].priority or 9,
                (r["company"].name if r["company"] else "").lower(),
            )
        )
        out["rows"] = rows
        return out

    if show == "reached":
        picked = [lead for lead in f.leads if lead.id in f.first_out]
    else:
        picked = [lead for lead in f.leads if lead.state in MEETING]
    person_ids = {lead.person_id for lead in picked}
    people: dict[str, Person] = {}
    if person_ids:
        people = {p.id: p for p in db.scalars(select(Person).where(Person.id.in_(person_ids)))}
    rows = []
    for lead in picked:
        cc = cc_of.get(lead.campaign_company_id)
        first = f.first_out.get(lead.id)
        rows.append(
            {
                "lead": lead,
                "person": people.get(lead.person_id),
                "company": companies.get(cc.company_id) if cc else None,
                "campaign": camp_of.get(lead.campaign_id),
                "first_at": first[0] if first else None,
                "channel": CHANNEL_WORDS.get(first[1], first[1].capitalize()) if first else "",
                "replied_at": f.first_in.get(lead.id) if first else None,
            }
        )
    if show == "reached":
        rows.sort(key=lambda r: r["first_at"], reverse=True)
    else:
        rows.sort(key=lambda r: r["lead"].state_changed_at or r["lead"].updated_at, reverse=True)
    out["rows"] = rows
    return out


def campaigns_by_kind(db: Session) -> tuple[list[Campaign], list[Campaign]]:
    """(full campaigns, "Sending messages" campaigns), newest first, archived ones left out. The Analytics
    page shows the two kinds apart (owner, 12 Dec 2026)."""
    every = list(db.scalars(listed_campaigns().order_by(Campaign.created_at.desc())))
    return [c for c in every if not is_send_only(c)], [c for c in every if is_send_only(c)]


def page(
    db: Session, now: datetime, *, campaign_id: str | None = None, tz: str = "Asia/Kolkata"
) -> dict[str, Any]:
    """Everything the Analytics page shows for full campaigns. "Sending messages" campaigns have their own
    view on the same page (``linkedin_analytics``) and are left out of these totals (owner, 12 Dec 2026)."""
    campaigns, send_only = campaigns_by_kind(db)
    send_only_ids = {c.id for c in send_only}
    chosen = next((c for c in campaigns if c.id == campaign_id), None)
    s = summary(db, chosen.id if chosen else None, exclude=send_only_ids)
    f: _Facts = s.pop("_facts")

    # by first-message channel
    reached_by: Counter[str] = Counter(ch for _at, ch in f.first_out.values())
    replied_by: Counter[str] = Counter(f.first_out[lid][1] for lid in f.first_in if lid in f.first_out)
    bounced_by: Counter[str] = Counter(f.bounced.values())
    opted_by: Counter[str] = Counter(f.first_out[lid][1] for lid in f.opted_out if lid in f.first_out)
    channels = [
        {
            "channel": CHANNEL_WORDS.get(ch, ch.capitalize()),
            "reached": reached_by.get(ch, 0),
            "replied": replied_by.get(ch, 0),
            "rate": pct(replied_by.get(ch, 0), reached_by.get(ch, 0)),
            "bounced": bounced_by.get(ch, 0),
            "opted_out": opted_by.get(ch, 0),
        }
        for ch in sorted(set(reached_by) | set(bounced_by), key=lambda c: -reached_by.get(c, 0))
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
