"""The Analyst's live KPIs: one card per agent (all 12) plus the funnel, cost per meeting, decision quality
and
the north star, every number traced to events (AN-001).

Built from the ``events`` table and the rows those events point at:
- first touches: ``message.sent`` events (the message's ``is_first_touch``, channel, lead);
- replies: ``conversation.classified`` (``counts_as_reply``, ``label``); auto-replies never count (AN-004);
- positive replies: labels ``positive`` / ``meeting_request`` (AN-005); meetings: ``meeting.booked``;
- research and preparation: ``qualifier.scored``, ``buyer_mapper.person_mapped``,
``proxy_research.persisted``,
  ``report.version_created``, ``channel_strategist.planned``, ``contact_finder.persisted``,
  ``person_profiler.card_built``;
- health: ``account.signal`` and ``message.bounced``; handovers: ``handover.checked`` / ``handover_checks``;
- decisions: ``decision.proposed`` / ``decision.decided`` / ``decision.auto_rejected``,
``analyst.change_concluded``.

An event type the system does not record yet makes its card ``not_measurable`` with the event named (AN-011):
seed-test inbox placement, the Market Mapper's known-sample coverage check and the cost ledger. Nothing is
estimated.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.analyst import engine as en
from paralax.agents.analyst import stats as st
from paralax.db.models import (
    CampaignCompany,
    Company,
    ContactPoint,
    Decision,
    Event,
    HandoverCheck,
    Industry,
    Lead,
    Message,
    SendingAccount,
)

FUNNEL_MISSING: dict[str, list[str]] = {}
COST_MISSING = ["cost.item_recorded (Channel Strategist cost items, CS-026)"]
_SAMPLE = 20


def aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


@dataclass
class Person:
    lead_id: str
    person_id: str
    cc_id: str
    company_id: str
    wave: int
    priority: int | None
    industry: str
    first_touch_at: datetime | None = None
    first_touch_channel: str | None = None
    first_touch_event: str | None = None
    followup_at: datetime | None = None
    reply_at: datetime | None = None
    reply_event: str | None = None
    positive_at: datetime | None = None
    positive_event: str | None = None
    meeting_event: str | None = None
    attended_event: str | None = None
    no_show_event: str | None = None
    proposal_event: str | None = None
    won_event: str | None = None
    lost_event: str | None = None
    sends: list[datetime] = field(default_factory=list)


@dataclass
class Facts:
    campaign_id: str
    now: datetime
    people: dict[str, Person]
    events: list[Event]
    by_type: dict[str, list[Event]]
    company_names: dict[str, str]
    test_sends_excluded: int = 0
    test_replies_excluded: int = 0


def _msg_id(ev: Event) -> str | None:
    if ev.entity_type == "message":
        return ev.entity_id
    return (ev.payload or {}).get("message_id")


def load_facts(session: Session, campaign_id: str, now: datetime) -> Facts:
    rows = session.execute(
        select(Lead, CampaignCompany, Company.name, Industry.name)
        .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
        .join(Company, Company.id == CampaignCompany.company_id)
        .join(Industry, Industry.id == CampaignCompany.industry_id, isouter=True)
        .where(Lead.campaign_id == campaign_id)
    ).all()
    people: dict[str, Person] = {}
    names: dict[str, str] = {}
    for lead, cc, cname, iname in rows:
        people[lead.id] = Person(
            lead_id=lead.id,
            person_id=lead.person_id,
            cc_id=cc.id,
            company_id=cc.company_id,
            wave=int(lead.wave or 1),
            priority=cc.priority,
            industry=iname or "unassigned",
        )
        names[cc.id] = cname
    events = list(
        session.scalars(
            select(Event).where(Event.campaign_id == campaign_id).order_by(Event.occurred_at, Event.id)
        )
    )
    by_type: dict[str, list[Event]] = defaultdict(list)
    for ev in events:
        by_type[ev.type].append(ev)

    # Testing mode sends every WhatsApp message to the owner's own phone and the owner answers it. Those are
    # not outreach and not replies, so they never reach a KPI (AN-004).
    test_sends = {ev.entity_id for ev in by_type.get("sandbox.redirected", []) if ev.entity_type == "message"}
    test_replies = {
        (ev.payload or {}).get("message_id")
        for ev in by_type.get("message.received", [])
        if (ev.payload or {}).get("matched_by") == "sandbox_owner_reply"
    }
    if test_sends:
        by_type["message.sent"] = [e for e in by_type.get("message.sent", []) if _msg_id(e) not in test_sends]
    if test_replies:
        for kind in ("conversation.classified", "message.received"):
            by_type[kind] = [
                e
                for e in by_type.get(kind, [])
                if (e.payload or {}).get("message_id") not in test_replies
                and (e.payload or {}).get("reply_message_id") not in test_replies
            ]

    sent_ids = {mid: ev for ev in by_type.get("message.sent", []) if (mid := _msg_id(ev))}
    msgs = (
        {m.id: m for m in session.scalars(select(Message).where(Message.id.in_(list(sent_ids)))).all()}
        if sent_ids
        else {}
    )
    for mid, ev in sent_ids.items():
        m = msgs.get(mid)
        p = people.get(m.lead_id) if m is not None else None
        if p is None or m.direction != "out":
            continue
        at = aware(ev.occurred_at)
        p.sends.append(at)
        if m.is_first_touch and (p.first_touch_at is None or at < p.first_touch_at):
            p.first_touch_at, p.first_touch_channel, p.first_touch_event = at, m.channel, ev.id
    for p in people.values():
        if p.first_touch_at is None and p.sends:  # a lead whose first send is not flagged: earliest send
            p.first_touch_at = min(p.sends)
        later = sorted(s for s in p.sends if p.first_touch_at and s > p.first_touch_at)
        p.followup_at = later[0] if later else None
    positive = set()
    for ev in by_type.get("conversation.classified", []):
        p = people.get(ev.entity_id)
        pl = ev.payload or {}
        if p is None or pl.get("counts_as_reply") is False or pl.get("label") == "auto_reply":
            continue
        at = aware(ev.occurred_at)
        if p.reply_at is None or at < p.reply_at:
            p.reply_at, p.reply_event = at, ev.id
        if pl.get("label") in ("positive", "meeting_request") and (
            p.positive_at is None or at < p.positive_at
        ):
            p.positive_at, p.positive_event = at, ev.id
            positive.add(p.lead_id)
    for ev in by_type.get("meeting.booked", []):
        p = people.get(ev.entity_id)
        if p is not None and p.meeting_event is None:
            p.meeting_event = ev.id
    for event_type, attr in (
        ("meeting.attended", "attended_event"),
        ("meeting.no_show", "no_show_event"),
        ("proposal.sent", "proposal_event"),
        ("deal.won", "won_event"),
        ("deal.lost", "lost_event"),
    ):
        for ev in by_type.get(event_type, []):
            p = people.get(ev.entity_id)
            if p is not None and getattr(p, attr) is None:
                setattr(p, attr, ev.id)
    return Facts(
        campaign_id,
        aware(now) or now,
        people,
        events,
        by_type,
        names,
        test_sends_excluded=len(test_sends),
        test_replies_excluded=len(test_replies),
    )


def _ids(items: Iterable[str | None]) -> list[str]:
    return [i for i in items if i][:_SAMPLE]


# =============================================================================================== cards


def copywriter_card(f: Facts, d: Any) -> dict[str, Any]:
    maturity = int(d.get("cohort.maturity_days") or 21)
    cut = f.now - timedelta(days=maturity)
    contacted = [p for p in f.people.values() if p.first_touch_at is not None]
    matured = [p for p in contacted if p.first_touch_at <= cut]
    replied = [
        p for p in matured if p.reply_at is not None and (p.followup_at is None or p.reply_at < p.followup_at)
    ]
    card = en.proportion_card(
        "copywriter__first_message_reply_rate",
        len(replied),
        len(matured),
        target=_target(d, "copywriter__first_message_reply_rate"),
        d=d,
        event_ids=_ids([p.reply_event for p in replied] + [p.first_touch_event for p in matured]),
        label="People who replied to the first message",
    )
    card["in_progress_count"] = {
        "contacted": len(contacted) - len(matured),
        "replied": sum(1 for p in contacted if p.reply_at and p not in matured),
    }
    return card


def _target(d: Any, key: str) -> float | None:
    v = d.get(f"kpis.{key}.target")
    return float(v) if v is not None else None


def qualifier_card(f: Facts, d: Any) -> dict[str, Any]:
    groups: dict[int, dict[str, set[str]]] = {1: {"c": set(), "p": set()}, 3: {"c": set(), "p": set()}}
    ev_ids = []
    for p in f.people.values():
        if p.priority in groups and p.first_touch_at is not None:
            groups[p.priority]["c"].add(p.cc_id)
            if p.positive_at is not None:
                groups[p.priority]["p"].add(p.cc_id)
                ev_ids.append(p.positive_event)
    p1 = {"k": len(groups[1]["p"]), "n": len(groups[1]["c"])}
    p3 = {"k": len(groups[3]["p"]), "n": len(groups[3]["c"])}
    ev_ids += [e.id for e in f.by_type.get("qualifier.scored", [])]
    card = en.katz_card(
        "qualifier__p1_vs_p3_positive_ratio",
        p1,
        p3,
        target=_target(d, "qualifier__p1_vs_p3_positive_ratio") or 2.0,
        d=d,
        event_ids=_ids(ev_ids),
    )
    card["label"] = "P1 vs P3 positive-reply rate (companies)"
    card.setdefault("numerator", f"{p1['k']}/{p1['n']}")
    card.setdefault("denominator", f"{p3['k']}/{p3['n']}")
    card["event_ids_sample"] = _ids(ev_ids)
    return card


def buyer_mapper_card(f: Facts, session: Session, d: Any) -> dict[str, Any]:
    """Mapped decision makers (``buyer_mapper.person_mapped``) per P1 company; a count per company, so the
    interval is Garwood on the total over the companies (AN-015, AN-028). Only people the Buyer Mapper kept
    as relevant are mapped, so nothing pads the count."""
    from paralax.db.models import Person as PersonRow

    p1_company = {p.company_id: p.cc_id for p in f.people.values() if p.priority == 1}
    per: dict[str, int] = dict.fromkeys(p1_company.values(), 0)
    by_person = (
        {
            pid: p1_company[cid]
            for pid, cid in session.execute(
                select(PersonRow.id, PersonRow.company_id).where(PersonRow.company_id.in_(list(p1_company)))
            ).all()
        }
        if p1_company
        else {}
    )
    ids = []
    for ev in f.by_type.get("buyer_mapper.person_mapped", []):
        cc = by_person.get(ev.entity_id)
        if cc is not None:
            per[cc] += 1
            ids.append(ev.id)
    n = len(per)
    target = _target(d, "buyer_mapper__decision_makers_per_p1") or 3.0
    if n == 0:
        return {
            **en.not_measurable_card("buyer_mapper__decision_makers_per_p1", []),
            "status": "insufficient_data",
            "numerator": 0,
            "denominator": 0,
            "method": "mean",
            "target": target,
            "label": "Decision makers mapped per P1 company",
            "missing_events": [],
        }
    vals = list(per.values())
    mean = sum(vals) / n
    g_lo, g_hi = st.garwood(sum(vals))
    lo, hi = g_lo / n, g_hi / n
    status = st.kpi_status(
        interval=(lo, hi),
        point=mean,
        n=n,
        events=sum(vals),
        target=target,
        min_n=en.floor_n(d),
        min_n_pass=en.pass_n(d),
    )
    return {
        "key": "buyer_mapper__decision_makers_per_p1",
        "agent": "buyer_mapper",
        "label": "Decision makers mapped per P1 company",
        "method": "mean",
        "unit": "company",
        "numerator": sum(vals),
        "denominator": n,
        "value": round(mean, 2),
        "interval": [round(lo, 2), round(hi, 2)],
        "distribution": {str(k): vals.count(k) for k in sorted(set(vals))},
        "target": target,
        "direction": "up",
        "status": status,
        "min_sample_met": n >= en.floor_n(d),
        "event_ids_sample": _ids(ids),
    }


def _before_first_touch(
    f: Facts, key: str, event_type: str, cc_of: Any, priorities: tuple[int, ...] | None, label: str, d: Any
) -> dict[str, Any]:
    first: dict[str, datetime] = {}
    for p in f.people.values():
        if p.first_touch_at is None or (priorities and p.priority not in priorities):
            continue
        if p.cc_id not in first or p.first_touch_at < first[p.cc_id]:
            first[p.cc_id] = p.first_touch_at
    earliest: dict[str, tuple[datetime, str]] = {}
    for ev in f.by_type.get(event_type, []):
        cc = cc_of(ev)
        at = aware(ev.occurred_at)
        if cc and (cc not in earliest or at < earliest[cc][0]):
            earliest[cc] = (at, ev.id)
    hit = [cc for cc, t in first.items() if cc in earliest and earliest[cc][0] <= t]
    misses = sorted(f.company_names.get(cc, cc) for cc in first if cc not in hit)
    n, k = len(first), len(hit)
    status = "insufficient_data" if n == 0 else ("pass" if k == n else "fail")
    lo, hi = st.wilson(k, n) if n else (None, None)
    return {
        "key": key,
        "agent": en.agent_of(key),
        "label": label,
        "method": "exact_share",
        "unit": "company",
        "numerator": k,
        "denominator": n,
        "value": round(k / n, 4) if n else None,
        "interval": [round(lo, 4), round(hi, 4)] if n else None,
        "target": _target(d, key) or 1.0,
        "direction": "up",
        "status": status,
        "misses": misses[:20],
        "min_sample_met": True,
        "event_ids_sample": _ids([earliest[c][1] for c in hit]),
    }


def proxy_card(f: Facts, d: Any) -> dict[str, Any]:
    return _before_first_touch(
        f,
        "proxy_researcher__p1_p2_with_finding_before_outreach",
        "proxy_research.persisted",
        lambda ev: ev.entity_id if ev.entity_type == "campaign_company" else None,
        (1, 2),
        "P1/P2 companies with a proxy finding before the first message",
        d,
    )


def report_card(f: Facts, d: Any) -> dict[str, Any]:
    return _before_first_touch(
        f,
        "report_builder__report_before_first_message",
        "report.version_created",
        lambda ev: (ev.payload or {}).get("campaign_company_id"),
        None,
        "Contacted companies with a report before the first message",
        d,
    )


def contact_finder_card(f: Facts, session: Session, d: Any) -> dict[str, Any]:
    plans: dict[str, tuple[str | None, str]] = {}
    for ev in f.by_type.get("channel_strategist.planned", []):
        p = f.people.get(ev.entity_id)
        if p is not None and p.wave == 1:
            plans[p.lead_id] = ((ev.payload or {}).get("first_touch"), ev.id)
    ids = [e for _, e in plans.values()]
    person_ids = [f.people[lid].person_id for lid in plans]
    verified: set[tuple[str, str]] = set()
    if person_ids:
        for cp in session.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id.in_(person_ids),
                ContactPoint.verification == "verified",
                ContactPoint.erased_at.is_(None),
            )
        ):
            verified.add((cp.person_id, cp.channel))
    hits = [lid for lid, (ch, _) in plans.items() if ch and (f.people[lid].person_id, ch) in verified]
    ids += [e.id for e in f.by_type.get("contact_finder.persisted", [])]
    return en.proportion_card(
        "contact_finder__w1_verified_primary",
        len(hits),
        len(plans),
        target=_target(d, "contact_finder__w1_verified_primary"),
        d=d,
        event_ids=_ids(ids),
        label="Wave-1 people with a verified detail on their planned first channel",
    )


def profiler_card(f: Facts, d: Any) -> dict[str, Any]:
    w1 = {p.person_id for p in f.people.values() if p.wave == 1}
    latest: dict[str, Event] = {}
    for ev in f.by_type.get("person_profiler.card_built", []):
        if ev.entity_id in w1:
            latest[ev.entity_id] = ev
    need = int(d.get("kpis.person_profiler__w1_two_hooks.min_hooks") or 2)
    hits = [ev for ev in latest.values() if int((ev.payload or {}).get("usable_hook_count") or 0) >= need]
    return en.proportion_card(
        "person_profiler__w1_two_hooks",
        len(hits),
        len(latest),
        target=_target(d, "person_profiler__w1_two_hooks"),
        d=d,
        event_ids=_ids(e.id for e in hits),
        label="Wave-1 people profiled with two or more usable hooks",
    )


def operator_cards(session: Session, f: Facts, d: Any) -> list[dict[str, Any]]:
    signals = list(session.scalars(select(Event).where(Event.type == "account.signal")))
    bans = [e for e in signals if (e.payload or {}).get("kind") in ("banned", "suspended")]
    complaints = [e for e in signals if (e.payload or {}).get("kind") == "complaint"]
    # the email complaint RATE is this campaign's email complaints over this campaign's email sends; the
    # count of every complaint (any channel, any campaign) still shows on the health signals
    email_accounts = set(session.scalars(select(SendingAccount.id).where(SendingAccount.channel == "email")))
    email_complaints = [
        e for e in complaints if e.campaign_id == f.campaign_id and e.entity_id in email_accounts
    ]
    accounts = len(session.scalars(select(SendingAccount.id)).all())
    bans_card = en.count_card(
        "channel_operator__bans",
        len(bans),
        target=0,
        d=d,
        immediate=True,
        agent="channel_operator",
        unit="account",
        exposure=accounts,
        event_ids=_ids(e.id for e in bans),
        label="Accounts banned or suspended",
    )
    email_sends = [
        e for e in f.by_type.get("message.sent", []) if (e.payload or {}).get("channel") in (None, "email")
    ]
    email_ids = {_msg_id(e) for e in email_sends}
    n_email = (
        len(
            session.scalars(
                select(Message.id).where(
                    Message.id.in_([i for i in email_ids if i]), Message.channel == "email"
                )
            ).all()
        )
        if email_ids
        else 0
    )
    bounces = f.by_type.get("message.bounced", [])
    min_rate = int(d.get("kpis.channel_operator__bounce_rate.min_sends") or 50)
    bounce = en.proportion_card(
        "channel_operator__bounce_rate",
        len(bounces),
        n_email,
        target=_target(d, "channel_operator__bounce_rate"),
        d=d,
        direction="down",
        agent="channel_operator",
        unit="message",
        event_ids=_ids(e.id for e in bounces),
        label="Email bounce rate",
    )
    if n_email < min_rate:
        bounce["status"] = "fail" if len(bounces) >= 3 else "insufficient_data"
    complaint = en.proportion_card(
        "channel_operator__complaint_rate",
        len(email_complaints),
        n_email,
        target=_target(d, "channel_operator__complaint_rate"),
        d=d,
        direction="down",
        agent="channel_operator",
        unit="message",
        event_ids=_ids(e.id for e in email_complaints),
        label="Spam complaint rate",
    )
    if n_email < 1000:  # CO-031: a complaint rate only at 1,000+ sends; counts are shown and alerted at once
        complaint["status"] = "insufficient_data"
    placement = en.not_measurable_card(
        "channel_operator__inbox_placement", en.MISSING_EVENTS["channel_operator__inbox_placement"]
    )
    placement["label"] = "Email inbox placement (seed tests)"
    return [bans_card, bounce, complaint, placement]


def conversation_cards(f: Facts, d: Any) -> list[dict[str, Any]]:
    maturity = int(d.get("cohort.meeting_maturity_days") or 35)
    cut = f.now - timedelta(days=maturity)
    positives = [p for p in f.people.values() if p.positive_at is not None]
    matured = [p for p in positives if p.first_touch_at is not None and p.first_touch_at <= cut]
    booked = [p for p in matured if p.meeting_event]
    p2m = en.proportion_card(
        "conversation_manager__positive_to_meeting",
        len(booked),
        len(matured),
        target=_target(d, "conversation_manager__positive_to_meeting"),
        d=d,
        agent="conversation_manager",
        event_ids=_ids([p.meeting_event for p in booked] + [p.positive_event for p in matured]),
        label="Positive replies that became a booked meeting",
    )
    minutes, ids = [], []
    for ev in f.by_type.get("conversation.classified", []):
        v = (ev.payload or {}).get("response_working_minutes")
        if v is not None and (ev.payload or {}).get("counts_as_reply") is not False:
            minutes.append(float(v))
            ids.append(ev.id)
    med, lo, hi = st.median_interval(minutes)
    target = _target(d, "conversation_manager__median_response_working_minutes") or 15.0
    status = (
        "insufficient_data"
        if med is None
        else st.kpi_status(
            interval=(lo, hi),
            point=med,
            n=len(minutes),
            events=len(minutes),
            target=target,
            direction="down",
            min_n=en.floor_n(d),
            min_n_pass=en.pass_n(d),
        )
    )
    speed = {
        "key": "conversation_manager__median_response_working_minutes",
        "agent": "conversation_manager",
        "label": "Our response time to a reply (median, working minutes)",
        "method": "median",
        "unit": "reply",
        "numerator": med,
        "denominator": len(minutes),
        "value": med,
        "p90": st.p90(minutes),
        "interval": [lo, hi] if med is not None else None,
        "target": target,
        "direction": "down",
        "status": status,
        "min_sample_met": len(minutes) >= en.floor_n(d),
        "event_ids_sample": _ids(ids),
    }
    attended = [p for p in booked if p.attended_event]
    attendance = en.proportion_card(
        "conversation_manager__attendance",
        len(attended),
        len(booked),
        target=_target(d, "conversation_manager__attendance"),
        d=d,
        agent="conversation_manager",
        event_ids=_ids([p.attended_event for p in attended] + [p.meeting_event for p in booked]),
        label="Booked meetings that took place",
    )
    return [p2m, speed, attendance]


def analyst_card(f: Facts, d: Any) -> dict[str, Any]:
    evs = f.by_type.get("analyst.change_concluded", [])
    verdicts = [(e.id, str((e.payload or {}).get("verdict"))) for e in evs]
    concluded = [(i, v) for i, v in verdicts if v in ("improved", "no_change_shown", "worse")]
    k = sum(1 for _, v in concluded if v == "improved")
    n = len(concluded)
    min_c = int(d.get("kpis.analyst__changes_improved_share.min_concluded_changes") or 10)
    card = en.proportion_card(
        "analyst__changes_improved_share",
        k,
        n,
        target=_target(d, "analyst__changes_improved_share"),
        d=d,
        agent="analyst",
        unit="change",
        event_ids=_ids(i for i, _ in concluded),
        label="Approved changes that improved their target",
    )
    if n < min_c:
        card["status"] = "insufficient_data"
        card["n_needed"] = f"{min_c - n} more concluded changes"
    return card


def handover_card(session: Session, d: Any) -> tuple[dict[str, Any], dict[str, float]]:
    rows = session.scalars(select(HandoverCheck)).all()
    per: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        per[r.from_agent].append(bool(r.passed))
    shares = {a: (sum(1 for x in v if not x) / len(v)) for a, v in per.items() if v}
    rejected = sum(1 for r in rows if not r.passed)
    ids = [
        e.id for e in session.scalars(select(Event).where(Event.type == "handover.checked").limit(_SAMPLE))
    ]
    flag = float(d.get("reviews.handover_reject_flag") or 0.20)
    card = en.proportion_card(
        "handover__sent_back_share",
        rejected,
        len(rows),
        target=flag,
        d=d,
        direction="down",
        agent="handover",
        unit="handover",
        event_ids=ids,
        label="Handovers sent back by the next agent (all campaigns)",  # checks carry no campaign yet
    )
    card["by_agent"] = {a: {"rejected": sum(1 for x in v if not x), "total": len(v)} for a, v in per.items()}
    return card, {a: s for a, s in shares.items() if len(per[a]) >= en.floor_n(d)}


def decision_quality(session: Session, campaign_id: str | None) -> list[dict[str, Any]]:
    """AN-052: per agent, approval rate (human-decided), locked-rule auto-rejections (target 0) and the share
    of
    approved decisions with a measured outcome. Never the approval rate alone."""
    stmt = select(Decision)
    if campaign_id:
        stmt = stmt.where(Decision.campaign_id == campaign_id)
    by_agent: dict[str, list[Decision]] = defaultdict(list)
    for dec in session.scalars(stmt):
        by_agent[dec.agent].append(dec)
    locked = defaultdict(list)
    for ev in session.scalars(select(Event).where(Event.type == "decision.auto_rejected")):
        if (ev.payload or {}).get("reason") == "locked_rule":
            locked[ev.actor_id].append(ev.id)
    outcomes = {
        str((ev.payload or {}).get("decision_id"))
        for ev in session.scalars(select(Event).where(Event.type == "analyst.change_concluded"))
    }
    out = []
    for agent in sorted(
        set(by_agent) | set(locked), key=lambda a: (en.AGENTS.index(a) if a in en.AGENTS else 99, a)
    ):
        decs = by_agent.get(agent, [])
        human = [x for x in decs if x.approval_id]
        decided = [x for x in human if x.status in ("approved", "rejected")]
        approved = [x for x in decided if x.status == "approved"]
        lo, hi = st.wilson(len(approved), len(decided)) if decided else (None, None)
        with_outcome = [x for x in approved if x.id in outcomes]
        out.append(
            {
                "agent": agent,
                "proposed": len(decs),
                "pending": sum(1 for x in human if x.status == "pending"),
                "decided": len(decided),
                "approved": len(approved),
                "approval_rate": round(len(approved) / len(decided), 4) if decided else None,
                "approval_interval": [round(lo, 4), round(hi, 4)] if decided else None,
                "locked_rule_proposals": len(locked.get(agent, [])),
                "with_outcome": len(with_outcome),
                "event_ids_sample": _ids(locked.get(agent, [])),
            }
        )
    return out


# =============================================================================================== funnel


def _rate_row(name: str, k: int, n: int, d: Any, *, event_ids: Iterable[str | None] = ()) -> dict[str, Any]:
    lo, hi = st.wilson(k, n) if n else (None, None)
    return {
        "name": name,
        "numerator": k,
        "denominator": n,
        "value": round(k / n, 4) if n else None,
        "interval": [round(lo, 4), round(hi, 4)] if n else None,
        "min_sample_met": n >= en.floor_n(d),
        "status": "measured" if n >= en.floor_n(d) else "insufficient_data",
        "event_ids_sample": _ids(event_ids),
    }


def funnel(f: Facts, d: Any) -> dict[str, Any]:
    """The measurable funnel, using mature cohorts for early outreach stages (AN-006)."""
    maturity = int(d.get("cohort.maturity_days") or 21)
    m_maturity = int(d.get("cohort.meeting_maturity_days") or 35)
    contacted = [p for p in f.people.values() if p.first_touch_at is not None]
    mature = [p for p in contacted if p.first_touch_at <= f.now - timedelta(days=maturity)]
    mature_m = [p for p in contacted if p.first_touch_at <= f.now - timedelta(days=m_maturity)]

    def rows(group: list[Person], group_m: list[Person], label: str) -> dict[str, Any]:
        replied = [p for p in group if p.reply_at]
        pos = [p for p in group if p.positive_at]
        met = [p for p in group_m if p.meeting_event]
        attended = [p for p in met if p.attended_event]
        proposed = [p for p in attended if p.proposal_event]
        won = [p for p in proposed if p.won_event]
        return {
            "slice": label,
            "reply": _rate_row(
                "reply", len(replied), len(group), d, event_ids=[p.reply_event for p in replied]
            ),
            "positive": _rate_row(
                "positive", len(pos), len(group), d, event_ids=[p.positive_event for p in pos]
            ),
            "meeting": _rate_row(
                "meeting", len(met), len(group_m), d, event_ids=[p.meeting_event for p in met]
            ),
            "attended": _rate_row(
                "attended", len(attended), len(met), d, event_ids=[p.attended_event for p in attended]
            ),
            "proposal": _rate_row(
                "proposal", len(proposed), len(attended), d, event_ids=[p.proposal_event for p in proposed]
            ),
            "won": _rate_row("won", len(won), len(proposed), d, event_ids=[p.won_event for p in won]),
        }

    slices: dict[str, list[dict[str, Any]]] = {}
    for dim, attr in (("channel", "first_touch_channel"), ("wave", "wave"), ("industry", "industry")):
        values = sorted({str(getattr(p, attr)) for p in contacted})
        slices[dim] = [
            rows(
                [p for p in mature if str(getattr(p, attr)) == v],
                [p for p in mature_m if str(getattr(p, attr)) == v],
                v,
            )
            for v in values
        ]
    return {
        "counts": {
            "contacted": len(contacted),
            "replied": sum(1 for p in contacted if p.reply_at),
            "positive": sum(1 for p in contacted if p.positive_at),
            "meetings": sum(1 for p in contacted if p.meeting_event),
            "attended": sum(1 for p in contacted if p.attended_event),
            "proposals": sum(1 for p in contacted if p.proposal_event),
            "won": sum(1 for p in contacted if p.won_event),
            "companies_contacted": len({p.cc_id for p in contacted}),
        },
        "matured": {"people": len(mature), "people_meeting_window": len(mature_m)},
        "in_progress": len(contacted) - len(mature),
        "overall": rows(mature, mature_m, "all"),
        "slices": slices,
        "not_measurable": FUNNEL_MISSING,
    }


def counters(f: Facts) -> dict[str, Any]:
    """Outcome counts the review triggers read (AN-038)."""
    by_channel: dict[str, int] = defaultdict(int)
    for p in f.people.values():
        if p.first_touch_at is not None:
            by_channel[str(p.first_touch_channel or "unknown")] += 1
    return {
        "first_touches": dict(by_channel),
        "positive_replies": sum(1 for p in f.people.values() if p.positive_at),
        "meetings": sum(1 for p in f.people.values() if p.meeting_event),
        "attended": sum(1 for p in f.people.values() if p.attended_event),
        "proposals": sum(1 for p in f.people.values() if p.proposal_event),
        "won": sum(1 for p in f.people.values() if p.won_event),
    }


# =============================================================================================== all of it


def readiness(cards: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Which cards can be trusted yet, and how much more data the others need. Nothing is estimated."""
    out: dict[str, Any] = {"measurable": 0, "insufficient_data": 0, "not_measurable": 0, "waiting_for": []}
    for c in cards:
        status = c.get("status")
        if status == "not_measurable":
            out["not_measurable"] += 1
        elif status == "insufficient_data":
            out["insufficient_data"] += 1
            out["waiting_for"].append(
                {
                    "key": c.get("key"),
                    "have": c.get("denominator", c.get("numerator")),
                    "needs": c.get("n_needed") or "more data",
                }
            )
        else:
            out["measurable"] += 1
    return out


def campaign_kpis(session: Session, campaign_id: str, *, now: datetime, d: Any) -> dict[str, Any]:
    f = load_facts(session, campaign_id, now)
    market = en.not_measurable_card("market_mapper__coverage", en.MISSING_EVENTS["market_mapper__coverage"])
    market["label"] = "Coverage of an independent known sample"
    cost = en.not_measurable_card("channel_strategist__cost_per_meeting_vs_forecast", COST_MISSING)
    cost["label"] = "Cost per booked meeting vs forecast"
    cost["meetings"] = counters(f)["meetings"]
    contacted_companies = {p.cc_id for p in f.people.values() if p.first_touch_at is not None}
    won_companies = {p.cc_id for p in f.people.values() if p.won_event}
    north = en.proportion_card(
        "north_star__client_conversion",
        len(won_companies),
        len(contacted_companies),
        target=_target(d, "north_star__client_conversion"),
        d=d,
        agent="analyst",
        event_ids=_ids([p.won_event for p in f.people.values() if p.won_event]),
        label="Signed client companies / companies contacted",
    )
    handover, handover_shares = handover_card(session, d)
    cards = [
        market,
        qualifier_card(f, d),
        buyer_mapper_card(f, session, d),
        proxy_card(f, d),
        report_card(f, d),
        cost,
        contact_finder_card(f, session, d),
        profiler_card(f, d),
        copywriter_card(f, d),
        *operator_cards(session, f, d),
        *conversation_cards(f, d),
        analyst_card(f, d),
        north,
        handover,
    ]
    return {
        "campaign_id": campaign_id,
        "computed_at": f.now.isoformat(),
        "cards": cards,
        "funnel": funnel(f, d),
        "counters": counters(f),
        "decision_quality": decision_quality(session, campaign_id),
        "handover_shares": handover_shares,
        "readiness": readiness(cards),
        "testing_traffic_excluded": {
            "sends": f.test_sends_excluded,
            "owner_replies": f.test_replies_excluded,
        },
        "not_measurable": sorted({m for c in cards for m in c.get("missing_events") or []}),
    }


def card_by_key(cards: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(c.get("key")): c for c in cards}
