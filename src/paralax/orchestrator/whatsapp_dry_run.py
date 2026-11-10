"""``paralax whatsapp-dry-run``: one simulated day of WhatsApp first messages, on the FAKE transport only.

What it does (all on a frozen, simulated clock, nothing leaves the machine):
1. Refuses to run if any sending account's provider is not the fake (test) transport.
2. Without ``--database-url``: builds a scratch database with a realistic campaign: 30 UAE dealers with
   verified public WhatsApp numbers (one also in Do-not-contact, one in Saudi Arabia where we have no
   compliance pack) and two new Paralax numbers in their week-1 warm-up. The batch goes through the real
   sample approval (Gate 3), and its release hands the sends to the planner.
3. Plays the day: the scheduler's planner every 15 minutes, the worker runs every due ``message.send`` (all
   send gates, last-second recheck, send-once outbox), the chat poller reads replies. Three simulated
   replies come in: one STOP, one positive, one question.
   Then the weekend: people write on Saturday and Sunday; each reply is read, classified and handed to you
   at once (a STOP suppresses at once), but no message of any kind goes out until Monday 09:00, when the
   drafts go out oldest first, paced per number.
4. Prints a plain-English report: per number sends vs cap and stage, send times in the recipient's local
   time, gaps, blocks by gate with reasons, the replies and what the system did with each.
"""

from __future__ import annotations

import random
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from paralax.core.clock import FrozenClock

FAKE_PROVIDERS = frozenset({"fake"})
DUBAI = ZoneInfo("Asia/Dubai")
DEFAULT_START = datetime(2026, 11, 16, 5, 0, tzinfo=UTC)  # Monday 16 Nov 2026, 09:00 Dubai
DAY_HOURS = 10
TICK = timedelta(minutes=15)
CAMPAIGN_NAME = "UAE dealers: WhatsApp dry run"

REPLIES = (
    ("STOP", "STOP"),
    ("positive", "Yes, this is interesting. Can someone call me tomorrow morning?"),
    ("question", "Is this an automated message? How did you get our number?"),
    ("pricing", "How much does it cost per month?"),
)


# Weekend inbound (owner decision 10 Nov 2026: no messages of any kind on Saturday or Sunday). Each is
# (day offset from Saturday, Dubai HH:MM, kind, text); processed at once, drafts go out Monday from 09:00.
WEEKEND_REPLIES = (
    (0, "10:12", "meeting", "Interesting. Can someone call me tomorrow morning?"),
    (0, "19:05", "pricing", "How much does it cost per month?"),
    (1, "16:40", "question", "Is this an automated message?"),
    (1, "23:10", "STOP", "STOP"),
)


class DryRunRefused(RuntimeError):
    """The dry run would touch a real transport."""


def check_transports(session: Session) -> None:
    """Refuse unless EVERY sending account uses the fake transport (and so does the WhatsApp sender)."""
    from paralax.db.models import SendingAccount

    real = [
        f"{a.channel} {a.address} (provider {a.provider!r})"
        for a in session.scalars(select(SendingAccount))
        if (a.provider or "") not in FAKE_PROVIDERS
    ]
    if real:
        raise DryRunRefused(
            "Refusing to run: the dry run only uses the fake WhatsApp transport, but these accounts use a "
            "real one: " + "; ".join(real)
        )


# ------------------------------------------------------------------------------------------ scenario

_DEALERS = [
    "Al Noor Motors", "Desert Star Cars", "Gulf Line Auto", "Palm Drive Motors", "Marina Auto House",
    "Falcon Wheels", "Oasis Car Centre", "Crescent Autos", "Pearl Motors", "Skyline Cars",
    "Emirates Drive", "Corniche Auto", "Dune Motors", "Harbour Cars", "Majlis Motors",
    "Jumeirah Auto", "Creekside Cars", "Saffron Motors", "Barakah Auto", "Sandstone Cars",
    "Horizon Motors", "Lagoon Auto", "Al Waha Cars", "Silverline Motors", "Coral Auto",
    "Meydan Motors", "Sharjah Auto Point", "Ajman Car Hub", "Fujairah Motors",
]  # fmt: skip


@dataclass
class Scenario:
    campaign_id: str
    batch_id: str
    owner_id: str
    dnc_company: str
    foreign_company: str
    notes: list[str] = field(default_factory=list)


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
        Message,
        MessageBatch,
        MessageClaim,
        Person,
        SendingAccount,
        User,
    )
    from paralax.domain.suppression import suppress
    from paralax.orchestrator.warmup import record_connected

    now = clock.now()
    s = session
    no_login = "!dry-run-no-login"  # not a hash: nobody can log in as this user
    owner = User(name="Dry-run owner", email="owner@dry-run.local", password_hash=no_login, role="admin")
    s.add(owner)
    camp = Campaign(
        name=CAMPAIGN_NAME,
        status="active",
        timezone="Asia/Dubai",
        target_countries=["AE", "SA"],
        lawful_basis="legitimate interest (B2B, published business numbers)",
    )
    s.add(camp)
    s.flush()
    brief = Brief(
        campaign_id=camp.id,
        version=1,
        direction="Dealers lose leads because WhatsApp enquiries wait hours for a reply",
        offer="WhatsApp lead-handling system: instant first reply, under 2 minutes, 20-minute call",
        geography="UAE",
        goal_number=10,
        goal_metric="meetings",
        limits={"channels_allowed": ["whatsapp"], "languages": ["en"]},
        sender_name="Sam",  # neutral test sender (no real or example person)
        sender_company="Paralax AI",
        approved_at=now - timedelta(days=2),
    )
    s.add(brief)
    s.flush()
    camp.approved_brief_id = brief.id

    pool = AccountPool(channel="whatsapp", name="Paralax WhatsApp numbers", status="active")
    s.add(pool)
    s.flush()
    numbers = []
    for label, addr, days_ago in (("Number A", "+971500000101", 2), ("Number B", "+971500000102", 5)):
        acc = SendingAccount(
            pool_id=pool.id,
            channel="whatsapp",
            provider="fake",
            address=addr,
            display_name=f"Paralax AI test number ({label})",
            provider_account_ref=f"fake-{label[-1].lower()}",
            status="active",
            current_daily_volume=25,
            default_daily_volume=25,
            timezone="Asia/Dubai",
        )
        s.add(acc)
        s.flush()
        record_connected(
            s, acc, clock=FrozenClock(now - timedelta(days=days_ago, hours=3)), actor_id="dry_run"
        )
        numbers.append(acc)

    batch = MessageBatch(
        campaign_id=camp.id, channel="whatsapp", planned_for=now.date().isoformat(), status="drafting"
    )
    s.add(batch)
    s.flush()

    companies = [(name, "AE", f"+97150{1000000 + i * 7919:07d}") for i, name in enumerate(_DEALERS)]
    companies.append(("Riyadh Auto Gallery", "SA", "+966501234567"))
    dnc_company = companies[3][0]  # a Priority 1 dealer, early in the plan, so the block shows
    for i, (name, country, phone) in enumerate(companies):
        co = Company(
            name=f"{name} LLC",
            normalized_domain=f"{name.lower().replace(' ', '')}.example",
            city="Riyadh" if country == "SA" else "Dubai",
            country=country,
        )
        s.add(co)
        s.flush()
        cc = CampaignCompany(
            campaign_id=camp.id, company_id=co.id, priority=1 + i % 3, in_approved_target_list=True,
            status="qualified",
        )  # fmt: skip
        person = Person(company_id=co.id, full_name="", is_company_contact=True)
        s.add_all([cc, person])
        s.flush()
        lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id, state="new")
        cp = ContactPoint(
            person_id=person.id,
            company_id=co.id,
            channel="whatsapp",
            value_normalized=phone,
            source=f"https://{co.normalized_domain}/contact",
            verification="verified",
            verified_at=now - timedelta(days=1),
            verifier="fake",
            publicly_listed=True,
        )
        s.add_all([lead, cp])
        s.flush()
        minutes = 40 + (i * 37) % 200
        claim = f"your team took {minutes} minutes to answer a WhatsApp enquiry"
        finding = Finding(
            campaign_id=camp.id,
            company_id=co.id,
            kind="measured",
            method="mystery_shop",
            metric_key="whatsapp_first_reply_minutes",
            value_num=minutes,
            unit="minutes",
            text=f"First human reply to a WhatsApp enquiry took {minutes} minutes",
            observed_at=now - timedelta(days=3),
            stale_after=now + timedelta(days=60),
            captured_by="proxy_researcher",
        )
        s.add(finding)
        s.flush()
        body = (
            f"Hi {name} team, we mystery-shopped {name} last week: {claim}. We can get that under 2 minutes. "
            "Want to see how you compare with nearby dealers?\n\nSam, Paralax AI\nReply STOP to opt out."
        )
        msg = Message(
            lead_id=lead.id,
            sequence_step=0,
            channel="whatsapp",
            direction="out",
            contact_point_id=cp.id,
            body=body,
            language="en",
            batch_id=batch.id,
            variant_id=f"v{i % 2 + 1}",
            is_first_touch=True,
            status="checked",
        )
        s.add(msg)
        s.flush()
        s.add_all(
            [
                MessageClaim(message_id=msg.id, claim_text=claim, about="prospect", finding_id=finding.id),
                MessageClaim(message_id=msg.id, claim_text="We can get that under 2 minutes", about="offer"),
            ]
        )
        if name == dnc_company:
            suppress(s, type="phone", value=phone, reason="manual", source="dry-run DNC list", clock=clock)
    s.flush()
    return Scenario(camp.id, batch.id, owner.id, f"{dnc_company} LLC", "Riyadh Auto Gallery LLC")


def release_batch(session: Session, scenario: Scenario, clock: FrozenClock) -> str:
    """The real Gate 3 path: park one send job per message on the sample approval, then approve it."""
    from paralax.db.models import CampaignCompany, Lead, Message, MessageBatch, User
    from paralax.orchestrator.queue import enqueue, set_waiting
    from paralax.services.batches import request_sample_approval
    from paralax.services.campaigns import decide_approval

    batch = session.get_one(MessageBatch, scenario.batch_id)
    approval = request_sample_approval(session, batch, requested_by="dry_run", clock=clock)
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
    owner = session.get_one(User, scenario.owner_id)
    decide_approval(session, approval.id, user=owner, decision="approved", notes="dry run", clock=clock)
    session.flush()
    return approval.id


# ------------------------------------------------------------------------------------------ the day


@dataclass
class DayLog:
    start: datetime
    end: datetime
    stages: dict[str, Any] = field(default_factory=dict)  # account id -> WarmupStage at the start
    replies: list[dict[str, Any]] = field(default_factory=list)
    plan_runs: int = 0


def _next_job_time(factory: sessionmaker[Session], kinds: list[str], after: datetime) -> datetime | None:
    from paralax.db.models import Job

    with factory() as s:
        t = s.scalar(
            select(Job.run_after)
            .where(Job.status == "queued", Job.kind.in_(kinds), Job.run_after > after)
            .order_by(Job.run_after)
            .limit(1)
        )
    if t is None:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)


def play_day(
    factory: sessionmaker[Session],
    clock: FrozenClock,
    provider: Any,
    *,
    campaign_id: str,
    rng: random.Random,
    hours: int = DAY_HOURS,
    replies: tuple[tuple[str, str], ...] = REPLIES,
) -> DayLog:
    import paralax.orchestrator.inbound  # noqa: F401 - registers inbound.process
    import paralax.orchestrator.sends  # noqa: F401 - registers message.send
    from paralax.db.models import Lead, Message, SendingAccount, Thread
    from paralax.orchestrator.chat_poll import poll_chats
    from paralax.orchestrator.send_planner import plan_sends
    from paralax.orchestrator.warmup import review_warmups, warmup_stage
    from paralax.orchestrator.worker import Worker

    kinds = ["message.send", "inbound.process", "agent.conversation_manager"]
    log = DayLog(start=clock.now(), end=clock.now() + timedelta(hours=hours))
    with factory() as s:
        for acc in s.scalars(select(SendingAccount).where(SendingAccount.channel == "whatsapp")):
            log.stages[acc.id] = warmup_stage(s, acc, clock.now())

    def poll() -> None:
        with factory() as s:
            poll_chats(s, clock, inbox_for=lambda _a: provider)
            s.commit()

    poll()  # first-connect snapshot BEFORE anything is sent (nothing foreign on these new numbers)
    worker = Worker(factory, worker_id="whatsapp-dry-run", clock=clock, kinds=kinds)
    next_tick = clock.now()
    pending_replies: list[tuple[datetime, str, str, str]] = []  # (when, kind, text, message id)
    replied = False
    for _ in range(5000):
        now = clock.now()
        if now >= log.end:
            break
        if now >= next_tick:
            with factory() as s:
                plan_sends(s, clock, rng=rng)
                review_warmups(s, clock)
                s.commit()
            log.plan_runs += 1
            poll()
            next_tick = now + TICK
        due = [r for r in pending_replies if r[0] <= now]
        if due:
            for when, kind, text, mid in due:
                with factory() as s:
                    msg = s.get_one(Message, mid)
                    th = s.get(Thread, msg.thread_id) if msg.thread_id else None
                    if th is None:
                        continue
                    provider.now = max(provider.now, when)
                    provider.receive(th.provider_thread_id, text)
                    log.replies.append({"kind": kind, "text": text, "lead_id": msg.lead_id, "at": when})
                pending_replies.remove((when, kind, text, mid))
            poll()
        provider.now = max(provider.now, now)
        while worker.run_once():
            pass
        if not replied:
            with factory() as s:
                sent = list(
                    s.scalars(
                        select(Message)
                        .join(Lead, Lead.id == Message.lead_id)
                        .where(
                            Lead.campaign_id == campaign_id,
                            Message.channel == "whatsapp",
                            Message.direction == "out",
                            Message.status.in_(("sent", "delivered")),
                            Message.sent_at >= log.start,
                        )
                        .order_by(Message.sent_at)
                    )
                )
            if len(sent) >= len(replies):
                for i, ((kind, text), m) in enumerate(zip(replies, sent, strict=False)):
                    sent_at = m.sent_at if m.sent_at.tzinfo else m.sent_at.replace(tzinfo=UTC)
                    when = max(clock.now(), sent_at) + timedelta(minutes=6 + 5 * i)
                    pending_replies.append((when, kind, text, m.id))
                replied = True
        candidates = [next_tick, _next_job_time(factory, kinds, now)] + [r[0] for r in pending_replies]
        nxt = min(t for t in candidates if t is not None and t > now)
        clock.set(min(nxt, log.end))
    return log


@dataclass
class WeekendLog:
    inbound: list[dict[str, Any]] = field(default_factory=list)  # kind, text, lead_id, at, message_id
    monday_start: datetime | None = None
    monday_end: datetime | None = None


def _dubai_at(day: datetime, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    local = day.astimezone(DUBAI)
    return local.replace(hour=h, minute=m, second=0, microsecond=0).astimezone(UTC)


def play_weekend(
    factory: sessionmaker[Session],
    clock: FrozenClock,
    provider: Any,
    *,
    campaign_id: str,
    rng: random.Random,
    skip_leads: set[str],
    replies: tuple[tuple[int, str, str, str], ...] = WEEKEND_REPLIES,
) -> WeekendLog:
    """The following Saturday and Sunday: people write to us; every reply is read, classified and handed over
    straight away (STOP suppresses at once), but nothing is SENT until Monday 09:00, oldest first, paced."""
    from paralax.db.models import Lead, Message, Thread
    from paralax.orchestrator.chat_poll import poll_chats
    from paralax.orchestrator.send_planner import plan_sends
    from paralax.orchestrator.worker import Worker

    kinds = ["message.send", "inbound.process", "agent.conversation_manager"]
    wlog = WeekendLog()
    local = clock.now().astimezone(DUBAI)
    saturday = local + timedelta(days=(5 - local.weekday()) % 7 or 7)
    with factory() as s:
        firsts = list(
            s.scalars(
                select(Message)
                .join(Lead, Lead.id == Message.lead_id)
                .where(
                    Lead.campaign_id == campaign_id,
                    Lead.state == "contacted",
                    Message.channel == "whatsapp",
                    Message.direction == "out",
                    Message.is_first_touch.is_(True),
                    Message.status.in_(("sent", "delivered")),
                )
                .order_by(Message.sent_at)
            )
        )
    firsts = [m for m in firsts if m.lead_id not in skip_leads]
    worker = Worker(factory, worker_id="whatsapp-dry-run", clock=clock, kinds=kinds)

    def poll() -> None:
        with factory() as s:
            poll_chats(s, clock, inbox_for=lambda _a: provider)
            s.commit()

    def run_due() -> None:
        while worker.run_once():
            pass

    for (offset, hhmm, kind, text), m in zip(replies, firsts, strict=False):
        when = _dubai_at(saturday + timedelta(days=offset), hhmm)
        clock.set(when)
        provider.now = max(provider.now, when)
        with factory() as s:
            th = s.get(Thread, s.get_one(Message, m.id).thread_id)
            if th is None:
                continue
            provider.receive(th.provider_thread_id, text)
        poll()
        run_due()  # intake + Conversation Manager run now, on the weekend; sends wait for Monday
        wlog.inbound.append({"kind": kind, "text": text, "lead_id": m.lead_id, "at": when})

    monday = saturday + timedelta(days=2)
    wlog.monday_start = _dubai_at(monday, "08:55")
    wlog.monday_end = _dubai_at(monday, "11:00")
    clock.set(wlog.monday_start)
    next_tick = clock.now()
    for _ in range(3000):
        now = clock.now()
        if now >= wlog.monday_end:
            break
        if now >= next_tick:
            with factory() as s:
                plan_sends(s, clock, rng=rng)
                s.commit()
            poll()
            next_tick = now + TICK
        provider.now = max(provider.now, now)
        run_due()
        nxt = [t for t in (next_tick, _next_job_time(factory, kinds, now)) if t is not None and t > now]
        clock.set(min([*nxt, wlog.monday_end]))
    return wlog


def weekend_report(session: Session, wlog: WeekendLog) -> list[str]:
    from paralax.db.models import (
        CampaignCompany,
        Company,
        Event,
        HumanTask,
        Lead,
        Message,
        SendingAccount,
        Suppression,
    )
    from paralax.domain.suppression import hash_value
    from paralax.orchestrator.send_planner import reply_written_at

    def d(t: datetime | None) -> str:
        if t is None:
            return "-"
        t = t if t.tzinfo is not None else t.replace(tzinfo=UTC)
        return f"{t.astimezone(DUBAI):%a %d %b %H:%M:%S}"

    out = ["Weekend: no messages of any kind on Saturday or Sunday (owner decision 10 Nov 2026)"]
    if not wlog.inbound:
        return [*out, "- no weekend replies simulated", ""]
    sent_replies: list[tuple[datetime, Message]] = []
    for r in wlog.inbound:
        lead = session.get_one(Lead, r["lead_id"])
        cc = session.get_one(CampaignCompany, lead.campaign_company_id)
        co = session.get_one(Company, cc.company_id)
        cls = session.scalars(
            select(Event)
            .where(Event.entity_id == lead.id, Event.type == "conversation.classified")
            .order_by(Event.occurred_at.desc())
        ).first()
        queued = session.scalars(
            select(Event)
            .where(Event.entity_id == lead.id, Event.type == "conversation.reply_queued")
            .order_by(Event.occurred_at.desc())
        ).first()
        tasks = session.scalars(select(HumanTask).where(HumanTask.lead_id == lead.id)).all()
        out.append(f'- {d(r["at"])} Dubai: {co.name} wrote "{r["text"]}".')
        if cls is not None:
            label = (cls.payload or {}).get("label")
            out.append(
                f"    Processed at once ({d(cls.occurred_at)}): classified '{label}'"
                + (f"; {len(tasks)} task(s) for you" if tasks else "")
                + "."
            )
        from paralax.db.models import ContactPoint

        cp = session.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id == lead.person_id, ContactPoint.channel == "whatsapp"
            )
        ).first()
        if (
            cp is not None
            and session.scalars(
                select(Suppression).where(Suppression.value_hash == hash_value("phone", cp.value_normalized))
            ).first()
        ):
            out.append("    STOP handled at intake at once, any hour: number on Do-not-contact everywhere.")
        drafts = [
            m
            for m in session.scalars(
                select(Message).where(Message.lead_id == lead.id, Message.direction == "out")
            )
            if (m.gate_results or {}).get("is_reply") and (reply_written_at(session, m) or r["at"]) >= r["at"]
        ]
        for m in drafts:
            planned = (queued.payload or {}).get("send_at") if queued is not None else None
            acc = session.get(SendingAccount, m.sending_account_id) if m.sending_account_id else None
            label = acc.display_name or acc.address if acc is not None else "?"
            sent = m.sent_at if m.status in ("sent", "delivered") else None
            out.append(
                f"    Draft reply queued for {d(datetime.fromisoformat(planned)) if planned else '-'}; "
                f"sent {d(sent)} from {label}" + ("" if sent else f" (status {m.status})") + "."
            )
            if sent is not None:
                sent_replies.append((sent if sent.tzinfo else sent.replace(tzinfo=UTC), m))
        if not drafts and cls is not None:
            out.append("    No draft (by rule nothing is sent for this kind of reply).")
    if sent_replies:
        out.append("  Monday morning send order (oldest message first, paced per number):")
        last_by_acc: dict[str, datetime] = {}
        for t, m in sorted(sent_replies, key=lambda x: x[0]):
            gap = ""
            prev = last_by_acc.get(m.sending_account_id or "")
            if prev is not None:
                gap = f", {_fmt_gap((t - prev).total_seconds())} after this number's previous reply"
            last_by_acc[m.sending_account_id or ""] = t
            out.append(f"    {d(t)}  answers the message written {d(reply_written_at(session, m))}{gap}")
    out.append("")
    return out


# ------------------------------------------------------------------------------------------ report


def _fmt_gap(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


def build_report(session: Session, log: DayLog, campaign_id: str) -> str:
    from paralax.compliance.base import get_pack, resolve_country
    from paralax.db.models import (
        CampaignCompany,
        Company,
        ContactPoint,
        Event,
        HumanTask,
        Lead,
        Message,
        SendingAccount,
        Suppression,
    )
    from paralax.orchestrator.warmup import warmup_stage

    lines: list[str] = []
    w = lines.append
    d0 = log.start.astimezone(DUBAI)
    w("WhatsApp dry run: fake transport, simulated clock. Nothing was sent to a real number.")
    w(f"Simulated day: {d0:%A %d %b %Y}, {d0:%H:%M} to {log.end.astimezone(DUBAI):%H:%M} Dubai time.")
    w("")

    msgs = list(
        session.scalars(
            select(Message)
            .join(Lead, Lead.id == Message.lead_id)
            .where(Lead.campaign_id == campaign_id, Message.channel == "whatsapp", Message.direction == "out")
        )
    )
    total = len(msgs)

    def _in_day(t: datetime | None) -> bool:
        if t is None:
            return False
        t = t if t.tzinfo is not None else t.replace(tzinfo=UTC)
        return log.start <= t <= log.end

    sent = [m for m in msgs if m.status in ("sent", "delivered") and _in_day(m.sent_at)]
    w(f"Batch: {total} first messages, approved through the sample check (Gate 3), released to the planner.")
    w(f"Sent today: {len(sent)}. Every send went through all the send gates and the send-once outbox.")
    w("")

    def recipient_tz(m: Message) -> tuple[ZoneInfo, str]:
        lead = session.get_one(Lead, m.lead_id)
        cc = session.get_one(CampaignCompany, lead.campaign_company_id)
        co = session.get_one(Company, cc.company_id)
        cp = session.get(ContactPoint, m.contact_point_id) if m.contact_point_id else None
        pack = get_pack(resolve_country(co, cp) or "")
        tzname = str((pack.rules or {}).get("timezone")) if pack is not None else "Asia/Dubai"
        return ZoneInfo(tzname), co.name

    w("Per number")
    for acc in session.scalars(
        select(SendingAccount).where(SendingAccount.channel == "whatsapp").order_by(SendingAccount.address)
    ):
        st = log.stages.get(acc.id) or warmup_stage(session, acc, log.start)
        mine = sorted((m for m in sent if m.sending_account_id == acc.id), key=lambda m: m.sent_at)
        new = [m for m in mine if m.is_first_touch]
        chats = f"{len(new)} new chat{'' if len(new) == 1 else 's'}"
        n_rep = len(mine) - len(new)
        replies_note = (
            f" Also {n_rep} repl{'y' if n_rep == 1 else 'ies'} to people who wrote back (not new chats)."
            if n_rep
            else ""
        )
        w(
            f"- {acc.display_name or acc.address} ({acc.address}): {chats} sent, "
            f"cap {st.new_chat_cap} today.{replies_note} Stage: {st.stage}. Next: {st.next_step}"
        )
        prev: datetime | None = None
        gaps: list[float] = []
        for m in mine:
            at = m.sent_at if m.sent_at.tzinfo else m.sent_at.replace(tzinfo=UTC)
            tz, name = recipient_tz(m)
            gap = ""
            if prev is not None:
                gaps.append((at - prev).total_seconds())
                gap = f"  (gap {_fmt_gap(gaps[-1])})"
            what = "" if m.is_first_touch else "  [reply]"
            w(f"    {at.astimezone(tz):%H:%M:%S} {tz.key} local  {name}{what}{gap}")
            prev = at
        within = [g for g in gaps if g < 3600]  # gaps inside a sending window (not the break between windows)
        if within:
            w(
                f"    Gaps inside a sending window: shortest {_fmt_gap(min(within))}, longest "
                f"{_fmt_gap(max(within))}, average {_fmt_gap(sum(within) / len(within))}."
            )
    w("")

    blocks: dict[tuple[str, str], set[str]] = defaultdict(set)
    ids = {m.id for m in msgs}
    for e in session.scalars(select(Event).where(Event.type == "gate.blocked", Event.entity_id.in_(ids))):
        if not _in_day(e.occurred_at):
            continue
        m = next(x for x in msgs if x.id == e.entity_id)
        blocks[(e.payload.get("gate", "?"), e.payload.get("reason", "?"))].add(recipient_tz(m)[1])
    w("Blocked by the send gates")
    if not blocks:
        w("- none")
    for (gate, reason), names in sorted(blocks.items()):
        w(f"- {gate}: {reason} -> {', '.join(sorted(names))}")
    w("")

    waiting = [m for m in msgs if m.status in ("approved", "scheduled")]
    reasons = Counter()
    for m in waiting:
        lead = session.get_one(Lead, m.lead_id)
        cc = session.get_one(CampaignCompany, lead.campaign_company_id)
        if cc.company_lock_at is not None:
            reasons["company paused after a reply"] += 1
        else:
            reasons["daily cap or sending window reached: rolls to the next sending day"] += 1
    w("Not sent today")
    if not waiting:
        w("- none")
    for why, n in reasons.most_common():
        w(f"- {n}: {why}")
    w("")

    w("Simulated replies")
    if not log.replies:
        w("- none came in")
    for r in log.replies:
        lead = session.get_one(Lead, r["lead_id"])
        cc = session.get_one(CampaignCompany, lead.campaign_company_id)
        co = session.get_one(Company, cc.company_id)
        cp = session.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id == lead.person_id, ContactPoint.channel == "whatsapp"
            )
        ).first()
        from paralax.domain.suppression import hash_value

        suppressed = (
            cp is not None
            and session.scalars(
                select(Suppression).where(Suppression.value_hash == hash_value("phone", cp.value_normalized))
            ).first()
            is not None
        )
        tasks = session.scalars(select(HumanTask).where(HumanTask.lead_id == lead.id)).all()
        from paralax.db.models import Event

        cls = session.scalars(
            select(Event)
            .where(Event.entity_id == lead.id, Event.type == "conversation.classified")
            .order_by(Event.occurred_at)
        ).all()
        drafts = [
            m
            for m in session.scalars(
                select(Message)
                .where(Message.lead_id == lead.id, Message.direction == "out")
                .order_by(Message.created_at)
            )
            if (m.gate_results or {}).get("is_reply")
        ]
        what = [f"lead is now '{lead.state}'"]
        if suppressed:
            what.append("number added to Do-not-contact on every channel")
        if cc.company_lock_at is not None:
            what.append("all sending to this company paused")
        if tasks:
            what.append(f"{len(tasks)} task(s) for you")
        w(f'- {r["kind"]}: {co.name} wrote "{r["text"]}" -> ' + "; ".join(what) + ".")
        if cls:
            k = cls[-1].payload or {}
            reasons = ", ".join(k.get("handover_reasons") or []) or "none"
            w(
                f"    Conversation Manager: classified as '{k.get('label')}'"
                f" (confidence {k.get('confidence')}),"
                f" action: {k.get('action')}, hand-over reasons: {reasons}"
            )
        else:
            w("    Conversation Manager: no classification recorded (the STOP was handled at intake)")
        for m in drafts:
            g = m.gate_results or {}
            blocks = [b.get("reason") for b in (g.get("blocks") or [])]
            gate = (
                "passed every send gate"
                if m.status in ("sent", "delivered")
                else ("blocked: " + ", ".join(blocks) if blocks else f"status {m.status}")
            )
            body = " ".join(m.body.split())
            w(f'    Draft reply: "{body}"')
            w(f"    Draft went through the gates like any message: {gate}.")
        if not drafts:
            w("    Draft reply: none (by rule nothing is sent for this kind of reply)")
        for task in tasks:
            w(
                f"    Task for you: {task.kind.replace('_', ' ')}: "
                f"{' '.join((task.reason or '').split())[:200]}"
            )
    w("")
    w("Safety: bulk sending never bypasses the gates. The planner only decides when and from which number;")
    w("each message is checked again by every gate immediately before the (fake) provider call.")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------ entry point


def run(
    database_url: str | None = None,
    campaign: str | None = None,
    *,
    seed: int = 7,
    start: datetime | None = None,
    hours: int = DAY_HOURS,
    weekend: bool = True,
) -> str:
    """Run the dry run and return the report. Raises DryRunRefused on a real transport. ``weekend`` also plays
    the following Saturday/Sunday (replies come in, nothing is sent) and Monday morning (replies go out)."""
    from paralax.adapters.impl.chat_fake import FakeChatProvider
    from paralax.db.base import Base
    from paralax.db.models import Campaign, MessageBatch
    from paralax.db.session import make_engine
    from paralax.orchestrator import chat_sends

    scratch = database_url is None
    if scratch:
        tmp = Path(tempfile.mkdtemp(prefix="paralax-wa-dry-run-"))
        database_url = f"sqlite:///{(tmp / 'dry_run.db').as_posix()}"
    engine = make_engine(database_url)
    if scratch:
        Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    clock = FrozenClock(start or DEFAULT_START)
    try:
        with factory() as s:
            if scratch:
                sc = seed_scenario(s, clock)
                release_batch(s, sc, clock)
                s.commit()
                campaign_id = sc.campaign_id
            else:
                check_transports(s)
                q = select(Campaign)
                if campaign:
                    q = q.where(Campaign.name == campaign)
                camp = next(
                    (
                        c
                        for c in s.scalars(q.order_by(Campaign.created_at.desc()))
                        if s.scalars(
                            select(MessageBatch).where(
                                MessageBatch.campaign_id == c.id,
                                MessageBatch.channel == "whatsapp",
                                MessageBatch.status == "released",
                            )
                        ).first()
                    ),
                    None,
                )
                if camp is None:
                    raise DryRunRefused(
                        f"No campaign{f' named {campaign!r}' if campaign else ''} "
                        "with a released WhatsApp batch."
                    )
                campaign_id = camp.id
                if start is None:
                    clock.set(_next_workday_9am(_latest_activity(s) or datetime.now(UTC)))
            check_transports(s)  # the scratch scenario too: fake numbers only
        from paralax.agents.conversation_manager import fakes as cm_fakes

        with factory() as s:
            cm_fakes.qualify_fake(s, clock, "whatsapp-dry-run")
            s.commit()
        cm_fakes.install_fake("whatsapp-dry-run")
        provider = FakeChatProvider(channel="whatsapp", now=clock.now())
        if not scratch:
            with factory() as s:
                _prime_provider(s, provider)
        previous = chat_sends._CHAT_SENDERS.get(("fake", "whatsapp"))
        chat_sends.register_chat_sender("fake", "whatsapp", provider)
        try:
            log = play_day(
                factory,
                clock,
                provider,
                campaign_id=campaign_id,
                rng=random.Random(seed),  # noqa: S311 - send-gap jitter, not security
                hours=hours,
            )
            wlog = (
                play_weekend(
                    factory,
                    clock,
                    provider,
                    campaign_id=campaign_id,
                    rng=random.Random(seed + 1),  # noqa: S311 - send-gap jitter, not security
                    skip_leads={r["lead_id"] for r in log.replies},
                )
                if weekend
                else None
            )
        finally:
            if previous is None:
                chat_sends._CHAT_SENDERS.pop(("fake", "whatsapp"), None)
            else:
                chat_sends._CHAT_SENDERS[("fake", "whatsapp")] = previous
        cm_fakes.restore()
        with factory() as s:
            report = build_report(s, log, campaign_id)
            if wlog is not None:
                report += "\n\n" + "\n".join(weekend_report(s, wlog)).rstrip()
        if scratch:
            report += f"\n\nScratch database (inspect with --database-url): {database_url}"
        return report
    finally:
        engine.dispose()


def _prime_provider(session: Session, provider: Any) -> None:
    """DB mode: the fake provider is new, so give it the chats our threads already point at and move its id
    counter past every id already stored (no clash with earlier runs' chat or message ids)."""
    import itertools
    import re

    from paralax.adapters.capabilities.chat import wa_attendee
    from paralax.adapters.impl import chat_fake
    from paralax.db.models import ContactPoint, Lead, Message, SendingAccount, Thread
    from paralax.domain.normalize import normalize_phone

    top = 0
    for (ref,) in session.execute(select(Message.provider_message_id).where(Message.channel == "whatsapp")):
        if m := re.search(r"(\d+)$", ref or ""):
            top = max(top, int(m.group(1)))
    for th in session.scalars(
        select(Thread).where(Thread.channel == "whatsapp", Thread.provider_thread_id != "")
    ):
        if m := re.search(r"(\d+)$", th.provider_thread_id):
            top = max(top, int(m.group(1)))
        acc = session.get(SendingAccount, th.sending_account_id) if th.sending_account_id else None
        lead = session.get(Lead, th.lead_id)
        cp = (
            session.scalars(
                select(ContactPoint).where(
                    ContactPoint.person_id == lead.person_id, ContactPoint.channel == "whatsapp"
                )
            ).first()
            if lead is not None
            else None
        )
        phone = normalize_phone(cp.value_normalized) if cp is not None else None
        if acc is not None and phone:
            provider.seed_chat(acc.provider_account_ref, wa_attendee(phone), chat_id=th.provider_thread_id)
    chat_fake._ids = itertools.count(top + 1000)


def _latest_activity(session: Session) -> datetime | None:
    """The latest time anything happened in this database (so a re-run simulates the NEXT day)."""
    from sqlalchemy import func

    from paralax.db.models import Event, Message

    stamps = [
        session.scalar(select(func.max(Message.sent_at))),
        session.scalar(select(func.max(Event.occurred_at))),
    ]
    known = [t if t.tzinfo is not None else t.replace(tzinfo=UTC) for t in stamps if t is not None]
    return max([*known, datetime.now(UTC)]) if known else None


def _next_workday_9am(now: datetime) -> datetime:
    local = now.astimezone(DUBAI) + timedelta(days=1)
    while local.weekday() >= 5:
        local += timedelta(days=1)
    return local.replace(hour=9, minute=0, second=0, microsecond=0).astimezone(UTC)
