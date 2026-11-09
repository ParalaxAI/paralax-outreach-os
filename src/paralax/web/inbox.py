"""The Replies inbox: every inbound reply across email, WhatsApp and LinkedIn, in plain words.

Read side: one conversation per lead (a person in a campaign), latest reply first, with the Conversation
Manager's reading of the reply (``Message.gate_results["conversation_manager"]`` and its
``conversation.classified`` event), what it did (the reply it queued, the HumanTask it opened) and whether the
person opted out (suppression).

Write side: the owner's answer becomes an outbound ``Message`` (``is_reply``, the thread's own account and
contact point, status approved) plus a ``message.send`` job. Nothing is sent from here: every send gate and
the outbox run when the job runs. Answering closes the conversation's open reply tasks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import (
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Event,
    HumanTask,
    Lead,
    Message,
    Person,
    SendingAccount,
)
from paralax.domain.suppression import is_suppressed

CM = "conversation_manager"
INBOX = "inbox"  # Message.gate_results key for answers written on this page
MAX_REPLY_CHARS = 5000
CHANNELS = {"email": "Email", "whatsapp": "WhatsApp", "linkedin": "LinkedIn"}
HIDDEN_OUT = ("draft", "checked", "in_sample")  # never left the drafting stage: not part of the conversation

# The Conversation Manager's label, in the owner's words.
LABEL_WORDS = {
    "opt_out": "Asked us to stop",
    "complaint": "Complained",
    "bot_question": "Asked if this is a bot",
    "meeting_request": "Wants a meeting",
    "positive": "Interested",
    "question": "Asked a question",
    "objection": "Raised an objection",
    "referral": "Pointed us to someone else",
    "wrong_person": "Says we have the wrong person",
    "not_now": "Not now, maybe later",
    "not_interested": "Not interested",
    "auto_reply": "Automatic reply (out of office)",
    "unclear": "Not clear what they mean",
}
# Why a reply was handed to a person (defaults.yaml handover.reasons), in the owner's words.
REASON_WORDS = {
    "pricing": "Asked about price",
    "negotiation": "Wants to negotiate",
    "legal_or_regulator": "Mentioned a lawyer or a regulator",
    "personal_data_request": "Asked about their personal data",
    "complaint": "Complained",
    "bot_question": "Asked if this is a bot",
    "visit_request": "Wants to meet in person",
    "meeting_request_no_link": "Wants a meeting (no booking link set)",
    "finding_disputed": "Disputes what we said about them",
    "outside_evidence": "Asked something we have no evidence for",
    "report_change_request": "Wants changes to their report",
    "possible_false_opt_out": "May have asked us to stop (not certain)",
    "sarcasm_suspected": "May be sarcastic",
    "low_confidence": "The agent was not sure what they meant",
    "unsupported_language": "Wrote in a language we don't handle",
    "unsupported_media": "Sent a voice note, picture or file",
    "banned_account_thread": "Wrote to one of our accounts that is blocked",
    "stop_rule": "Several automatic replies without progress",
}
# Reasons that say more about the reply than the label does ("question" + "pricing" -> "Asked about price").
TOPIC_REASONS = (
    "pricing",
    "negotiation",
    "legal_or_regulator",
    "personal_data_request",
    "visit_request",
    "meeting_request_no_link",
    "finding_disputed",
    "report_change_request",
    "possible_false_opt_out",
)
# The automatic reply the Conversation Manager queued, by kind.
REPLY_KIND_WORDS = {
    "holding_line": "Sent a holding reply",
    "bot_disclosure": "Said who we are (a real team, not a bot)",
    "booking_link": "Sent the booking link",
    "thanks": "Thanked them",
    "thanks_optional_why": "Thanked them",
    "ask_who": "Asked who the right person is",
    "when_suits_you": "Asked what time suits them",
    "confirm_date": "Confirmed when we will follow up",
}
OUT_STATUS_WORDS = {
    "approved": "waiting to send",
    "scheduled": "waiting to send",
    "sending": "sending now",
    "sent": "sent",
    "delivered": "delivered",
    "blocked": "stopped by a safety check, not sent",
    "failed": "did not go through",
    "bounced": "bounced",
}
SUPPRESSION_WORDS = {
    "opt_out": "asked us to stop",
    "complaint": "complained",
    "blocked": "blocked us",
    "reported": "reported us",
    "manual": "was added to Do not contact by hand",
    "erasure": "asked us to delete their data",
}


def channel_label(channel: str | None) -> str:
    return CHANNELS.get(str(channel or ""), str(channel or "Message").replace("_", " ").capitalize())


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def message_time(m: Message) -> datetime | None:
    if m.direction == "in":
        return _aware(m.received_at or m.created_at)
    return _aware(m.sent_at or m.created_at)


def reading_of(label: str | None, reasons: list[str]) -> str:
    """'question' + ['pricing'] -> 'Asked about price'. No label yet -> 'Not read by the agent yet'."""
    for r in reasons:
        if r in TOPIC_REASONS:
            return REASON_WORDS[r]
    if label:
        return LABEL_WORDS.get(label, label.replace("_", " ").capitalize())
    return "Not read by the agent yet"


def suppression_words(matches: list[str]) -> str:
    """['suppressed:person:opt_out', ...] -> 'asked us to stop'."""
    seen: list[str] = []
    for m in matches:
        reason = m.rsplit(":", 1)[-1]
        w = SUPPRESSION_WORDS.get(reason, reason.replace("_", " "))
        if w not in seen:
            seen.append(w)
    return " and ".join(seen) or "is on the Do not contact list"


@dataclass
class Conversation:
    lead: Lead
    person: Person | None
    company: Company | None
    campaign: Campaign | None
    latest_in: Message
    channels: list[str]
    label: str | None
    confidence: float | None
    reasons: list[str]
    reading: str
    action: str
    action_kind: str  # opted_out | waiting | auto | answered | none | unread
    open_tasks: list[HumanTask]
    opted_out: bool
    blocked_why: str  # why it cannot be answered, in plain words ("" = can be answered)
    suppression: list[str] = field(default_factory=list)

    @property
    def needs_me(self) -> bool:
        return bool(self.open_tasks) and not self.opted_out

    @property
    def name(self) -> str:
        return (self.person.full_name if self.person and self.person.full_name else "") or "(company contact)"

    @property
    def channel(self) -> str:
        return self.latest_in.channel


def _classified_events(db: Session, lead_ids: list[str]) -> dict[str, dict[str, Any]]:
    """inbound message id -> the payload of its ``conversation.classified`` event."""
    out: dict[str, dict[str, Any]] = {}
    if not lead_ids:
        return out
    for ev in db.scalars(
        select(Event).where(
            Event.type == "conversation.classified",
            Event.entity_type == "lead",
            Event.entity_id.in_(lead_ids),
        )
    ):
        mid = (ev.payload or {}).get("message_id")
        if mid:
            out[str(mid)] = dict(ev.payload or {})
    return out


def blocked_reason(
    db: Session, lead: Lead, person: Person | None, company: Company | None
) -> tuple[str, list[str]]:
    """Why this person cannot be answered, in plain words, and the raw suppression matches."""
    if person is None:
        return "We no longer have this person's details.", []
    if person.erased_at is not None:
        return "This person asked us to delete their data, so we can't write to them again.", []
    values = [
        (cp.channel, cp.value_normalized)
        for cp in db.scalars(select(ContactPoint).where(ContactPoint.person_id == person.id))
        if cp.value_normalized and cp.channel in ("email", "whatsapp", "phone", "linkedin")
    ]
    if person.profile_url and "linkedin" in person.profile_url.lower():
        values.append(("linkedin", person.profile_url))
    try:
        matches = is_suppressed(
            db,
            person_id=person.id,
            company_id=company.id if company is not None else None,
            contact_values=values,
        )
    except ValueError:  # an unknown contact type: fail closed
        return "We can't check the Do not contact list for this person, so answering is switched off.", []
    if matches:
        return (
            f"This person {suppression_words(matches)}, so they are on the Do not contact list and nothing "
            "can be sent to them on any channel.",
            matches,
        )
    if lead.state == "do_not_contact":
        return "This person is marked Do not contact, so nothing can be sent to them.", []
    return "", []


def _action(
    marker: dict[str, Any],
    reply: Message | None,
    answered: Message | None,
    open_tasks: list[HumanTask],
    opted_out: bool,
    label: str | None,
) -> tuple[str, str]:
    if opted_out or label in ("opt_out", "complaint"):
        if label == "complaint":
            return "Complained: blocked everywhere", "opted_out"
        return "Opted out: blocked everywhere", "opted_out"
    if answered is not None:
        return f"You answered ({OUT_STATUS_WORDS.get(answered.status, answered.status)})", "answered"
    auto = ""
    if reply is not None:
        kind = str((((reply.gate_results or {}).get(CM)) or {}).get("kind") or "")
        auto = REPLY_KIND_WORDS.get(kind, "Replied automatically")
        if reply.status == "blocked":
            auto += " (stopped by a safety check)"
    if open_tasks:
        return (f"{auto}; waiting for you" if auto else "Waiting for you"), "waiting"
    if auto:
        return auto, "auto"
    if not marker:
        return "Not read by the agent yet", "unread"
    return "No reply needed", "none"


def load_conversations(db: Session, *, limit: int = 300) -> list[Conversation]:
    """One conversation per lead that has written to us, latest reply first."""
    inbound = db.scalars(
        select(Message).where(Message.direction == "in").order_by(Message.created_at.desc()).limit(2000)
    ).all()
    by_lead: dict[str, list[Message]] = {}
    for m in inbound:
        by_lead.setdefault(m.lead_id, []).append(m)
    lead_ids = list(by_lead)
    events = _classified_events(db, lead_ids)
    tasks: dict[str, list[HumanTask]] = {}
    if lead_ids:
        for t in db.scalars(
            select(HumanTask)
            .where(HumanTask.lead_id.in_(lead_ids), HumanTask.status == "open")
            .order_by(HumanTask.created_at)
        ):
            tasks.setdefault(str(t.lead_id), []).append(t)
    outs: dict[str, list[Message]] = {}
    if lead_ids:
        for m in db.scalars(select(Message).where(Message.lead_id.in_(lead_ids), Message.direction == "out")):
            outs.setdefault(m.lead_id, []).append(m)

    convs: list[Conversation] = []
    for lead_id, msgs in by_lead.items():
        lead = db.get(Lead, lead_id)
        if lead is None:
            continue
        msgs.sort(key=lambda m: (message_time(m) or datetime.min.replace(tzinfo=UTC), m.id), reverse=True)
        convs.append(_build(db, lead, msgs, events, tasks.get(lead_id, []), outs.get(lead_id, [])))
    convs.sort(key=lambda c: message_time(c.latest_in) or datetime.min.replace(tzinfo=UTC), reverse=True)
    return convs[:limit]


def _build(
    db: Session,
    lead: Lead,
    inbound_newest_first: list[Message],
    events: dict[str, dict[str, Any]],
    open_tasks: list[HumanTask],
    outs: list[Message],
) -> Conversation:
    person = db.get(Person, lead.person_id)
    cc = db.get(CampaignCompany, lead.campaign_company_id)
    company = db.get(Company, cc.company_id) if cc is not None else None
    campaign = db.get(Campaign, lead.campaign_id)
    latest = inbound_newest_first[0]
    marker = ((latest.gate_results or {}).get(CM)) or {}
    ev = events.get(latest.id) or {}
    label = marker.get("label") or ev.get("label")
    confidence = marker.get("confidence", ev.get("confidence"))
    reasons = [str(r) for r in (ev.get("handover_reasons") or [])]
    reply_id = marker.get("reply_message_id") or ev.get("reply_message_id")
    reply = db.get(Message, reply_id) if reply_id else None
    answered = None
    for m in outs:
        meta = ((m.gate_results or {}).get(INBOX)) or {}
        if meta.get("in_reply_to") == latest.id and (
            answered is None
            or (message_time(m) or latest.created_at) > (message_time(answered) or latest.created_at)
        ):
            answered = m
    why, matches = blocked_reason(db, lead, person, company)
    opted_out = bool(why)
    action, action_kind = _action(marker, reply, answered, open_tasks, opted_out, label)
    channels = sorted(
        {m.channel for m in inbound_newest_first},
        key=lambda c: list(CHANNELS).index(c) if c in CHANNELS else 9,
    )
    return Conversation(
        lead=lead,
        person=person,
        company=company,
        campaign=campaign,
        latest_in=latest,
        channels=channels,
        label=label,
        confidence=confidence if isinstance(confidence, (int, float)) else None,
        reasons=reasons,
        reading=reading_of(label, reasons),
        action=action,
        action_kind=action_kind,
        open_tasks=open_tasks,
        opted_out=opted_out,
        blocked_why=why,
        suppression=matches,
    )


def load_conversation(db: Session, lead_id: str) -> Conversation | None:
    lead = db.get(Lead, lead_id)
    if lead is None:
        return None
    inbound = list(db.scalars(select(Message).where(Message.lead_id == lead.id, Message.direction == "in")))
    if not inbound:
        return None
    inbound.sort(key=lambda m: (message_time(m) or datetime.min.replace(tzinfo=UTC), m.id), reverse=True)
    tasks = list(
        db.scalars(
            select(HumanTask)
            .where(HumanTask.lead_id == lead.id, HumanTask.status == "open")
            .order_by(HumanTask.created_at)
        )
    )
    outs = list(db.scalars(select(Message).where(Message.lead_id == lead.id, Message.direction == "out")))
    return _build(db, lead, inbound, _classified_events(db, [lead.id]), tasks, outs)


def thread_lines(db: Session, lead_id: str) -> list[dict[str, Any]]:
    """The whole conversation, oldest first, every channel, with who wrote each of our messages."""
    events = _classified_events(db, [lead_id])
    lines: list[dict[str, Any]] = []
    for m in db.scalars(select(Message).where(Message.lead_id == lead_id)):
        if m.direction == "out" and m.status in HIDDEN_OUT:
            continue
        gr = m.gate_results or {}
        if m.direction == "in":
            marker = gr.get(CM) or {}
            ev = events.get(m.id) or {}
            label = marker.get("label") or ev.get("label")
            reasons = [str(r) for r in (ev.get("handover_reasons") or [])]
            who, note = "They wrote", reading_of(label, reasons)
        else:
            if gr.get(INBOX):
                who = "You answered"
            elif gr.get(CM):
                who = "The agent replied"
            else:
                who = "We wrote"
            note = OUT_STATUS_WORDS.get(m.status, m.status.replace("_", " "))
        lines.append(
            {
                "message": m,
                "at": message_time(m),
                "who": who,
                "note": note,
                "channel": channel_label(m.channel),
                "incoming": m.direction == "in",
            }
        )
    lines.sort(key=lambda x: (x["at"] or datetime.min.replace(tzinfo=UTC), x["message"].id))
    return lines


def suggested_draft(task: HumanTask | None) -> str:
    """The Conversation Manager's suggested reply stored in its handover task, if any (never sent)."""
    if task is None:
        return ""
    marker = "Suggested reply (not sent): "
    text = task.reason or ""
    i = text.find(marker)
    if i < 0:
        return ""
    draft = text[i + len(marker) :]
    j = draft.find("\nClassifier reasoning:")
    draft = (draft if j < 0 else draft[:j]).strip()
    return "" if draft == "(write one)" else draft


def task_reasons(task: HumanTask) -> list[str]:
    """The handover reasons named on the task's first line, in plain words."""
    first = (task.reason or "").split("\n", 1)[0]
    prefix = "Conversation Manager handover:"
    if not first.startswith(prefix):
        return []
    codes = [c.strip() for c in first[len(prefix) :].split(",") if c.strip()]
    return [REASON_WORDS.get(c, c.replace("_", " ").capitalize()) for c in codes]


# ------------------------------------------------------------------------------------------ writing


class CannotAnswer(Exception):
    """The answer was not queued; the message is plain English for the owner."""


def _thread_account(db: Session, inbound: Message) -> SendingAccount | None:
    """The account that holds this thread (CM-045), as the Conversation Manager picks it."""
    from paralax.agents.conversation_manager.record import thread_account

    return thread_account(db, inbound)


def queue_answer(db: Session, *, lead_id: str, body: str, user: Any, clock: Clock) -> Message:
    """The owner's answer as an approved outbound reply + a ``message.send`` job (never a direct send)."""
    from paralax.orchestrator.queue import enqueue

    text = (body or "").strip()
    if not text:
        raise CannotAnswer("Write your answer first.")
    if len(text) > MAX_REPLY_CHARS:
        raise CannotAnswer(f"Your answer is too long (at most {MAX_REPLY_CHARS} characters).")
    conv = load_conversation(db, lead_id)
    if conv is None:
        raise CannotAnswer("That conversation no longer exists.")
    if conv.blocked_why:
        raise CannotAnswer(f"Not sent. {conv.blocked_why}")
    inbound = conv.latest_in
    account = _thread_account(db, inbound)
    cp_id = inbound.contact_point_id
    if cp_id is None and conv.person is not None:
        cp = db.scalars(
            select(ContactPoint)
            .where(ContactPoint.person_id == conv.person.id, ContactPoint.channel == inbound.channel)
            .order_by(ContactPoint.created_at)
        ).first()
        cp_id = cp.id if cp is not None else None
    subject = ""
    if inbound.channel == "email":
        subject = inbound.subject or ""
        if subject and not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
    msg = Message(
        lead_id=conv.lead.id,
        channel=inbound.channel,
        direction="out",
        sending_account_id=account.id if account is not None else None,
        contact_point_id=cp_id,
        thread_id=inbound.thread_id,
        subject=subject[:300],
        body=text,
        language=(inbound.language or (conv.person.language_pref if conv.person else "") or "en")[:8],
        status="approved",
        is_first_touch=False,
        linkedin_kind="message" if inbound.channel == "linkedin" else "",
    )
    task_ids = [t.id for t in conv.open_tasks]
    msg.gate_results = {
        "is_reply": True,
        INBOX: {"by_user": user.id, "in_reply_to": inbound.id, "task_ids": task_ids},
    }
    db.add(msg)
    db.flush()
    enqueue(
        db,
        kind="message.send",
        payload={"message_id": msg.id},
        idempotency_key=f"message.send:{msg.id}",
        run_after=clock.now(),
        campaign_id=conv.lead.campaign_id,
        lead_id=conv.lead.id,
        company_id=conv.company.id if conv.company is not None else None,
        clock=clock,
    )
    record_event(
        db,
        entity_type="lead",
        entity_id=conv.lead.id,
        type="inbox.reply_queued",
        actor_type="user",
        actor_id=user.id,
        campaign_id=conv.lead.campaign_id,
        payload={"message_id": msg.id, "in_reply_to": inbound.id, "channel": inbound.channel},
        clock=clock,
    )
    for t in conv.open_tasks:
        close_task(
            db, t, status="done", user=user, clock=clock, note=f"Answered from the Replies page ({msg.id})"
        )
    db.flush()
    return msg


def close_task(db: Session, task: HumanTask, *, status: str, user: Any, clock: Clock, note: str = "") -> None:
    if status not in ("done", "dismissed"):
        raise CannotAnswer("Unknown choice.")
    if task.status != "open":
        return
    task.status = status
    task.assigned_to = task.assigned_to or user.id
    task.result = (note or f"Marked {status} from the Replies page")[:2000]
    record_event(
        db,
        entity_type="human_task",
        entity_id=task.id,
        type=f"task.{status}",
        actor_type="user",
        actor_id=user.id,
        campaign_id=task.campaign_id,
        payload={"lead_id": task.lead_id, "kind": task.kind},
        clock=clock,
    )
