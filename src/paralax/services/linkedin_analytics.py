"""LinkedIn analytics for one send-only campaign (owner, 12 Dec 2026). Read-only.

"Car dealers: N requests sent, N accepted, then the first message, follow-ups, replies, meetings." Who writes
after an accept (a person on LinkedIn, or Paralax later) isn't decided and may differ per campaign, so every
LinkedIn chat message with the person counts, whoever sent it; each is marked "by a person" (seen in the
LinkedIn chat, typed there) or "by Paralax".

Facts per person (one row per connection request in the campaign):

* **sent**: the request's ``sent_at``. Requests imported as already sent keep their original date.
* **accepted**: the contact point's ``linkedin_connected_at`` (the acceptance poll sets it from the
  connection's own date; the chat poll when a new chat shows it).
* **withdrawn or declined**: the acceptance poll found the request neither waiting nor accepted for 48 hours.
* **first message / follow-ups**: LinkedIn messages we sent the person (not the request itself), oldest first.
  The first is the first message; every later one sent before their first reply is a follow-up.
* **replied**: their first real reply (no auto-replies, no testing-mode traffic), on any channel.
* **interested / meeting / won**: the lead's state (warm or further / meeting booked or further / won).

Every tile and funnel step is a count of rows of the people table with the same filter (``STAGES``), so the
number on a tile always equals the rows its link shows.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Lead, Message, Person
from paralax.domain import send_only as so
from paralax.services import traffic

SENT = ("sent", "delivered")
UNSENT = ("draft", "approved", "scheduled", "sending")
INTERESTED = ("warm", "meeting_booked", "proposal_sent", "won")
MEETING = ("meeting_booked", "proposal_sent", "won")
OLD_PENDING_DAYS = 21
MSG_KEY = "send_only"


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def pct(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


@dataclass
class Row:
    lead_id: str
    company: str
    person: str
    profile: str
    status: str  # to_send | sent | skipped | held | stopped
    campaign: str = ""  # the campaign's name (shown when several campaigns are counted together)
    campaign_id: str = ""
    why: str = ""  # skipped / held reason
    sent_at: datetime | None = None
    sent_before: bool = False  # imported as already sent
    accepted_at: datetime | None = None
    accepted_estimated: bool = False
    gone_at: datetime | None = None
    first_message_at: datetime | None = None
    first_message_by: str = ""  # "a person" | "Paralax"
    followups: int = 0
    messages_by_person: int = 0
    messages_by_paralax: int = 0
    replied_at: datetime | None = None
    state: str = "new"
    old_pending: bool = False
    stage: str = ""  # the furthest step, in words
    stages: set[str] = field(default_factory=set)


# filter key -> (label, predicate). Tiles and funnel steps count rows with these predicates.
STAGES: dict[str, tuple[str, Any]] = {
    "all": ("Everyone", lambda r: True),
    "to_send": ("Not sent yet", lambda r: r.status == "to_send"),
    "sent": ("Requests sent", lambda r: r.sent_at is not None),
    "waiting": ("Still waiting", lambda r: r.sent_at is not None and not r.accepted_at and not r.gone_at),
    "old_pending": (f"Waiting over {OLD_PENDING_DAYS} days", lambda r: r.old_pending),
    "accepted": ("Accepted", lambda r: r.accepted_at is not None),
    "messaged": ("First message sent", lambda r: r.first_message_at is not None),
    "followup1": ("1st follow-up sent", lambda r: r.followups >= 1),
    "followup2": ("2nd follow-up sent", lambda r: r.followups >= 2),
    "followup3": ("3 or more follow-ups", lambda r: r.followups >= 3),
    "replied": ("Replied", lambda r: r.replied_at is not None),
    "interested": ("Interested", lambda r: r.state in INTERESTED),
    "meeting": ("Meeting booked", lambda r: r.state in MEETING),
    "won": ("Won", lambda r: r.state == "won"),
    "gone": ("Withdrawn or declined", lambda r: r.gone_at is not None and r.accepted_at is None),
    "skipped": ("Skipped", lambda r: r.status == "skipped"),
    "held": ("Held (someone at the company answered)", lambda r: r.status == "held"),
}


def _stage_words(r: Row) -> str:
    for key in ("won", "meeting", "interested", "replied", "followup1", "messaged", "accepted", "gone"):
        if STAGES[key][1](r):
            return STAGES[key][0]
    if r.status == "sent":
        return "Waiting"
    return {"to_send": "Not sent yet", "skipped": "Skipped", "held": "Held", "stopped": "Stopped"}.get(
        r.status, r.status
    )


def rows_for(db: Session, campaign: Campaign, now: datetime) -> list[Row]:
    notes = list(
        db.scalars(
            select(Message)
            .join(Lead, Lead.id == Message.lead_id)
            .where(
                Lead.campaign_id == campaign.id,
                Message.channel == "linkedin",
                Message.direction == "out",
                Message.linkedin_kind == "connection_note",
            )
        )
    )
    lead_ids = {m.lead_id for m in notes}
    if not lead_ids:
        return []
    leads = {x.id: x for x in db.scalars(select(Lead).where(Lead.id.in_(lead_ids)))}
    people = {
        p.id: p
        for p in db.scalars(select(Person).where(Person.id.in_({x.person_id for x in leads.values()})))
    }
    cc_ids = {x.campaign_company_id for x in leads.values()}
    companies = {
        cc.id: co.name
        for cc, co in db.execute(
            select(CampaignCompany, Company)
            .join(Company, Company.id == CampaignCompany.company_id)
            .where(CampaignCompany.id.in_(cc_ids))
        )
    }
    cps = {
        cp.id: cp
        for cp in db.scalars(
            select(ContactPoint).where(
                ContactPoint.id.in_({m.contact_point_id for m in notes if m.contact_point_id})
            )
        )
    }
    later: dict[str, list[Message]] = defaultdict(list)
    for m in db.scalars(
        select(Message).where(
            Message.lead_id.in_(lead_ids),
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.status.in_(SENT),
            Message.linkedin_kind != "connection_note",
        )
    ):
        if m.sent_at is not None:
            later[m.lead_id].append(m)
    first_in: dict[str, datetime] = {}
    for m in traffic.real_replies(db, lead_ids):
        at = _aware(m.received_at or m.created_at)
        if at is not None and (m.lead_id not in first_in or at < first_in[m.lead_id]):
            first_in[m.lead_id] = at

    old_cut = now - timedelta(days=OLD_PENDING_DAYS)
    out: list[Row] = []
    for note in notes:
        lead = leads.get(note.lead_id)
        if lead is None:
            continue
        meta = (note.gate_results or {}).get(MSG_KEY) or {}
        meta = meta if isinstance(meta, dict) else {}
        person = people.get(lead.person_id)
        cp = cps.get(note.contact_point_id or "")
        if note.status in SENT:
            status = "sent"
        elif note.status in UNSENT:
            status = "to_send"
        elif meta.get("outcome") in ("skipped", "held"):
            status = str(meta["outcome"])
        else:
            status = "stopped"
        r = Row(
            lead_id=lead.id,
            company=companies.get(lead.campaign_company_id, ""),
            person=(person.full_name if person is not None else "") or "",
            profile=so.profile_url(cp.value_normalized) if cp is not None and cp.value_normalized else "",
            status=status,
            campaign=campaign.name,
            campaign_id=campaign.id,
            why=str(meta.get("why") or "") if status in ("skipped", "held") else "",
            state=str(lead.state),
        )
        if status == "sent":
            r.sent_at = _aware(note.sent_at)
            r.sent_before = meta.get("outcome") == "sent_before"
            if cp is not None and cp.linkedin_connected_at is not None:
                r.accepted_at = _aware(cp.linkedin_connected_at)
                r.accepted_estimated = bool(meta.get("accepted_time_estimated"))
            if meta.get("invite") == "gone" and r.accepted_at is None:
                r.gone_at = (
                    _aware(datetime.fromisoformat(str(meta["gone_at"]))) if meta.get("gone_at") else now
                )
            outs = sorted(later.get(lead.id, []), key=lambda m: _aware(m.sent_at))  # type: ignore[arg-type,return-value]
            if outs:
                r.first_message_at = _aware(outs[0].sent_at)
                r.first_message_by = (
                    "a person" if (outs[0].gate_results or {}).get("sent_by") == "person" else "Paralax"
                )
                reply = first_in.get(lead.id)
                before = [m for m in outs if reply is None or _aware(m.sent_at) < reply]  # type: ignore[operator]
                r.followups = max(0, len(before) - 1)
                r.messages_by_person = sum(
                    1 for m in outs if (m.gate_results or {}).get("sent_by") == "person"
                )
                r.messages_by_paralax = len(outs) - r.messages_by_person
            r.replied_at = first_in.get(lead.id)
            r.old_pending = (
                r.accepted_at is None and r.gone_at is None and r.sent_at is not None and r.sent_at < old_cut
            )
        r.stages = {k for k, (_label, pred) in STAGES.items() if pred(r)}
        r.stage = _stage_words(r)
        out.append(r)
    out.sort(
        key=lambda r: (r.sent_at is None, -(r.sent_at.timestamp() if r.sent_at else 0), r.company, r.person)
    )
    return out


def _count(rows: list[Row], key: str) -> int:
    pred = STAGES[key][1]
    return sum(1 for r in rows if pred(r))


def _day(t: datetime) -> date:
    return t.astimezone(so.DUBAI).date()


def view(db: Session, campaign: Campaign, now: datetime, *, stage: str = "all") -> dict[str, Any]:
    """Everything the LinkedIn analytics view shows for one campaign."""
    return _view(rows_for(db, campaign, now), campaign, stage)


def view_all(db: Session, campaigns: list[Campaign], now: datetime, *, stage: str = "all") -> dict[str, Any]:
    """The same view over several "Sending messages" campaigns counted together (owner, 12 Dec 2026)."""
    rows = [r for c in campaigns for r in rows_for(db, c, now)]
    rows.sort(
        key=lambda r: (r.sent_at is None, -(r.sent_at.timestamp() if r.sent_at else 0), r.company, r.person)
    )
    return _view(rows, None, stage)


def _view(rows: list[Row], campaign: Campaign | None, stage: str) -> dict[str, Any]:
    n = {k: _count(rows, k) for k in STAGES}
    days_to_accept = [
        (r.accepted_at - r.sent_at).total_seconds() / 86400
        for r in rows
        if r.accepted_at is not None and r.sent_at is not None and r.accepted_at >= r.sent_at
    ]
    median_days = round(statistics.median(days_to_accept), 1) if days_to_accept else None

    def step(key: str, of: str | None, of_words: str) -> dict[str, Any]:
        base = n["sent"]
        return {
            "key": key,
            "label": STAGES[key][0],
            "n": n[key],
            "rate": pct(n[key], n[of]) if of else None,
            "of_words": of_words,
            "share": (n[key] / base) if base else 0.0,
        }

    funnel = [
        step("sent", None, ""),
        step("waiting", "sent", "of requests sent"),
        step("accepted", "sent", "of requests sent"),
        step("messaged", "accepted", "of accepted"),
        step("followup1", "messaged", "of first messages"),
        step("followup2", "messaged", "of first messages"),
        step("followup3", "messaged", "of first messages"),
        step("replied", "accepted", "of accepted"),
        step("interested", "replied", "of replied"),
        step("meeting", "replied", "of replied"),
        step("won", "meeting", "of meetings"),
    ]

    # per day (Dubai): requests sent (imported ones on their own dates), accepted, first messages, replies
    per: dict[date, Counter[str]] = defaultdict(Counter)
    for r in rows:
        for key, at in (
            ("sent", r.sent_at),
            ("accepted", r.accepted_at),
            ("messaged", r.first_message_at),
            ("replied", r.replied_at),
        ):
            if at is not None:
                per[_day(at)][key] += 1
    top = max([c["sent"] for c in per.values()] + [1])
    days = [
        {
            "date": d,
            "label": f"{d:%a} {d.day} {d:%b}",
            "sent": c["sent"],
            "accepted": c["accepted"],
            "messaged": c["messaged"],
            "replied": c["replied"],
            "share": c["sent"] / top,
            "accepted_share": c["accepted"] / top,
        }
        for d, c in sorted(per.items(), reverse=True)
    ]

    skipped_why = Counter(
        so.plain(r.why) if r.why else "no reason recorded" for r in rows if r.status == "skipped"
    )
    stage = stage if stage in STAGES else "all"
    shown = [r for r in rows if STAGES[stage][1](r)]
    return {
        "campaign": campaign,
        "n": n,
        "tiles": {
            "sent": n["sent"],
            "accepted": n["accepted"],
            "accept_rate": pct(n["accepted"], n["sent"]),
            "median_days": median_days,
            "messaged": n["messaged"],
            "replied": n["replied"],
            "reply_rate": pct(n["replied"], n["accepted"]),
            "meeting": n["meeting"],
            "won": n["won"],
        },
        "funnel": funnel,
        "side": [
            {"key": k, "label": STAGES[k][0], "n": n[k]}
            for k in ("to_send", "old_pending", "gone", "skipped", "held")
        ],
        "skipped_why": skipped_why.most_common(),
        "days": days,
        "stage": stage,
        "stage_label": STAGES[stage][0],
        "filters": [{"key": k, "label": v[0], "n": n[k]} for k, v in STAGES.items()],
        "people": shown,
        "imported": sum(1 for r in rows if r.sent_before),
    }
