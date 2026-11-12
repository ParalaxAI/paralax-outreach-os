"""The lead timeline in plain English: one sentence per event, repeats collapsed into one line with ×N.

``humanize_timeline(session, items)`` takes ``services.campaigns.lead_timeline`` items (oldest first) and
returns ``TimelineLine`` rows for the template. It only reads. Sentences never carry ids; the raw event (ids,
actor, payload) stays on the line for a "show details" disclosure. Unknown event types fall back to the type
in plain words, so a new event never breaks the page.

Collapsing: an event with the same type, entity and actor as an earlier line, and the same sentence (identical
payloads always give the same sentence), joins that line when it
comes straight after it, or when it happened at the same instant (the queue writes many events with one clock
reading, and same-instant events come back in id order, i.e. shuffled). This keeps old data readable, e.g. the
Market Mapper's merge event that was written dozens of times per company.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import (
    CampaignCompany,
    Company,
    ContactPoint,
    Finding,
    Lead,
    Message,
    Person,
    SendingAccount,
    Suppression,
    User,
)

UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

CHANNELS = {"email": "Email", "whatsapp": "WhatsApp", "linkedin": "LinkedIn", "phone": "Phone", "sms": "SMS"}
PROVIDER_LABELS = {"seed": "seed account", "fake": "test account"}
SCORE_LABELS = {"size": "size", "hard_intent": "hard intent", "soft_intent": "soft intent"}
UNIT_LABELS = {
    "listings_count": "cars listed",
    "branch_count": "branches",
    "store_count": "stores",
    "agents_listed": "agents listed",
    "active_listings": "active listings",
    "practitioners_listed": "practitioners listed",
    "headcount": "staff",
    "fleet_listed": "vehicles in the fleet",
    "fleet_count": "vehicles in the fleet",
    "minutes": "minutes",
}
APPROVAL_KIND_WORDS = {
    "brief": "brief",
    "target_list": "target list",
    "message_sample": "message sample",
    "decision": "agent decision",
    "escalation": "escalation",
    "research_plan": "research plan",
}
DECISION_WORDS = {
    "approved": "approved",
    "rejected": "rejected",
    "changes_requested": "sent back for changes",
}
MERGE_KEY_WORDS = {
    "place_id": "same Google Maps place",
    "phone": "same phone number",
    "domain": "same website",
    "name": "same name",
    "email": "same email address",
}


def words(value: Any) -> str:
    """'do_not_contact' -> 'do not contact'; 'company.mapped' -> 'company mapped'."""
    return str(value or "").replace("_", " ").replace(".", " ").strip()


def title_words(value: Any) -> str:
    """'market_mapper' -> 'Market Mapper'."""
    return " ".join(w[:1].upper() + w[1:] for w in words(value).split())


def channel_label(channel: Any) -> str:
    return CHANNELS.get(str(channel or ""), title_words(channel) or "Message")


def scrub(text: str) -> str:
    """Never show an id in a sentence (they live behind "show details")."""
    return UUID_RE.sub("(id hidden)", text)


def short(text: Any, n: int = 80) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def fmt_num(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


# ------------------------------------------------------------------------------------------ lookups


class Lookups:
    """Names for the ids the events mention, loaded in a few batched reads."""

    def __init__(self, session: Session, items: Sequence[Any]) -> None:
        self.session = session
        ids: set[str] = set()
        mids: set[str] = set()
        uids: set[str] = set()
        lids: set[str] = set()
        for it in items:
            ids.add(it.entity_id)
            p = it.payload or {}
            for k in ("message_id", "lead_id", "campaign_company_id"):
                if isinstance(p.get(k), str):
                    ids.add(p[k])
            if it.entity_type == "message":
                mids.add(it.entity_id)
            if isinstance(p.get("message_id"), str):
                mids.add(p["message_id"])
            if isinstance(p.get("lead_id"), str):
                lids.add(p["lead_id"])
            if it.entity_type == "lead":
                lids.add(it.entity_id)
            if it.actor_type == "user" and it.actor_id:
                uids.add(it.actor_id)

        self.messages = self._by_id(Message, mids)
        aids = {m.sending_account_id for m in self.messages.values() if m.sending_account_id}
        aids |= {
            str((it.payload or {}).get("sending_account_id"))
            for it in items
            if (it.payload or {}).get("sending_account_id")
        }
        self.accounts = self._by_id(SendingAccount, aids)
        self.contact_points = self._by_id(
            ContactPoint, {m.contact_point_id for m in self.messages.values() if m.contact_point_id}
        )
        self.leads = self._by_id(Lead, lids)
        self.people = self._by_id(Person, {lead.person_id for lead in self.leads.values()})
        ccids = {it.entity_id for it in items if it.entity_type == "campaign_company"}
        ccids |= {lead.campaign_company_id for lead in self.leads.values()}
        self.ccs = self._by_id(CampaignCompany, ccids)
        cids = {it.entity_id for it in items if it.entity_type == "company"}
        cids |= {cc.company_id for cc in self.ccs.values()}
        self.companies = self._by_id(Company, cids)
        self.users = self._by_id(User, uids)
        sources = [f"inbound:{mid}" for mid, m in self.messages.items() if m.direction == "in"]
        self.suppressions: dict[str, list[Suppression]] = {}
        if sources:
            for sup in session.scalars(select(Suppression).where(Suppression.source.in_(sources))):
                self.suppressions.setdefault(sup.source.split(":", 1)[1], []).append(sup)
        fids: set[str] = set()
        for cc in self.ccs.values():
            for s in (cc.scores or {}).values():
                if isinstance(s, Mapping):
                    fids |= {str(f) for f in (s.get("finding_ids") or []) if f}
                    if s.get("finding_id"):
                        fids.add(str(s["finding_id"]))
        self.findings = self._by_id(Finding, fids)

    def _by_id(self, model: Any, ids: Iterable[str | None]) -> dict[str, Any]:
        wanted = {i for i in ids if i}
        if not wanted:
            return {}
        return {r.id: r for r in self.session.scalars(select(model).where(model.id.in_(wanted)))}

    # names
    def company_name(self, *, company_id: str | None = None, cc_id: str | None = None) -> str:
        if cc_id and cc_id in self.ccs:
            company_id = self.ccs[cc_id].company_id
        c = self.companies.get(company_id or "")
        return c.name if c is not None else "the company"

    def person_name(self, lead_id: str | None) -> str:
        lead = self.leads.get(lead_id or "")
        person = self.people.get(lead.person_id) if lead is not None else None
        if person is None:
            return "the contact"
        return person.full_name or "the company contact"

    def account_label(self, account_id: str | None) -> str:
        a = self.accounts.get(account_id or "")
        if a is None:
            return "a sending account"
        name = a.display_name or a.address
        kind = PROVIDER_LABELS.get(a.provider)
        return f"{name} ({kind})" if kind else name

    def recipient(self, m: Message | None) -> str:
        if m is None:
            return ""
        cp = self.contact_points.get(m.contact_point_id or "")
        return cp.value_normalized if cp is not None else ""

    def user_name(self, user_id: str) -> str:
        u = self.users.get(user_id)
        return u.name if u is not None else "a team member"


def actor_label(actor_type: str, actor_id: str, lk: Lookups) -> str:
    if actor_type == "user":
        return lk.user_name(actor_id)
    if not actor_id or UUID_RE.search(actor_id):
        return {"agent": "An agent", "system": "System"}.get(actor_type, title_words(actor_type))
    if actor_type == "system":
        return "System" if actor_id == "system" else f"System ({words(actor_id)})"
    return title_words(actor_id)


# ------------------------------------------------------------------------------------------ sentences

Sentence = Callable[[Any, Lookups], str]


def _state_changed(it: Any, lk: Lookups) -> str:
    p = it.payload
    text = f"Status changed from {words(p.get('from')) or '?'} to {words(p.get('to')) or '?'}"
    return f"{text} ({p['reason']})" if p.get("reason") else text


def _message_sent(it: Any, lk: Lookups) -> str:
    p = it.payload
    mid = it.entity_id if it.entity_type == "message" else p.get("message_id")
    m = lk.messages.get(mid or "")
    ch = channel_label(p.get("channel") or (m.channel if m is not None else ""))
    if it.entity_type == "message":
        how = "confirmed by the provider" if p.get("how") == "provider_response" else words(p.get("how"))
        return f"{ch} handed to the provider" + (f" ({how})" if how else "")
    text = f"{ch} sent"
    to = lk.recipient(m)
    if to:
        text += f" to {to}"
    if m is not None and m.sending_account_id:
        text += f" from {lk.account_label(m.sending_account_id)}"
    if m is not None and m.subject:
        text += f': "{short(m.subject, 70)}"'
    return text


def _account_assigned(it: Any, lk: Lookups) -> str:
    p = it.payload
    m = lk.messages.get(it.entity_id)
    ch = channel_label(m.channel if m is not None else "")
    text = f"{ch} assigned to sending account {lk.account_label(p.get('sending_account_id'))}"
    if p.get("headroom") is not None:
        text += f", room for {p['headroom']} more today"
    return text


def _received(it: Any, lk: Lookups) -> str:
    p = it.payload
    mid = p.get("message_id") or ""
    m = lk.messages.get(mid)
    ch = channel_label(p.get("channel") or (m.channel if m is not None else ""))
    text = f"Reply received by {ch.lower() if ch == 'Email' else ch}"
    if m is not None and (m.body or "").strip():
        text += f': "{short(m.body.strip().splitlines()[0], 80)}"'
    sups = lk.suppressions.get(mid) or []
    if sups:
        types = sorted({s.type for s in sups})
        if {"person", "company"} & set(types):
            text += " — suppressed on every channel"
        else:
            text += f" — {', '.join(types)} added to do-not-contact"
    return text


def _drafted(verb: str) -> Sentence:
    def f(it: Any, lk: Lookups) -> str:
        p = it.payload
        m = lk.messages.get(it.entity_id)
        raw = p.get("channel") or (m.channel if m is not None else "")
        noun = "an email" if raw == "email" else f"a {channel_label(raw)} message"
        text = f"Copywriter {verb} {noun}"
        if p.get("step"):
            text += f" (step {words(p['step'])})"
        if m is not None and m.subject:
            text += f': "{short(m.subject, 70)}"'
        return text

    return f


def _scored(it: Any, lk: Lookups) -> str:
    p = it.payload
    name = lk.company_name(cc_id=it.entity_id)
    pr = p.get("priority")
    text = f"Qualifier scored {name} P{pr}" if pr else f"Qualifier scored {name} (no priority)"
    cc = lk.ccs.get(it.entity_id)
    bits: list[str] = []
    for key, label in SCORE_LABELS.items():
        value = p.get(key)
        if not value:
            continue
        reason = ""
        score = (cc.scores or {}).get(key) if cc is not None else None
        if isinstance(score, Mapping):
            fids = list(score.get("finding_ids") or []) + (
                [score["finding_id"]] if score.get("finding_id") else []
            )
            found = [lk.findings[str(fid)] for fid in fids if str(fid) in lk.findings]
            numeric = [f for f in found if f.value_num is not None and f.unit]
            if numeric:
                f = numeric[0]
                reason = f"{fmt_num(f.value_num)} {UNIT_LABELS.get(f.unit, words(f.unit))}"
            elif any((f.text or "").strip() for f in found):
                reason = short(min((f.text for f in found if (f.text or "").strip()), key=len), 60)
        bits.append(f"{label} {value}/3" + (f": {reason}" if reason else ""))
    return text + (f" ({'; '.join(bits)})" if bits else "")


def _excluded(it: Any, lk: Lookups) -> str:
    p = it.payload
    why = p.get("reason") or p.get("why") or p.get("rule") or ""
    return f"Qualifier excluded {lk.company_name(cc_id=it.entity_id)}" + (f": {words(why)}" if why else "")


def _proxy(it: Any, lk: Lookups) -> str:
    p = it.payload
    text = (
        f"Proxy Researcher saved {p.get('created', 0)} new findings for {lk.company_name(cc_id=it.entity_id)}"
    )
    extra = []
    if p.get("evidence"):
        extra.append(f"{p['evidence']} pieces of evidence")
    if p.get("existing"):
        extra.append(f"{p['existing']} already known")
    return text + (f" ({', '.join(extra)})" if extra else "")


def _merge_reason(keys: Sequence[Any]) -> str:
    out: list[str] = []
    for k in keys or []:
        kind, _, val = str(k).partition(":")
        if kind == "distance_m" and val:
            out.append(f"{val} m apart")
        elif kind in MERGE_KEY_WORDS:
            out.append(MERGE_KEY_WORDS[kind])
        elif kind:
            out.append(f"same {words(kind)}")
    return " and ".join(dict.fromkeys(out))


def _merged(it: Any, lk: Lookups) -> str:
    p = it.payload
    merged = list(dict.fromkeys(str(x) for x in (p.get("merged") or [])))
    n = len(merged) or 1
    noun = "listing" if n == 1 else "listings"
    text = f"Market Mapper merged {n} duplicate map {noun} into {lk.company_name(company_id=it.entity_id)}"
    why = _merge_reason(p.get("keys") or [])
    if why:  # the rule code itself stays behind "Details"
        text += f" ({why})"
    return text


def _company_locked(it: Any, lk: Lookups) -> str:
    who = lk.person_name(it.payload.get("lead_id"))
    name = lk.company_name(cc_id=it.entity_id)
    return f"{name} locked: {who} replied, so outreach to everyone else there is paused"


def _gate_blocked(it: Any, lk: Lookups) -> str:
    from paralax.web.approval_views import gate_reason_text

    p = it.payload
    return f"Send blocked. {gate_reason_text(str(p.get('reason') or p.get('gate') or ''))}"


def _handover(it: Any, lk: Lookups) -> str:
    p = it.payload
    ok = "passed" if p.get("passed") else "failed"
    text = f"Handover from {title_words(p.get('from'))} to {title_words(p.get('to'))} {ok}"
    reasons = [words(r) for r in (p.get("reasons") or [])][:3]
    return text + (f": {'; '.join(reasons)}" if reasons and not p.get("passed") else "")


def _approval_requested(it: Any, lk: Lookups) -> str:
    p = it.payload
    kind = APPROVAL_KIND_WORDS.get(p.get("kind"), words(p.get("kind")))
    text = f"Approval requested: {kind}"
    if p.get("kind") == "message_sample" and p.get("sample"):
        text += f" ({p['sample']} of {p.get('batch_size', '?')} messages)"
    if p.get("default_key"):
        text += f" ({words(p['default_key'])})"
    return text


def _approval_decided(it: Any, lk: Lookups) -> str:
    p = it.payload
    kind = APPROVAL_KIND_WORDS.get(p.get("kind"), words(p.get("kind")))
    verdict = DECISION_WORDS.get(p.get("decision"), words(p.get("decision")))
    text = f"{kind[:1].upper()}{kind[1:]} {verdict} by {actor_label(it.actor_type, it.actor_id, lk)}"
    return text + (f': "{short(p["notes"], 80)}"' if p.get("notes") else "")


def _batch(verb: str) -> Sentence:
    def f(it: Any, lk: Lookups) -> str:
        p = it.payload
        text = f"Message batch {verb} by {actor_label(it.actor_type, it.actor_id, lk)}"
        if p.get("jobs_resumed"):
            text += f" ({p['jobs_resumed']} waiting jobs resumed)"
        return text

    return f


def _suppressed(it: Any, lk: Lookups) -> str:
    p = it.payload
    return f"Added to do-not-contact: {words(p.get('type'))} ({words(p.get('reason'))})"


SENTENCES: dict[str, Sentence] = {
    "lead.state_changed": _state_changed,
    "message.sent": _message_sent,
    "message.account_assigned": _account_assigned,
    "message.received": _received,
    "message.bounced": lambda it, lk: (
        f"Message bounced ({words(it.payload.get('status')) or 'no reason given'})"
    ),
    "message.auto_reply": lambda it, lk: "Automatic reply received (out of office or similar)",
    "message.send_failed": lambda it, lk: (
        f"Sending failed ({words(it.payload.get('error')) or 'unknown error'})"
    ),
    "message.send_unknown": lambda it, lk: (
        "Send outcome unknown: it will be checked with the provider, never resent blindly"
    ),
    "meeting.attended": lambda it, lk: "Meeting attended",
    "meeting.no_show": lambda it, lk: "Meeting did not happen",
    "proposal.sent": lambda it, lk: "Proposal sent",
    "deal.won": lambda it, lk: "Deal won",
    "deal.lost": lambda it, lk: "Deal lost",
    "copywriter.message_drafted": _drafted("drafted"),
    "copywriter.message_redrafted": _drafted("rewrote"),
    "copywriter.personal_line_fallback": lambda it, lk: (
        "No personal line in this message: "
        + (it.payload.get("reason") or words(it.payload.get("reason_code")))
    ),
    "qualifier.scored": _scored,
    "qualifier.excluded": _excluded,
    "proxy_research.persisted": _proxy,
    "market_mapper.merged": _merged,
    "market_mapper.dedupe_review": lambda it, lk: (
        f"Market Mapper flagged {lk.company_name(company_id=it.entity_id)} as a possible duplicate for review"
    ),
    "market_mapper.persisted": lambda it, lk: (
        f"Market Mapper added {it.payload.get('companies', '?')} companies to the campaign"
    ),
    "company.locked_by_reply": _company_locked,
    "gate.blocked": _gate_blocked,
    "handover.checked": _handover,
    "report.version_created": lambda it, lk: (
        f"Report Builder created report version {it.payload.get('version', '?')}"
        + (
            f" for {lk.company_name(cc_id=it.payload.get('campaign_company_id'))}"
            if it.payload.get("campaign_company_id")
            else ""
        )
    ),
    "suppression.added": _suppressed,
    "person.erased": lambda it, lk: "Personal data erased on request",
    "approval.requested": _approval_requested,
    "approval.decided": _approval_decided,
    "batch.released": _batch("released"),
    "batch.returned": _batch("sent back to the Copywriter"),
    "target_list.approved": lambda it, lk: (
        f"Target list approved by {actor_label(it.actor_type, it.actor_id, lk)}"
    ),
    "campaign.created": lambda it, lk: f'Campaign "{it.payload.get("name", "")}" created',
    "campaign.activated": lambda it, lk: f"Campaign activated on brief v{it.payload.get('version', '?')}",
    "brief.submitted": lambda it, lk: f"Brief v{it.payload.get('version', '?')} submitted for approval",
    "brief.returned": lambda it, lk: (
        f"Brief v{it.payload.get('version', '?')} returned: it failed validation"
    ),
    "decision.proposed": lambda it, lk: f"Agent proposed a change to {words(it.payload.get('default_key'))}",
    "decision.auto_approved": lambda it, lk: (
        f"Change to {words(it.payload.get('default_key'))} approved by policy"
    ),
    "decision.auto_rejected": lambda it, lk: (
        f"Change to {words(it.payload.get('default_key'))} rejected by policy"
    ),
    "decision.decided": lambda it, lk: f"Agent decision {words(it.payload.get('decision'))}",
    "sending_account.paused": lambda it, lk: (
        f"Sending account paused ({words(it.payload.get('reason')) or 'no reason given'})"
    ),
    "kill_switch.engaged": lambda it, lk: f"Kill switch engaged ({words(it.payload.get('scope'))})",
    "kill_switch.released": lambda it, lk: f"Kill switch released ({words(it.payload.get('scope'))})",
}


def sentence_for(item: Any, lk: Lookups) -> str:
    fn = SENTENCES.get(item.type)
    text = ""
    if fn is not None:
        try:
            text = fn(item, lk)
        except Exception:  # noqa: BLE001 - an odd payload must not break the page; fall back to the type
            text = ""
    if not text:
        t = words(item.type)
        text = t[:1].upper() + t[1:] if t else "Event"
    return scrub(text)


# ------------------------------------------------------------------------------------------ lines


@dataclass
class TimelineLine:
    at: datetime
    last_at: datetime
    sentence: str
    actor: str
    type: str
    events: list[Any] = field(default_factory=list)
    count: int = 1

    @property
    def css(self) -> str:
        return "tl-" + self.type.split(".", 1)[0].replace("_", "-")

    @property
    def actor_in_sentence(self) -> bool:
        return self.sentence.startswith(self.actor)

    def details(self) -> list[dict[str, Any]]:
        """The raw events behind this line for the details disclosure: one record per distinct event (type,
        entity, actor, payload), with every event id that carried it."""
        out: dict[tuple[str, ...], dict[str, Any]] = {}
        for e in self.events:
            k = _key(e)
            rec = out.get(k)
            if rec is None:
                out[k] = {
                    "event_ids": [e.event_id],
                    "at": e.at,
                    "type": e.type,
                    "entity": f"{e.entity_type} {e.entity_id}",
                    "actor": f"{e.actor_type}:{e.actor_id}" if e.actor_id else e.actor_type,
                    "payload": json.dumps(
                        e.payload or {}, ensure_ascii=False, indent=1, sort_keys=True, default=str
                    ),
                }
            else:
                rec["event_ids"].append(e.event_id)
        return list(out.values())


def _key(it: Any) -> tuple[str, ...]:
    payload = json.dumps(it.payload or {}, sort_keys=True, default=str, ensure_ascii=False)
    return (it.type, it.entity_type, it.entity_id, it.actor_type, it.actor_id, payload)


# Events written at the same instant come back in id order (random). Within one instant, show them in the
# order they happen in the pipeline; across instants the time order is kept as is.
TYPE_ORDER = {
    "market_mapper": 10,
    "proxy_research": 20,
    "qualifier": 30,
    "report": 35,
    "copywriter": 40,
    "approval": 45,
    "batch": 46,
    "message.account_assigned": 50,
    "gate.blocked": 55,
    "message.sent": 60,
    "message.received": 60,
    "message.bounced": 60,
    "message.auto_reply": 60,
    "suppression.added": 65,
    "lead.state_changed": 70,
    "meeting": 71,
    "proposal": 72,
    "deal": 73,
    "company.locked_by_reply": 80,
}


def _order(it: Any) -> int:
    return TYPE_ORDER.get(it.type, TYPE_ORDER.get(it.type.split(".", 1)[0], 50))


def humanize_timeline(session: Session, items: Sequence[Any]) -> list[TimelineLine]:
    """Plain-English lines, oldest first. Read only."""
    items = sorted(items, key=lambda it: (it.at, _order(it)))  # stable: keeps the time order
    lk = Lookups(session, items)
    # the outbox's "message.sent" on the message is the same send as the operator's on the lead: fold it in
    sent_on_lead = {
        str(it.payload.get("message_id"))
        for it in items
        if it.type == "message.sent" and it.entity_type == "lead" and it.payload.get("message_id")
    }
    lines: list[TimelineLine] = []
    open_by_key: dict[tuple[str, ...], TimelineLine] = {}
    sent_lines: dict[str, TimelineLine] = {}
    folded: list[Any] = []
    for it in items:
        if it.type == "message.sent" and it.entity_type == "message" and it.entity_id in sent_on_lead:
            target = sent_lines.get(it.entity_id)
            if target is not None:
                target.events.append(it)
            else:
                folded.append(it)
            continue
        # same type, entity and actor, and the same sentence (identical payloads always give the same one)
        sentence = sentence_for(it, lk)
        k = (it.type, it.entity_type, it.entity_id, it.actor_type, it.actor_id, sentence)
        line = open_by_key.get(k)
        if line is not None and (line is lines[-1] or line.last_at == it.at):
            line.count += 1
            line.last_at = it.at
            line.events.append(it)
            continue
        line = TimelineLine(
            at=it.at,
            last_at=it.at,
            sentence=sentence,
            actor=actor_label(it.actor_type, it.actor_id, lk),
            type=it.type,
            events=[it],
        )
        lines.append(line)
        open_by_key[k] = line
        if it.type == "message.sent" and it.entity_type == "lead" and it.payload.get("message_id"):
            mid = str(it.payload["message_id"])
            sent_lines[mid] = line
            line.events.extend(f for f in folded if f.entity_id == mid)
            folded = [f for f in folded if f.entity_id != mid]
    return lines
