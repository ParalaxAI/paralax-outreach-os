"""The Outreach plan page: per campaign, everything the agents produced up to the drafted first message.

``page(db, campaign_id=None)`` returns plain dicts:

- ``summary``: companies found (``campaign_companies``), relevant (Qualifier priority 1 or 2, not excluded),
  people found (leads), drafts written, waiting for approval (draft in a sample awaiting Gate 3), sent.
- ``rows``: one per lead. Company (link to its research page), the person (or the company-level contact),
  the contact points per channel (verified or not), the suggested first channel with its reason (the Channel
  Strategist's stored plan, ``sequences.plan.kind == "channel_plan"``; otherwise the approved brief's ticked
  channels decide, as in ``pipeline.draft_first_touches``), the drafted first message and its status.
- ``not_relevant``: companies the Qualifier excluded (``scores.excluded.reason``) or put in priority 3 (its
  ``how_judged`` notes per score).

Reads only. Nothing here changes what the agents or the send gates decide.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import (
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    DecisionLog,
    Lead,
    Message,
    Person,
    Sequence,
)

CHANNEL_WORDS = {
    "whatsapp": "WhatsApp",
    "email": "Email",
    "linkedin": "LinkedIn",
    "phone": "Phone",
    "call": "Call",
}
CONTACT_CHANNELS = ("whatsapp", "email", "linkedin", "phone")
# the same order the pipeline uses without a Channel Strategist plan (pipeline.FIRST_TOUCH_ORDER, decision G7)
FIRST_TOUCH_ORDER = ("whatsapp", "email", "linkedin")
CHAT_CHANNELS = frozenset({"whatsapp", "linkedin"})
PREVIEW_CHARS = 140

VERIFICATION_WORDS = {
    "verified": "verified",
    "unverified": "not verified yet",
    "risky": "risky",
    "failed": "failed verification",
}
# best first: the state shown when a channel has several details
VERIFICATION_RANK = {"verified": 0, "unverified": 1, "risky": 2, "failed": 3}

EXCLUDED_WORDS = {
    "do_not_target": "On the brief's do-not-target list",
    "existing_client": "Excluded: already a client",
    "closed": "The business is closed permanently",
    "outside_geography": "Outside the campaign's target country",
}
SCORE_KEYS = ("size", "hard_intent", "soft_intent")
SCORE_WORDS = {"size": "Size", "hard_intent": "Hard intent", "soft_intent": "Soft intent"}

PLAN_BLOCK_WORDS = {
    "company_paused_on_reply": "someone at the company replied, so every touch there is paused",
    "brief_ticks_no_channel": "the approved brief ticks no channel",
    "no_verified_detail_on_a_ticked_channel": "no verified contact on a channel the brief ticks",
}
HIDDEN_PLAN_RULES = frozenset({"CS-039"})  # bookkeeping ("plan stored with its reasons"), not a reason

# Message.status -> (status key, label, tone)
STATUS = {
    "draft": ("drafted", "Drafted", "info"),
    "checked": ("drafted", "Drafted", "info"),
    "in_sample": ("waiting", "Waiting for your approval", "warn"),
    "approved": ("approved", "Approved", "ok"),
    "scheduled": ("approved", "Approved, scheduled", "ok"),
    "sending": ("approved", "Approved, sending", "ok"),
    "sent": ("sent", "Sent", "ok"),
    "delivered": ("sent", "Sent (delivered)", "ok"),
    "failed": ("failed", "Failed to send", "crit"),
    "bounced": ("failed", "Bounced", "crit"),
    "blocked": ("blocked", "Blocked", "crit"),
}


def channel_word(channel: str | None) -> str | None:
    if not channel:
        return None
    return CHANNEL_WORDS.get(channel, channel.replace("_", " ").capitalize())


def _words(code: str) -> str:
    return str(code or "").replace("_", " ").strip()


def _brief_channels(db: Session, campaign: Campaign) -> list[str]:
    brief = db.get(Brief, campaign.approved_brief_id) if campaign.approved_brief_id else None
    allowed = list((brief.limits or {}).get("channels_allowed") or []) if brief is not None else []
    return [c for c in FIRST_TOUCH_ORDER if c in allowed]


def _contacts(points: list[ContactPoint]) -> list[dict[str, Any]]:
    best: dict[str, str] = {}
    for cp in points:
        if cp.channel not in CONTACT_CHANNELS:
            continue
        state = cp.verification if cp.verification in VERIFICATION_RANK else "unverified"
        if cp.channel not in best or VERIFICATION_RANK[state] < VERIFICATION_RANK[best[cp.channel]]:
            best[cp.channel] = state
    return [
        {
            "channel": ch,
            "label": channel_word(ch),
            "verified": best[ch] == "verified",
            "state": best[ch],
            "state_label": VERIFICATION_WORDS.get(best[ch], _words(best[ch])),
        }
        for ch in CONTACT_CHANNELS
        if ch in best
    ]


def _plan_channel(plan: Mapping[str, Any]) -> dict[str, Any]:
    """The Channel Strategist's stored plan, in plain words."""
    reasons = [
        str(r.get("text") or "").strip()
        for r in plan.get("reasons") or []
        if isinstance(r, Mapping) and r.get("rule_id") not in HIDDEN_PLAN_RULES and r.get("text")
    ]
    first = (plan.get("first_touch") or {}).get("channel")
    if plan.get("decision") == "plan" and first:
        then = [channel_word(c) for c in plan.get("channels") or [] if c != first]
        lead_in = f"First message on {channel_word(first)}" + (f"; then {', '.join(then)}" if then else "")
        reason = f"{lead_in}. {'; '.join(reasons)}" if reasons else f"{lead_in}."
        return {"channel": first, "label": channel_word(first), "by": "strategist", "reason": reason}
    blocked = str(plan.get("blocked_reason") or "")
    why = PLAN_BLOCK_WORDS.get(blocked)
    if why is None and blocked.startswith("suppressed_or_do_not_contact"):
        why = "the person is on the do-not-contact list"
    return {
        "channel": None,
        "label": None,
        "by": "strategist",
        "reason": f"No channel planned: {why or _words(blocked) or 'nothing usable'}.",
    }


def _brief_channel(
    message: Message | None, contacts: list[dict[str, Any]], brief_channels: list[str], is_company: bool
) -> dict[str, Any]:
    """No Channel Strategist plan: the approved brief's ticked channels decide (pipeline fallback G7)."""
    ticked = ", ".join(channel_word(c) or c for c in brief_channels) or "none"
    if message is not None:
        return {
            "channel": message.channel,
            "label": channel_word(message.channel),
            "by": "brief",
            "reason": f"The Channel Strategist did not plan this person, so the brief's channel was used "
            f"(the brief ticks: {ticked}).",
        }
    verified = {c["channel"] for c in contacts if c["verified"]}
    existing = {c["channel"] for c in contacts}
    for ch in brief_channels:
        # a chat channel needs a verified contact; a company contact's email is drafted without one
        if ch in verified or (is_company and ch not in CHAT_CHANNELS and ch in existing):
            return {
                "channel": ch,
                "label": channel_word(ch),
                "by": "brief",
                "reason": f"No Channel Strategist plan yet: the brief's first ticked channel with a contact "
                f"(the brief ticks: {ticked}).",
            }
    return {
        "channel": None,
        "label": None,
        "by": "brief",
        "reason": f"No Channel Strategist plan yet, and no verified contact on a channel the brief ticks "
        f"({ticked}).",
    }


def _draft(message: Message | None) -> dict[str, Any] | None:
    if message is None:
        return None
    body = (message.body or "").strip()
    truncated = len(body) > PREVIEW_CHARS
    preview = body[:PREVIEW_CHARS].rstrip() + "…" if truncated else body
    return {
        "subject": message.subject or "",
        "preview": preview,
        "full": body,
        "truncated": truncated,
        "channel_label": channel_word(message.channel),
    }


def _status(message: Message | None, cc: CampaignCompany, lead: Lead) -> dict[str, Any]:
    if message is None:
        if not cc.in_approved_target_list:
            detail = "The company is not on the approved target list yet."
        elif lead.state not in ("new", ""):
            detail = f"Lead status: {_words(lead.state)}."
        else:
            detail = ""
        return {
            "key": "no_draft",
            "label": "No draft yet",
            "tone": "muted",
            "detail": detail,
            "block_codes": [],
            "sent_at": None,
        }
    key, label, tone = STATUS.get(message.status, ("drafted", _words(message.status).capitalize(), "info"))
    codes: list[str] = []
    if key == "blocked":
        codes = [
            str(b.get("reason") or "")
            for b in (message.gate_results or {}).get("blocks") or []
            if isinstance(b, Mapping) and b.get("reason")
        ]
    return {
        "key": key,
        "label": label,
        "tone": tone,
        "detail": "",
        "block_codes": codes,
        "sent_at": message.sent_at if key == "sent" else None,
    }


def _first_message(messages: list[Message]) -> Message | None:
    """The lead's first message: the newest first-touch draft (a redraft replaces a returned one), else the
    earliest outbound message."""
    first = [m for m in messages if m.is_first_touch]
    if first:
        return max(first, key=lambda m: (m.created_at, m.id))
    return min(messages, key=lambda m: (m.created_at, m.id)) if messages else None


def _low_reason(db: Session, cc: CampaignCompany) -> str:
    sc = cc.scores or {}
    excluded = sc.get("excluded")
    if isinstance(excluded, Mapping):
        code = str(excluded.get("reason") or "")
        return EXCLUDED_WORDS.get(code, f"Excluded: {_words(code)}" if code else "Excluded by the Qualifier")
    notes = []
    for k in SCORE_KEYS:
        s = sc.get(k)
        if isinstance(s, Mapping) and (s.get("how_judged") or "").strip():
            notes.append(f"{SCORE_WORDS[k]} {s.get('value', 0)}: {str(s['how_judged']).strip()}")
    if notes:
        return " · ".join(notes)
    log = db.scalars(
        select(DecisionLog)
        .where(
            DecisionLog.agent == "qualifier",
            DecisionLog.company_id == cc.company_id,
            DecisionLog.campaign_id == cc.campaign_id,
        )
        .order_by(DecisionLog.created_at.desc())
        .limit(1)
    ).first()
    return (log.reasoning or log.choice or "").strip() if log is not None else ""


def _research_href(cc: CampaignCompany) -> str:
    return f"/campaigns/{cc.campaign_id}/research/{cc.id}"


def _priority_label(p: int | None) -> str:
    return f"P{p}" if p else "—"


def page(db: Session, *, campaign_id: str | None = None) -> dict[str, Any]:
    """Everything the Outreach plan page shows, for one campaign (default: the most recent)."""
    campaigns = list(db.scalars(select(Campaign).order_by(Campaign.created_at.desc(), Campaign.id)))
    chosen = next((c for c in campaigns if c.id == campaign_id), None) or (
        campaigns[0] if campaigns else None
    )
    out: dict[str, Any] = {
        "campaigns": [{"id": c.id, "name": c.name} for c in campaigns],
        "campaign": None,
        "summary": {"companies": 0, "relevant": 0, "people": 0, "drafts": 0, "waiting": 0, "sent": 0},
        "rows": [],
        "not_relevant": [],
        "not_judged": 0,
        "no_people": [],
        "brief_channels": [],
    }
    if chosen is None:
        return out
    cid = chosen.id
    brief_channels = _brief_channels(db, chosen)
    out["campaign"] = {"id": cid, "name": chosen.name, "timezone": chosen.timezone}
    out["brief_channels"] = [channel_word(c) for c in brief_channels]

    ccs = list(db.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == cid)))
    companies = (
        {c.id: c for c in db.scalars(select(Company).where(Company.id.in_([cc.company_id for cc in ccs])))}
        if ccs
        else {}
    )
    leads = list(db.scalars(select(Lead).where(Lead.campaign_id == cid)))
    lead_ids = [x.id for x in leads]
    person_ids = [x.person_id for x in leads]
    people = (
        {p.id: p for p in db.scalars(select(Person).where(Person.id.in_(person_ids)))} if person_ids else {}
    )
    points: dict[str, list[ContactPoint]] = {}
    if person_ids:
        for cp in db.scalars(
            select(ContactPoint).where(
                ContactPoint.person_id.in_(person_ids), ContactPoint.erased_at.is_(None)
            )
        ):
            points.setdefault(str(cp.person_id), []).append(cp)
    messages: dict[str, list[Message]] = {}
    plans: dict[str, Sequence] = {}
    if lead_ids:
        for m in db.scalars(select(Message).where(Message.lead_id.in_(lead_ids), Message.direction == "out")):
            messages.setdefault(m.lead_id, []).append(m)
        for seq in db.scalars(
            select(Sequence)
            .where(Sequence.lead_id.in_(lead_ids), Sequence.status.in_(("active", "paused")))
            .order_by(Sequence.created_at)
        ):
            if (seq.plan or {}).get("kind") == "channel_plan":
                plans[seq.lead_id] = seq  # the newest wins

    cc_by_id = {cc.id: cc for cc in ccs}
    rows = []
    for lead in leads:
        cc = cc_by_id.get(lead.campaign_company_id)
        person = people.get(lead.person_id)
        if cc is None or person is None:
            continue
        company = companies.get(cc.company_id)
        msg = _first_message(messages.get(lead.id, []))
        contacts = _contacts(points.get(person.id, []))
        plan = plans.get(lead.id)
        channel = (
            _plan_channel(plan.plan or {})
            if plan is not None
            else _brief_channel(msg, contacts, brief_channels, person.is_company_contact)
        )
        erased = person.erased_at is not None
        rows.append(
            {
                "lead_id": lead.id,
                "company": {
                    "name": company.name if company is not None else "",
                    "href": _research_href(cc),
                    "priority": cc.priority,
                    "priority_label": _priority_label(cc.priority),
                },
                "person": {
                    "name": "" if erased else (person.full_name or ""),
                    "title": "" if erased else (person.title or ""),
                    "is_company_contact": bool(person.is_company_contact or not person.full_name),
                    "erased": erased,
                },
                "contacts": contacts,
                "channel": channel,
                "draft": _draft(msg),
                "status": _status(msg, cc, lead),
            }
        )
    rows.sort(
        key=lambda r: (
            r["company"]["priority"] or 9,
            r["company"]["name"].casefold(),
            r["person"]["is_company_contact"],
            r["person"]["name"].casefold(),
        )
    )
    out["rows"] = rows

    relevant = [cc for cc in ccs if cc.status != "excluded" and cc.priority in (1, 2)]
    with_leads = {x.campaign_company_id for x in leads}
    out["no_people"] = sorted(
        (
            {
                "name": companies[cc.company_id].name if cc.company_id in companies else "",
                "href": _research_href(cc),
                "priority_label": _priority_label(cc.priority),
                "approved": cc.in_approved_target_list,
            }
            for cc in relevant
            if cc.id not in with_leads
        ),
        key=lambda c: (c["priority_label"], c["name"].casefold()),
    )
    low = [cc for cc in ccs if cc.status == "excluded" or cc.priority == 3]
    out["not_relevant"] = sorted(
        (
            {
                "name": companies[cc.company_id].name if cc.company_id in companies else "",
                "href": _research_href(cc),
                "priority": None if cc.status == "excluded" else cc.priority,
                "verdict": "Excluded" if cc.status == "excluded" else "Low priority (P3)",
                "scores": {
                    SCORE_WORDS[k]: (cc.scores or {}).get(k, {}).get("value")
                    for k in SCORE_KEYS
                    if isinstance((cc.scores or {}).get(k), Mapping)
                },
                "reason": _low_reason(db, cc),
            }
            for cc in low
        ),
        key=lambda c: (c["priority"] is None, c["name"].casefold()),
    )
    out["not_judged"] = sum(1 for cc in ccs if cc.status != "excluded" and cc.priority is None)

    first_msgs = [r for r in rows if r["draft"] is not None]
    out["summary"] = {
        "companies": len(ccs),
        "relevant": len(relevant),
        "people": len(rows),
        "drafts": len(first_msgs),
        "waiting": sum(1 for r in rows if r["status"]["key"] == "waiting"),
        "sent": sum(1 for r in rows if r["status"]["key"] == "sent"),
    }
    return out
