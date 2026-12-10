"""``paralax linkedin-rehearsal``: three simulated LinkedIn working days on a FAKE LinkedIn.

Nothing leaves the machine.

Owner, 2 Dec 2026: see how connection requests and messages go out, what they say, and that every LinkedIn
guardrail holds, before the founder's permanent account sends anything real.

Always a scratch database and a fake LinkedIn account (it never touches the real database or Unipile).
The real code runs: Gate 3 sample approval, the send planner, ``message.send`` with all nine send gates,
the last-second recheck and the send-once outbox. Only the clock is simulated and LinkedIn is the in-memory
fake.

- **Monday:** 30 connection requests are approved. The planner spreads them over the day; 25 go out (the daily
  cap) and the rest roll to Tuesday. One request was written with a pitch and a link: the gates stop it.
- **Overnight:** 6 people accept.
- **Tuesday:** the 6 get one message each, the 4 leftover requests go out, and a message to someone who has
  NOT accepted is blocked.
- **Wednesday:** a second message to someone who hasn't replied is blocked (no chasing). Then LinkedIn returns
  a warning on a send: the account pauses at once, an alert is raised, and nothing else goes out.
- **Testing mode:** with the go-live hold on (today's real setting), a LinkedIn send and a profile read are
  both refused.
"""

from __future__ import annotations

import random
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from paralax.core.clock import FrozenClock

DUBAI = ZoneInfo("Asia/Dubai")
DEFAULT_START = datetime(2026, 11, 16, 5, 0, tzinfo=UTC)  # Monday 16 Nov 2026, 09:00 Dubai
TICK = timedelta(minutes=15)
ACCOUNT_REF = "fake-linkedin-rehearsal"
CAMPAIGN_NAME = "UAE clinics: LinkedIn rehearsal"
KINDS = ["message.send"]

# (clinic, person, title, measured first reply in minutes). Invented names: no real clinic or person.
_PEOPLE = [
    ("Marina Smile Dental", "Leila Haddad", "Owner and Lead Dentist"),
    ("Creekside Skin Clinic", "Omar Saleh", "Managing Director"),
    ("Palm Family Clinic", "Sara Nasser", "Clinic Director"),
    ("Jumeirah Physio Centre", "Daniel Brooks", "Founder"),
    ("Al Waha Eye Care", "Huda Rahman", "Medical Director"),
    ("Corniche Dental Studio", "Karim Aziz", "Owner"),
    ("Saffron Wellness Clinic", "Mira Khoury", "General Manager"),
    ("Harbour Kids Clinic", "Yusuf Amin", "Co-founder"),
    ("Desert Rose Aesthetics", "Nadia Farouk", "Clinic Owner"),
    ("Skyline Orthopaedics", "Ravi Menon", "Practice Manager"),
    ("Pearl Hearing Centre", "Lina Shams", "Director"),
    ("Meydan Medical Centre", "Tariq Bakr", "CEO"),
    ("Lagoon Fertility Clinic", "Rana Issa", "Operations Director"),
    ("Sandstone Dermatology", "Faris Hadi", "Owner"),
    ("Crescent Dental Care", "Aisha Karam", "Lead Dentist"),
    ("Oasis Speech Therapy", "Maya Daher", "Founder"),
    ("Majlis Health Clinic", "Samir Qasim", "Managing Partner"),
    ("Coral Bay Dental", "Dina Saab", "Practice Owner"),
    ("Falcon Sports Clinic", "Adam Shaw", "Clinic Director"),
    ("Barakah Women's Health", "Noor Jaber", "Medical Director"),
    # ten more (owner, 10 Dec 2026, D1: 25 requests a day): Monday must still go past the daily cap
    ("Garden City Clinic", "Hala Mansour", "Clinic Manager"),
    ("Seaview Dental House", "Jad Khalil", "Owner"),
    ("Mirdif Family Practice", "Salma Yousef", "Medical Director"),
    ("Silver Sand Optics", "Ziad Haddad", "Founder"),
    ("Old Town Physio", "Reem Nassar", "Lead Physiotherapist"),
    ("Arabian Ranches Dental", "Hadi Sabbagh", "Practice Owner"),
    ("Zabeel Skin Studio", "Layal Ghanem", "Clinic Owner"),
    ("Bluewater Hearing", "Nabil Fares", "Director"),
    ("Deira Smile Clinic", "Yara Hamdan", "General Manager"),
    ("Springs Kids Dental", "Rami Fakhoury", "Co-founder"),
]
BAD_NOTE_INDEX = 1  # Omar's note was written with a pitch and a link: the gates must stop it
ACCEPTS = (0, 2, 3, 5, 7, 9)  # who accepts overnight (all from Monday's sent requests)
NOT_ACCEPTED_INDEX = 4  # Huda never accepted: a message to her must be blocked
CHASE_INDEX = 0  # Leila accepted but hasn't replied: a second message must be blocked


def note_body(first: str, company: str) -> str:
    return (
        f"Hi {first}, Harman from Paralax. We timed how fast Dubai clinics answer new patients on WhatsApp, "
        f"{company} included. Open to connecting?"
    )


def bad_note_body(first: str, company: str) -> str:
    return (
        f"Hi {first}, Harman from Paralax. We help clinics like {company} answer every WhatsApp in under "
        "2 minutes. Book a demo here: https://paralax.example/demo?"
    )


def message_body(first: str, company: str, minutes: int) -> str:
    return (
        f"Thanks for connecting, {first}, Harman from Paralax here. As mentioned, we timed how Dubai clinics "
        f"answer a new patient on WhatsApp. {company}'s first reply took {minutes} minutes. Want to see how "
        "that compares with nearby clinics?"
    )


def chase_body(first: str) -> str:
    return (
        f"Hi {first}, Harman from Paralax again. Did my note above reach you? Happy to send the comparison."
    )


@dataclass
class Scenario:
    campaign_id: str
    owner_id: str
    account_id: str
    leads: list[dict[str, Any]] = field(default_factory=list)  # index -> ids and names


def seed_scenario(session: Session, clock: FrozenClock) -> Scenario:
    from paralax.db.models import (
        AccountPool,
        Brief,
        Campaign,
        CampaignCompany,
        Company,
        ContactPoint,
        Finding,
        Lead,
        Person,
        SendingAccount,
        User,
    )
    from paralax.orchestrator.linkedin_budget import WARMUP_KEY

    now = clock.now()
    s = session
    owner = User(
        name="Rehearsal owner",
        email="owner@rehearsal.local",
        password_hash="!no-login",  # noqa: S106 - not a hash: nobody can log in, role="admin"
    )
    s.add(owner)
    camp = Campaign(
        name=CAMPAIGN_NAME,
        status="active",
        timezone="Asia/Dubai",
        target_countries=["AE"],
        lawful_basis="legitimate interest (B2B, decision makers on their business profiles)",
    )
    s.add(camp)
    s.flush()
    brief = Brief(
        campaign_id=camp.id,
        version=1,
        direction="Clinics lose new patients because WhatsApp enquiries wait hours for a reply",
        offer="AI front desk that answers patient WhatsApp messages in under 2 minutes",
        geography="UAE",
        goal_number=10,
        goal_metric="meetings",
        limits={"channels_allowed": ["linkedin"], "languages": ["en"]},
        sender_name="Harman",
        sender_company="Paralax",
        approved_at=now - timedelta(days=2),
    )
    s.add(brief)
    s.flush()
    camp.approved_brief_id = brief.id

    pool = AccountPool(channel="linkedin", name="Paralax LinkedIn", status="active")
    s.add(pool)
    s.flush()
    acc = SendingAccount(
        pool_id=pool.id,
        channel="linkedin",
        provider="fake",
        address="harman-rehearsal",
        display_name="Harman (rehearsal copy, fake LinkedIn)",
        provider_account_ref=ACCOUNT_REF,
        status="active",
        current_daily_volume=60,
        default_daily_volume=60,
        timezone="Asia/Dubai",
        # past its warm-up, so the rehearsal shows the full caps; the warm-up itself is listed in the report
        health={WARMUP_KEY: (now - timedelta(days=30)).isoformat()},
    )
    s.add(acc)
    s.flush()
    sc = Scenario(camp.id, owner.id, acc.id)
    for i, (company, full_name, title) in enumerate(_PEOPLE):
        co = Company(
            name=company,
            normalized_domain=f"{company.lower().replace(' ', '').replace(chr(39), '')}.example",
            city="Dubai",
            country="AE",
        )
        s.add(co)
        s.flush()
        cc = CampaignCompany(
            campaign_id=camp.id,
            company_id=co.id,
            priority=1 + i % 3,
            in_approved_target_list=True,
            status="qualified",
        )
        slug = full_name.lower().replace(" ", "-")
        person = Person(
            company_id=co.id,
            full_name=full_name,
            title=title,
            profile_url=f"https://www.linkedin.com/in/{slug}-rehearsal",
        )
        s.add_all([cc, person])
        s.flush()
        lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id, state="new", wave=1)
        cp = ContactPoint(
            person_id=person.id,
            company_id=co.id,
            channel="linkedin",
            value_normalized=person.profile_url,
            source=person.profile_url,
            verification="verified",
            verified_at=now - timedelta(days=1),
            verifier="fake",
            provider_ref=f"ACoFAKE{i:04d}",
        )
        s.add_all([lead, cp])
        s.flush()
        minutes = 45 + (i * 37) % 300
        finding = Finding(
            campaign_id=camp.id,
            company_id=co.id,
            kind="measured",
            method="mystery_shop",
            metric_key="whatsapp_first_reply_minutes",
            value_num=minutes,
            unit="minutes",
            text=f"First reply to a new-patient WhatsApp took {minutes} minutes",
            observed_at=now - timedelta(days=3),
            stale_after=now + timedelta(days=60),
            captured_by="proxy_researcher",
        )
        s.add(finding)
        s.flush()
        sc.leads.append(
            {
                "lead_id": lead.id,
                "cp_id": cp.id,
                "finding_id": finding.id,
                "company": company,
                "name": full_name,
                "first": full_name.split()[0],
                "minutes": minutes,
            }
        )
    s.flush()
    return sc


def add_message(
    session: Session, sc: Scenario, i: int, *, kind: str, body: str, batch_id: str, step: int = 0
) -> str:
    """One LinkedIn message as the Copywriter stores it (kind on the row, claims cite findings)."""
    from paralax.db.models import Message, MessageClaim

    info = sc.leads[i]
    msg = Message(
        lead_id=info["lead_id"],
        sequence_step=step,
        channel="linkedin",
        direction="out",
        contact_point_id=info["cp_id"],
        body=body,
        language="en",
        batch_id=batch_id,
        variant_id="v1",
        is_first_touch=step == 0,
        linkedin_kind=kind,
        status="checked",
    )
    session.add(msg)
    session.flush()
    note_claim = "Dubai clinics answer new patients on WhatsApp"
    if (kind == "message" and str(info["minutes"]) in body) or (
        kind == "connection_note" and note_claim in body
    ):
        session.add(
            MessageClaim(
                message_id=msg.id,
                claim_text=(
                    f"{info['company']}'s first reply took {info['minutes']} minutes"
                    if kind == "message"
                    else f"We timed how fast {note_claim}, {info['company']} included"
                ),
                about="prospect",
                finding_id=info["finding_id"],
            )
        )
    if "under 2 minutes" in body:
        session.add(MessageClaim(message_id=msg.id, claim_text="under 2 minutes", about="offer"))
    session.flush()
    return msg.id


def new_batch(session: Session, sc: Scenario, clock: FrozenClock) -> str:
    from paralax.db.models import MessageBatch

    b = MessageBatch(
        campaign_id=sc.campaign_id,
        channel="linkedin",
        planned_for=clock.now().date().isoformat(),
        status="drafting",
    )
    session.add(b)
    session.flush()
    return b.id


def release(session: Session, sc: Scenario, batch_id: str, clock: FrozenClock) -> None:
    """The real Gate 3 path: park one send job per message on the sample approval, then approve it."""
    from paralax.db.models import CampaignCompany, Lead, Message, MessageBatch, User
    from paralax.orchestrator.queue import enqueue, set_waiting
    from paralax.services.batches import request_sample_approval
    from paralax.services.campaigns import decide_approval

    batch = session.get_one(MessageBatch, batch_id)
    approval = request_sample_approval(session, batch, requested_by="rehearsal", clock=clock)
    for m in session.scalars(select(Message).where(Message.batch_id == batch.id)):
        lead = session.get_one(Lead, m.lead_id)
        cc = session.get_one(CampaignCompany, lead.campaign_company_id)
        job = enqueue(
            session,
            kind="message.send",
            payload={"message_id": m.id},
            idempotency_key=f"message.send:{m.id}",
            lead_id=lead.id,
            campaign_id=lead.campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
        set_waiting(session, job, f"approval:{approval.id}")
    session.flush()
    owner = session.get_one(User, sc.owner_id)
    decide_approval(session, approval.id, user=owner, decision="approved", notes="rehearsal", clock=clock)
    session.flush()


def _next_job_time(factory: sessionmaker[Session], after: datetime) -> datetime | None:
    from paralax.db.models import Job

    with factory() as s:
        t = s.scalar(
            select(Job.run_after)
            .where(Job.status == "queued", Job.kind.in_(KINDS), Job.run_after > after)
            .order_by(Job.run_after)
            .limit(1)
        )
    if t is None:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)


def play(
    factory: sessionmaker[Session],
    clock: FrozenClock,
    provider: Any,
    *,
    until: datetime,
    rng: random.Random,
    on_send: Any = None,
) -> None:
    """Run the scheduler's planner every 15 minutes and the worker for every due send, until ``until``."""
    import paralax.orchestrator.sends  # noqa: F401 - registers message.send
    from paralax.orchestrator.send_planner import plan_sends
    from paralax.orchestrator.worker import Worker

    worker = Worker(factory, worker_id="linkedin-rehearsal", clock=clock, kinds=KINDS)
    next_tick = clock.now()
    for _ in range(5000):
        now = clock.now()
        if now >= until:
            break
        if now >= next_tick:
            with factory() as s:
                plan_sends(s, clock, rng=rng)
                s.commit()
            next_tick = now + TICK
        provider.now = max(provider.now, now)
        while True:
            if on_send is not None:
                on_send()
            if not worker.run_once():
                break
        nxt = [t for t in (next_tick, _next_job_time(factory, now)) if t is not None and t > now]
        clock.set(min([*nxt, until]))


def _dubai(day: datetime, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return day.astimezone(DUBAI).replace(hour=h, minute=m, second=0, microsecond=0).astimezone(UTC)


# ------------------------------------------------------------------------------------------ report


def _aware(t: datetime | None) -> datetime | None:
    if t is None:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)


def _gap(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


def _who(sc: Scenario, lead_id: str) -> str:
    info = next(x for x in sc.leads if x["lead_id"] == lead_id)
    return f"{info['name']} ({info['company']})"


def day_section(
    session: Session, sc: Scenario, title: str, start: datetime, end: datetime, held: int = 0
) -> list[str]:
    from paralax.db.models import Event, Message

    out = [title]
    sent = [
        m
        for m in session.scalars(
            select(Message)
            .where(Message.channel == "linkedin", Message.direction == "out")
            .order_by(Message.sent_at)
        )
        if m.status in ("sent", "delivered") and start <= (_aware(m.sent_at) or start - timedelta(1)) < end
    ]
    invites = [m for m in sent if m.linkedin_kind == "connection_note"]
    msgs = [m for m in sent if m.linkedin_kind == "message"]
    out.append(f"  Sent: {len(invites)} connection request(s), {len(msgs)} message(s).")
    prev: dict[str, datetime] = {}
    gaps: dict[str, list[float]] = {"connection request": [], "message": []}
    for m in sent:
        at = _aware(m.sent_at)
        assert at is not None
        label = "connection request" if m.linkedin_kind == "connection_note" else "message"
        gap = ""
        if label in prev:
            g = (at - prev[label]).total_seconds()
            gaps[label].append(g)
            gap = f"   ({_gap(g)} after the previous {label})"
        prev[label] = at
        out.append(f"    {at.astimezone(DUBAI):%H:%M:%S}  {label:<18} -> {_who(sc, m.lead_id)}{gap}")
    for label, gs in gaps.items():
        if gs:
            out.append(f"  Gaps between {label}s: shortest {_gap(min(gs))}, longest {_gap(max(gs))}.")
    if sent:
        first, last = _aware(sent[0].sent_at), _aware(sent[-1].sent_at)
        out.append(
            f"  First send {first.astimezone(DUBAI):%H:%M}, last {last.astimezone(DUBAI):%H:%M} Dubai."
        )  # type: ignore[union-attr]
    blocks = [
        e
        for e in session.scalars(
            select(Event).where(Event.type == "gate.blocked").order_by(Event.occurred_at)
        )
        if start <= (_aware(e.occurred_at) or start) < end
    ]
    seen: set[str] = set()
    for e in blocks:
        m = session.get(Message, e.entity_id)
        if m is None or m.channel != "linkedin" or m.id in seen:
            continue
        seen.add(m.id)
        reasons = sorted(
            {
                f"{x.get('gate')}: {x.get('reason')}"
                for x in session.scalars(
                    select(Event.payload).where(Event.type == "gate.blocked", Event.entity_id == m.id)
                )
                for x in [x]
            }
        )
        out.append(f"  BLOCKED {_who(sc, m.lead_id)}: " + "; ".join(reasons))
    if held:
        out.append(f"  Held for the next working day (over today's cap, not dropped): {held}.")
    out.append("")
    return out


def held_now(factory: sessionmaker[Session]) -> int:
    """LinkedIn messages approved but not yet sent (waiting for the next day, or for a resume)."""
    from paralax.db.models import Message

    with factory() as s:
        return len(
            list(
                s.scalars(
                    select(Message.id).where(
                        Message.channel == "linkedin", Message.status.in_(("approved", "scheduled"))
                    )
                )
            )
        )


def wording_section(session: Session, sc: Scenario) -> list[str]:
    from paralax.db.models import Message

    out = ["What the person sees"]
    for kind, label in (
        ("connection_note", "Connection request note"),
        ("message", "Message after they accept"),
    ):
        m = session.scalars(
            select(Message)
            .where(Message.linkedin_kind == kind, Message.status.in_(("sent", "delivered")))
            .order_by(Message.sent_at)
        ).first()
        if m is None:
            continue
        out.append(f"  {label} ({len(m.body)} characters), to {_who(sc, m.lead_id)}:")
        out += [f"    | {line}" for line in m.body.splitlines()]
    out.append("  (Real wording comes from the Copywriter per person; these follow its approved examples.)")
    out.append("")
    return out


def warmup_section() -> list[str]:
    from paralax.orchestrator.linkedin_budget import WARMUP_STEPS

    out = ["Warm-up for a newly connected account (most LinkedIn actions a day, everything counted)"]
    start = 1
    for until_day, cap in WARMUP_STEPS:
        out.append(f"  Days {start}-{until_day}: {cap}")
        start = until_day + 1
    out.append(f"  From day {start}: the account's own volume (60), still never more than 15 requests a day.")
    out.append("")
    return out


# ------------------------------------------------------------------------------------------ entry point


def run(*, seed: int = 11, start: datetime | None = None) -> str:
    from paralax.adapters.impl.chat_fake import FakeChatProvider
    from paralax.db.base import Base
    from paralax.db.models import Alert, ContactPoint, KillSwitch, SendingAccount
    from paralax.db.session import make_engine
    from paralax.orchestrator import chat_sends
    from paralax.orchestrator.errors import ChannelProblem

    tmp = Path(tempfile.mkdtemp(prefix="paralax-li-rehearsal-"))
    database_url = f"sqlite:///{(tmp / 'rehearsal.db').as_posix()}"
    engine = make_engine(database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monday = start or DEFAULT_START
    clock = FrozenClock(_dubai(monday, "08:45"))
    provider = FakeChatProvider(channel="linkedin", now=clock.now())
    provider.add_account(ACCOUNT_REF)
    previous = chat_sends._CHAT_SENDERS.get(("fake", "linkedin"))
    chat_sends.register_chat_sender("fake", "linkedin", provider)
    rng = random.Random(seed)  # noqa: S311 - send-gap jitter, not security
    lines: list[str] = []
    w = lines.extend
    try:
        # ---------------------------------------------------------------- Monday: 30 connection requests
        with factory() as s:
            sc = seed_scenario(s, clock)
            b1 = new_batch(s, sc, clock)
            for i, info in enumerate(sc.leads):
                body = (bad_note_body if i == BAD_NOTE_INDEX else note_body)(info["first"], info["company"])
                add_message(s, sc, i, kind="connection_note", body=body, batch_id=b1)
            release(s, sc, b1, clock)
            s.commit()
        mon_end = _dubai(monday, "18:30")
        play(factory, clock, provider, until=mon_end, rng=rng)
        mon_held = held_now(factory)
        mon = (_dubai(monday, "00:00"), mon_end)

        # ---------------------------------------------------------------- overnight: 6 accept
        tuesday = monday + timedelta(days=1)
        clock.set(_dubai(tuesday, "07:30"))
        accepted: list[str] = []
        with factory() as s:
            acc = s.get_one(SendingAccount, sc.account_id)
            for i in ACCEPTS:
                cp = s.get_one(ContactPoint, sc.leads[i]["cp_id"])
                chat_sends.mark_linkedin_connected(s, cp, acc, clock=clock, queue_followup=False)
                accepted.append(sc.leads[i]["name"])
            b2 = new_batch(s, sc, clock)
            for i in ACCEPTS:
                info = sc.leads[i]
                add_message(
                    s,
                    sc,
                    i,
                    kind="message",
                    body=message_body(info["first"], info["company"], info["minutes"]),
                    batch_id=b2,
                )
            info = sc.leads[NOT_ACCEPTED_INDEX]
            add_message(
                s,
                sc,
                NOT_ACCEPTED_INDEX,
                kind="message",
                body=message_body(info["first"], info["company"], info["minutes"]),
                batch_id=b2,
            )
            release(s, sc, b2, clock)
            s.commit()
        tue_end = _dubai(tuesday, "18:30")
        play(factory, clock, provider, until=tue_end, rng=rng)
        tue_held = held_now(factory)
        tue = (_dubai(tuesday, "00:00"), tue_end)

        # ---------------------------------------------------------------- Wednesday: chasing + a warning
        wednesday = monday + timedelta(days=2)
        clock.set(_dubai(wednesday, "08:30"))
        with factory() as s:
            b3 = new_batch(s, sc, clock)
            add_message(
                s,
                sc,
                CHASE_INDEX,
                kind="message",
                body=chase_body(sc.leads[CHASE_INDEX]["first"]),
                batch_id=b3,
                step=1,
            )
            release(s, sc, b3, clock)
            s.commit()
        extra: list[str] = []
        with factory() as s:
            # three new people get a request on Wednesday; LinkedIn answers the second with a warning
            from paralax.db.models import CampaignCompany, Company, Finding, Lead, Person

            b4 = new_batch(s, sc, clock)
            for j, (company, full_name) in enumerate(
                (
                    ("Marina Hearing Hub", "Zaid Rashed"),
                    ("Gulf Line Physio", "Hana Mourad"),
                    ("Dune Dental Lab", "Fadi Nour"),
                )
            ):
                co = Company(
                    name=company,
                    normalized_domain=f"{company.lower().replace(' ', '')}.example",
                    city="Dubai",
                    country="AE",
                )
                s.add(co)
                s.flush()
                cc = CampaignCompany(
                    campaign_id=sc.campaign_id,
                    company_id=co.id,
                    priority=1,
                    in_approved_target_list=True,
                    status="qualified",
                )
                url = f"https://www.linkedin.com/in/{full_name.lower().replace(' ', '-')}-rehearsal"
                person = Person(company_id=co.id, full_name=full_name, title="Owner", profile_url=url)
                s.add_all([cc, person])
                s.flush()
                lead = Lead(
                    campaign_id=sc.campaign_id, person_id=person.id, campaign_company_id=cc.id, state="new"
                )
                cp = ContactPoint(
                    person_id=person.id,
                    company_id=co.id,
                    channel="linkedin",
                    value_normalized=url,
                    source=url,
                    verification="verified",
                    verified_at=clock.now(),
                    verifier="fake",
                    provider_ref=f"ACoFAKEW{j}",
                )
                f = Finding(
                    campaign_id=sc.campaign_id,
                    company_id=co.id,
                    kind="measured",
                    method="mystery_shop",
                    metric_key="whatsapp_first_reply_minutes",
                    value_num=120,
                    unit="minutes",
                    text="First reply took 120 minutes",
                    observed_at=clock.now() - timedelta(days=3),
                    stale_after=clock.now() + timedelta(days=60),
                    captured_by="proxy_researcher",
                )
                s.add_all([lead, cp, f])
                s.flush()
                sc.leads.append(
                    {
                        "lead_id": lead.id,
                        "cp_id": cp.id,
                        "finding_id": f.id,
                        "company": company,
                        "name": full_name,
                        "first": full_name.split()[0],
                        "minutes": 120,
                    }
                )
                idx = len(sc.leads) - 1
                extra.append(full_name)
                add_message(
                    s,
                    sc,
                    idx,
                    kind="connection_note",
                    body=note_body(full_name.split()[0], company),
                    batch_id=b4,
                )
            release(s, sc, b4, clock)
            s.commit()

        sent_before = {"n": len(provider.invitations)}
        warned: dict[str, Any] = {"at": None}

        def warn_on_second() -> None:
            # the second of Wednesday's requests: LinkedIn answers with a warning (429 / restriction)
            if warned["at"] is None and len(provider.invitations) >= sent_before["n"] + 1:
                provider.fail_next = ChannelProblem(
                    "LinkedIn: 429 too many requests (rehearsal warning)", account_id=ACCOUNT_REF
                )
                warned["at"] = clock.now()

        wed_end = _dubai(wednesday, "18:30")
        play(factory, clock, provider, until=wed_end, rng=rng, on_send=warn_on_second)
        wed_held = held_now(factory)
        wed = (_dubai(wednesday, "00:00"), wed_end)

        # ---------------------------------------------------------------- testing mode
        testing: list[str] = []
        with factory() as s:
            from paralax.orchestrator import linkedin_budget as lb
            from paralax.orchestrator.gates.runner import run_send_gates

            acc = s.get_one(SendingAccount, sc.account_id)
            paused_status = acc.status
            alerts = [
                f"{a.severity}: {a.subject}" for a in s.scalars(select(Alert).order_by(Alert.created_at))
            ]
            # a fresh, healthy copy of the account so only the hold can block
            acc.status = "active"
            s.add(KillSwitch(scope="go_live_hold", engaged=True, reason="testing mode"))
            s.flush()
            clock.set(_dubai(monday + timedelta(days=3), "10:00"))  # Thursday 10:00, inside every window
            from paralax.db.models import Message

            probe = s.scalars(
                select(Message).where(
                    Message.linkedin_kind == "connection_note", Message.status.in_(("approved", "scheduled"))
                )
            ).first()
            if probe is not None:
                probe.sending_account_id = acc.id
                rep = run_send_gates(s, probe, clock=clock)
                why = "; ".join(f"{b.gate}: {b.reason}" for b in rep.blocks) or "not blocked (!)"
                testing.append(
                    f"  A connection request: {'BLOCKED' if not rep.allowed else 'ALLOWED'} ({why})."
                )
            try:
                lb.reserve_profile_read(
                    s,
                    agent="person_profiler",
                    campaign_id=sc.campaign_id,
                    lead_id=sc.leads[10]["lead_id"],
                    sn_gap="Sales Navigator lead data has no tenure",
                    clock=clock,
                )
                testing.append("  A profile read: ALLOWED (!)")
            except lb.ProfileReadRefused as exc:
                testing.append(f"  A profile read: REFUSED ({exc.reason}).")
            s.rollback()

        # ---------------------------------------------------------------- report
        with factory() as s:
            w(
                [
                    "LinkedIn rehearsal: fake LinkedIn, simulated clock, scratch database. "
                    "Nothing reached LinkedIn.",
                    "",
                ]
            )
            w(wording_section(s, sc))
            w(
                day_section(
                    s,
                    sc,
                    f"Monday {monday.astimezone(DUBAI):%d %b}: 30 connection requests approved",
                    *mon,
                    mon_held,
                )
            )
            w([f"Overnight: {len(accepted)} people accepted: {', '.join(accepted)}.", ""])
            w(
                day_section(
                    s, sc, "Tuesday: a message to each of the 6, plus the leftover requests", *tue, tue_held
                )
            )
            w(day_section(s, sc, "Wednesday: a second message without a reply, then 3 new requests", *wed))
            if warned["at"] is not None:
                at = warned["at"].astimezone(DUBAI)
                after = len(provider.invitations) - sent_before["n"] - 1
                w(
                    [
                        f"LinkedIn warning at {at:%H:%M:%S} Dubai (simulated 429 on a request):",
                        f"  Account status afterwards: {paused_status}"
                        + " (sends, reads and inbox checks stop until you press Resume)",
                        "  The request LinkedIn refused was not delivered (recorded as failed).",
                        f"  Still waiting, not sent: {wed_held} (they go out only after you resume).",
                        *[f"  Alert: {a}" for a in alerts],
                        f"  Requests LinkedIn received after the warning: {after}.",
                        "",
                    ]
                )
            w(["Testing mode (the go-live hold, as on the server today):", *testing, ""])
            w(warmup_section())
            w([f"Scratch database: {database_url}"])
    finally:
        if previous is None:
            chat_sends._CHAT_SENDERS.pop(("fake", "linkedin"), None)
        else:
            chat_sends._CHAT_SENDERS[("fake", "linkedin")] = previous
        engine.dispose()
    return "\n".join(lines)
