"""Chat with the agents (owner, 21 Nov 2026).

The owner writes to one agent (its chat in the agent's panel) or to the whole team (the team chat on
Home), for one campaign or for none. A ``chat.reply`` job answers in the agent's voice with one AI call:

- a short reply (what it is doing, what it will do with the instruction, or why it cannot);
- optionally a standing **note** (saved at once, shown with a Withdraw button), which every later AI prompt
  of that agent (or of every agent) in that campaign carries (``services/owner_notes.py``);
- optionally **actions**, which only run when the owner presses their button: pause or resume an agent,
  redo a company, skip a company, add a company to research.

What the chat can never do: send a message, go live, change an approval, or override a locked rule. Those
paths are not in the action list, and the send gates enforce the rules in code whatever a note says.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.core.ids import new_id
from paralax.db.events import record_event
from paralax.db.models import (
    Brief,
    Campaign,
    CampaignCompany,
    ChatMessage,
    Company,
    Event,
    Job,
    OwnerNote,
)
from paralax.services import owner_notes, steering

log = logging.getLogger(__name__)

MAX_BODY = 4000
THREAD_LIMIT = 80
REPLY_PRIORITY = 10  # ahead of agent work: the owner is waiting

ActionType = Literal[
    "pause_agent", "resume_agent", "redo_company", "skip_company", "add_company", "save_note"
]
ACTION_TYPES: tuple[str, ...] = (
    "pause_agent",
    "resume_agent",
    "redo_company",
    "skip_company",
    "add_company",
    "save_note",
)
NEEDS_CAMPAIGN = {"redo_company", "skip_company", "add_company"}


class ChatError(ValueError):
    pass


# ------------------------------------------------------------------------------------------ who's who


def agents() -> tuple[str, ...]:
    from paralax.services.office import ALL_AGENTS

    return ALL_AGENTS


def first_name(agent: str) -> str:
    from paralax.services.office import FIRST_NAMES

    return FIRST_NAMES.get(agent, "The team")


def role(agent: str) -> str:
    from paralax.services.office import display_name

    return display_name(agent) if agent else "Team"


def speaker(agent: str) -> str:
    """Who answers in a chat: the agent, or Leila (the manager) for the team chat."""
    return first_name(agent) if agent else first_name("analyst")


# ------------------------------------------------------------------------------------------ messages


def post_owner_message(
    session: Session,
    *,
    agent: str,
    campaign_id: str | None,
    body: str,
    user_id: str | None,
    clock: Clock,
    about_company_id: str | None = None,
) -> ChatMessage:
    """Store the owner's message and queue the reply. ``about_company_id`` (from "Tell <agent> something
    about this" on the agent trail): the message is about that company; its name is written into the message
    and the reply sees what the agent did there and why."""
    from paralax.orchestrator.queue import enqueue

    agent = (agent or "").strip()
    if agent and agent not in agents():
        raise ChatError("No such employee.")
    text = (body or "").strip()
    if not text:
        raise ChatError("Write a message first.")
    if campaign_id and session.get(Campaign, campaign_id) is None:
        raise ChatError("No such campaign.")
    about = _about_company(session, campaign_id, about_company_id) if about_company_id else None
    if about is not None:
        text = f"About {about.name}: {text}"
    now = clock.now()
    msg = ChatMessage(
        campaign_id=campaign_id or None,
        agent=agent,
        author="owner",
        user_id=user_id,
        body=text[:MAX_BODY],
        status="waiting",
        created_at=now,
        updated_at=now,
    )
    session.add(msg)
    session.flush()
    enqueue(
        session,
        kind="chat.reply",
        payload={"message_id": msg.id, **({"about_company_id": about.id} if about is not None else {})},
        idempotency_key=f"chat.reply:{msg.id}",
        priority=REPLY_PRIORITY,
        campaign_id=campaign_id or None,
        clock=clock,
    )
    return msg


def thread(
    session: Session, agent: str, campaign_id: str | None, limit: int = THREAD_LIMIT
) -> list[ChatMessage]:
    q = select(ChatMessage).where(ChatMessage.agent == (agent or ""))
    q = q.where(ChatMessage.campaign_id == campaign_id if campaign_id else ChatMessage.campaign_id.is_(None))
    rows = list(
        session.scalars(q.order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()).limit(limit))
    )
    return list(reversed(rows))


def _say(
    session: Session,
    *,
    agent: str,
    campaign_id: str | None,
    body: str,
    clock: Clock,
    author: str = "agent",
    reply_to: str | None = None,
    actions: list[dict[str, Any]] | None = None,
    note_id: str | None = None,
) -> ChatMessage:
    now = clock.now()
    m = ChatMessage(
        campaign_id=campaign_id,
        agent=agent or "",
        author=author,
        body=body[:MAX_BODY],
        reply_to_id=reply_to,
        actions=actions or [],
        note_id=note_id,
        created_at=now,
        updated_at=now,
    )
    session.add(m)
    session.flush()
    return m


def post_update(
    session: Session,
    *,
    agent: str,
    campaign_id: str | None,
    body: str,
    clock: Clock,
) -> ChatMessage | None:
    """An agent tells the owner something in its own chat (a decision it took, how it is ranking, a summary
    it finished). Call it from an after-run hook or a service, inside that job's transaction: agents never
    write during ``run``. The same text in the same chat is posted once (job retries stay quiet)."""
    text = (body or "").strip()[:MAX_BODY]
    if agent not in agents() or not text:
        return None
    q = select(ChatMessage.id).where(
        ChatMessage.agent == agent,
        ChatMessage.author == "agent",
        ChatMessage.body == text,
        ChatMessage.campaign_id == campaign_id if campaign_id else ChatMessage.campaign_id.is_(None),
    )
    if session.scalars(q).first() is not None:
        return None
    return _say(session, agent=agent, campaign_id=campaign_id, body=text, clock=clock)


# ------------------------------------------------------------------------------------------ the AI reply


class ProposedAction(BaseModel):
    type: ActionType
    agent: str = Field(default="", description="the agent this action is for (team chat); empty = this agent")
    company_id: str = Field(default="", description="for redo_company / skip_company: an id from 'companies'")
    name: str = Field(default="", description="for add_company: the company's name")
    website: str = Field(default="", description="for add_company: its website, if the owner gave one")
    reason: str = Field(default="", description="one short line: why, in the owner's words")


class RuleDraft(BaseModel):
    """One instruction the code must enforce (chat steering, owner 30 Nov 2026)."""

    kind: Literal["block_source", "use_source", "skip_company", "method_off", "method_on", "rewrite_drafts"]
    domain: str = Field(default="", description="block_source: the site, e.g. booking.com")
    url: str = Field(default="", description="use_source: the exact page to read instead")
    company_id: str = Field(default="", description="an id from 'companies' when the owner named a company")
    method: str = Field(default="", description="method_off / method_on: a research method name")
    all_campaigns: bool = Field(default=False, description="true only if the owner said every campaign")


class ChatReply(BaseModel):
    reply: str = Field(description="what you say back: plain, short, honest (1 to 5 sentences)")
    note: str = Field(
        default="",
        description=(
            "a standing instruction to remember for later work, rewritten as one clear instruction; empty "
            "when the owner gave none, or when it would break a locked rule"
        ),
    )
    note_agent: str = Field(
        default="", description="team chat only: the agent the note is for; empty = every agent"
    )
    note_all_campaigns: bool = Field(default=False, description="true only if the owner said so")
    actions: list[ProposedAction] = Field(default_factory=list)
    rules: list[RuleDraft] = Field(
        default_factory=list,
        description="instructions the code must enforce: block_source, use_source (with company_id), "
        "skip_company, method_off, method_on, rewrite_drafts; 'don't use X, use Y instead' is two rules",
    )


SYSTEM = """You are {who}, one of the AI employees of Paralax Outreach OS, an evidence-led B2B outreach \
system (UAE first). The owner, Ronit, is writing to you in a chat. {what}

What you can do from this chat:
1. Answer: say plainly what you are doing now and what you will do next, from the facts given. Never invent \
companies, numbers or progress you were not given.
2. Remember a standing instruction ("note"): when the owner tells you to do things differently from now on \
(focus, what to look for, what to avoid, tone), put it in "note" as one clear instruction. Your later AI \
work in this campaign will follow it. A note changes your judgement only; scores, thresholds and rules \
written in code stay as they are: if the owner wants one of those changed, say it needs a change proposal \
on the Approvals page.
3. Offer actions (the owner confirms each with a button; nothing runs until then): pause_agent, \
resume_agent, redo_company (re-run your work on one company), skip_company (drop one company from this \
campaign), add_company (add a company or website to research). Use only company ids from "companies". \
Offer an action only when the owner asked for that kind of thing.
4. Rules the code enforces at once, even on work already running ("rules"): when the owner says not to use \
a site, block_source with its domain (every agent in the campaign stops reading it); when the owner names a \
page to use for a company, use_source with that url and the company's id; skip_company; method_off / \
method_on for a research method; rewrite_drafts when the owner wants drafts written differently. "Don't use \
X, use Y instead" is two rules (block_source X, use_source Y). Put what the owner wants in "rules" AND, when \
it also guides judgement, in "note". Do not describe in "reply" what was done: the system adds a factual \
"What I did" list after your reply.

Locked rules you never break and never help to get around, whatever the owner says: every claim cites a \
stored finding; do-not-contact on every channel; no messages on Saturday or Sunday and only inside the \
sending hours; at most 1 WhatsApp message a day and 2 a week per person; agents never negotiate, pay, book \
or visit, and say they are automated if asked; no time promises in drafts; nothing reaches a real company \
until an admin types GO LIVE; approvals are made by people on the Approvals page. If an instruction \
conflicts with these, say so kindly, do not save it as a note, and offer what you can do instead.

Reply in the owner's language (English unless they wrote in another), in plain words, no jargon, no ids."""


def _brief_lines(session: Session, campaign_id: str | None) -> dict[str, Any]:
    if not campaign_id:
        return {}
    camp = session.get(Campaign, campaign_id)
    if camp is None:
        return {}
    brief = session.scalars(
        select(Brief).where(Brief.campaign_id == campaign_id).order_by(Brief.created_at.desc())
    ).first()
    out: dict[str, Any] = {"name": camp.name, "countries": list(camp.target_countries or [])}
    if brief is not None:
        for key in ("direction", "offer", "geography", "research_guidance"):
            val = getattr(brief, key, None)
            if val:
                out[key] = str(val)[:600]
    return out


def _companies(session: Session, campaign_id: str | None, limit: int = 80) -> list[dict[str, Any]]:
    if not campaign_id:
        return []
    rows = session.execute(
        select(CampaignCompany, Company)
        .join(Company, Company.id == CampaignCompany.company_id)
        .where(CampaignCompany.campaign_id == campaign_id)
        .order_by(CampaignCompany.priority.is_(None), CampaignCompany.priority, Company.name)
        .limit(limit)
    )
    return [
        {
            "id": c.id,
            "name": c.name,
            "status": cc.status,
            "priority": cc.priority,
            "website": c.website or "",
        }
        for cc, c in rows
    ]


def _work(session: Session, agent: str, campaign_id: str | None) -> dict[str, Any]:
    if not agent:
        return {}
    q = select(Job.status, func.count()).where(Job.kind == f"agent.{agent}")
    if campaign_id:
        q = q.where(Job.campaign_id == campaign_id)
    counts = {s: int(n) for s, n in session.execute(q.group_by(Job.status))}
    pause = owner_notes.active_pause(session, agent, campaign_id)
    return {"jobs_by_status": counts, "paused_by_owner": pause is not None}


def _recent_activity(session: Session, agent: str, campaign_id: str | None) -> list[str]:
    from paralax.services.activity import activity_engine, recent_lines

    try:
        eng = activity_engine(session.get_bind())
    except Exception:  # noqa: BLE001
        return []
    lines = recent_lines(eng, agent=agent or None, campaign_id=campaign_id, limit=15)
    return [
        f"{ln['at']:%d %b %H:%M} {first_name(ln['agent'])}: {ln['text']}"
        + (f" ({ln['company']})" if ln.get("company") else "")
        for ln in lines
    ]


def _recent_events(session: Session, agent: str, campaign_id: str | None) -> list[str]:
    from paralax.services.office import actor_ids_for

    q = select(Event).order_by(Event.occurred_at.desc()).limit(12)
    if agent:
        q = q.where(Event.actor_id.in_(actor_ids_for(agent)))
    if campaign_id:
        q = q.where(Event.campaign_id == campaign_id)
    return [
        f"{e.occurred_at:%d %b %H:%M} {e.type} {json.dumps(e.payload or {}, default=str)[:160]}"
        for e in session.scalars(q)
    ]


def _about_company(session: Session, campaign_id: str | None, company_id: str) -> Any:
    """The company a message is about; it must be in the chosen campaign (or in some campaign)."""
    from paralax.db.models import Company

    co = session.get(Company, company_id)
    if co is None:
        raise ChatError("No such company.")
    q = select(CampaignCompany.id).where(CampaignCompany.company_id == co.id)
    if campaign_id:
        q = q.where(CampaignCompany.campaign_id == campaign_id)
    if session.scalar(q.limit(1)) is None:
        raise ChatError("That company is not in this campaign.")
    return co


def _about_facts(session: Session, agent: str, company_id: str) -> dict[str, Any]:
    """What this agent did at the company and why, from the agent trail only (stored, proven causes)."""
    from paralax.db.models import Company
    from paralax.services.trail_view import company_trail

    co = session.get(Company, company_id)
    steps: list[str] = []
    for a in company_trail(session, company_id):
        if agent and a["agent"] != agent:
            continue
        for att in a["attempts"][:2]:
            for st in att["steps"][:15]:
                why = "; ".join(c["text"] for c in st["causes"]) or "no reason recorded"
                steps.append(f"{a['first_name']}: {st['what']} ({st['outcome']}) - why: {why}")
    return {
        "company": co.name if co else "",
        "website": co.website if co else "",
        "what_you_did_there": steps[:30],
    }


def reply_context(session: Session, msg: ChatMessage, about_company_id: str | None = None) -> dict[str, Any]:
    agent, cid = msg.agent, msg.campaign_id
    history = [
        {"from": "owner" if m.author == "owner" else speaker(agent), "text": m.body[:800]}
        for m in thread(session, agent, cid, limit=14)
        if m.id != msg.id and m.body
    ]
    from paralax.services.office import WORK_WORDS

    ctx: dict[str, Any] = {
        "campaign": _brief_lines(session, cid) or "no campaign chosen (applies to every campaign)",
        "your_current_work": _work(session, agent, cid),
        "live_activity": _recent_activity(session, agent, cid),
        "recent_events": _recent_events(session, agent, cid),
        "standing_notes": [n.text for n in owner_notes.active_notes(session, agent, cid)]
        if agent
        else [
            f"{first_name(n.agent) if n.agent else 'everyone'}: {n.text}"
            for n in session.scalars(
                select(OwnerNote).where(OwnerNote.status == "active").order_by(OwnerNote.created_at)
            )
        ][-20:],
        "companies": _companies(session, cid),
        "earlier_in_this_chat": history,
        "owner_message": msg.body,
    }
    if about_company_id:
        ctx["the_owner_is_asking_about"] = _about_facts(session, agent, about_company_id)
    if not agent:
        ctx["team"] = [
            {"agent": a, "name": first_name(a), "role": role(a), "does": WORK_WORDS[a][1]} for a in agents()
        ]
    return ctx


def _system_for(agent: str) -> str:
    from paralax.services.office import WORK_WORDS

    if agent:
        who = f"{first_name(agent)}, the {role(agent)}"
        what = f"Your job: {WORK_WORDS[agent][1]}"
    else:
        who = f"{first_name('analyst')}, the manager who runs the team chat"
        what = (
            "You speak for the whole team: route each instruction to the right agent (set note_agent and "
            "each action's agent from 'team'), or leave note_agent empty when it is for everyone."
        )
    return SYSTEM.format(who=who, what=what)


def _valid_url(url: str) -> str:
    u = (url or "").strip()
    if u and not u.lower().startswith(("http://", "https://")):
        u = "https://" + u
    p = urlparse(u)
    return u if p.scheme in ("http", "https") and p.netloc and "." in p.netloc else ""


def _clean_actions(
    session: Session, msg: ChatMessage, proposed: list[ProposedAction]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cid = msg.campaign_id
    in_campaign = {c["id"]: c for c in _companies(session, cid, limit=10000)} if cid else {}
    camp_words = " in this campaign" if cid else " in every campaign"
    for a in proposed[:4]:
        agent = msg.agent or (a.agent if a.agent in agents() else "")
        params: dict[str, Any] = {"agent": agent, "reason": a.reason[:300]}
        if a.type in NEEDS_CAMPAIGN and not cid:
            continue
        if a.type in ("pause_agent", "resume_agent", "redo_company") and not agent:
            continue
        if a.type == "pause_agent":
            label = f"Pause {first_name(agent)}{camp_words}"
        elif a.type == "resume_agent":
            label = f"Resume {first_name(agent)}{camp_words}"
        elif a.type in ("redo_company", "skip_company"):
            company = in_campaign.get(a.company_id)
            if company is None:
                continue
            params["company_id"] = company["id"]
            params["company"] = company["name"]
            label = (
                f"Redo {company['name']} ({first_name(agent)})"
                if a.type == "redo_company"
                else f"Skip {company['name']} in this campaign"
            )
        elif a.type == "add_company":
            name = a.name.strip()[:200]
            if not name:
                continue
            params["name"] = name
            params["website"] = _valid_url(a.website)
            label = f"Add {name} and research it"
        else:
            continue  # save_note is only offered when the AI could not answer
        out.append(
            {"id": new_id()[:8], "type": a.type, "label": label, "params": params, "status": "proposed"}
        )
    return out


FALLBACK = (
    "I can't think this through right now: the AI service is not answering. Your message is saved here. "
    "If it "
    "is an instruction for later work, I can keep it as a standing note."
)


def answer(
    session: Session, msg: ChatMessage, *, llm: Any, clock: Clock, about_company_id: str | None = None
) -> dict[str, Any]:
    """Write the reply to an owner's message (the ``chat.reply`` job). Idempotent per message."""
    if msg.author != "owner" or msg.status != "waiting":
        return {"skipped": True}
    agent, cid = msg.agent, msg.campaign_id
    try:
        out = llm.complete_json(
            "chat.reply",
            system=_system_for(agent),
            user=json.dumps(reply_context(session, msg, about_company_id), ensure_ascii=False, default=str),
            schema=ChatReply,
            model_tier="fast",
        )
    except Exception as exc:  # noqa: BLE001 - any AI failure gets the honest fallback, never a stuck chat
        log.info("chat.reply: AI unavailable (%s)", type(exc).__name__)
        _say(
            session,
            agent=agent,
            campaign_id=cid,
            body=FALLBACK,
            clock=clock,
            reply_to=msg.id,
            actions=[
                {
                    "id": new_id()[:8],
                    "type": "save_note",
                    "label": "Keep it as a standing note",
                    "params": {"agent": agent, "text": msg.body[: owner_notes.MAX_NOTE_CHARS]},
                    "status": "proposed",
                }
            ],
        )
        msg.status = "answered"
        steering.release_hold(session, msg.id, clock)  # the hold always lifts, also when the AI failed
        return {"fallback": True}

    note_id = None
    did: list[str] = []
    saved: list[Any] = []
    locked = steering.breaks_locked_rule(msg.body)
    if locked:
        did.append(f"Saved nothing: that would break a locked rule ({locked}).")
    else:
        note_agent = agent or (out.note_agent if out.note_agent in agents() else "")
        if out.note.strip() and not steering.breaks_locked_rule(out.note):
            note = owner_notes.add_note(
                session,
                text=out.note,
                agent=note_agent,
                campaign_id=None if (out.note_all_campaigns or not cid) else cid,
                user_id=msg.user_id,
                source_message_id=msg.id,
                clock=clock,
            )
            note_id = note.id
            saved.append(note)
        for draft in out.rules:
            params = steering.validate(session, draft, cid)
            if params is None:
                did.append(f"Not understood, so not saved: {steering.draft_words(draft)}.")
                continue
            saved.append(
                owner_notes.add_note(
                    session,
                    text=steering.rule_text(session, draft.kind, params),
                    agent=note_agent,
                    campaign_id=None if (draft.all_campaigns or not cid) else cid,
                    user_id=msg.user_id,
                    source_message_id=msg.id,
                    clock=clock,
                    kind=draft.kind,
                    params=params,
                )
            )
        did += steering.apply_effects(session, msg, saved, clock)
    actions = _clean_actions(session, msg, out.actions)
    for n in saved:  # work an instruction held back (approved, or over the limit): one button to redo it
        held = (n.params or {}).get("held_redo") or []
        if held:
            actions.append(
                {
                    "id": new_id()[:8],
                    "type": "redo_company",
                    "label": f"Redo these too ({len(held)})",
                    "params": {"note_id": n.id},
                    "status": "proposed",
                }
            )
    body = out.reply.strip() or "Noted."
    if did:
        body += "\n\nWhat I did:\n" + "\n".join(f"- {line}" for line in did)
    _say(
        session,
        agent=agent,
        campaign_id=cid,
        body=body[:MAX_BODY],
        clock=clock,
        reply_to=msg.id,
        actions=actions,
        note_id=note_id,
    )
    msg.status = "answered"
    steering.release_hold(session, msg.id, clock)
    return {
        "note": bool(note_id),
        "rules": [n.kind for n in saved if n.kind != "guidance"],
        "did": did,
        "actions": [a["type"] for a in actions],
    }


# ------------------------------------------------------------------------------------------ actions


def _set_action(msg: ChatMessage, action_id: str, **changes: Any) -> dict[str, Any]:
    acts = [dict(a) for a in (msg.actions or [])]
    hit = None
    for a in acts:
        if a.get("id") == action_id:
            a.update(changes)
            hit = a
    msg.actions = acts  # a new list, so the JSON column is saved
    if hit is None:
        raise ChatError("That button is no longer there.")
    return hit


def run_action(
    session: Session,
    *,
    message_id: str,
    action_id: str,
    decision: str,
    user_id: str | None,
    clock: Clock,
) -> str:
    """The owner pressed an action's button (``decision`` "do" or "decline"). Returns what happened."""
    msg = session.get(ChatMessage, message_id)
    if msg is None:
        raise ChatError("That message is gone.")
    action = next((a for a in (msg.actions or []) if a.get("id") == action_id), None)
    if action is None:
        raise ChatError("That button is no longer there.")
    if action.get("status") != "proposed":
        return "Already handled."
    if decision == "decline":
        _set_action(msg, action_id, status="declined", result="Not done.")
        return "Not done."
    if decision != "do":
        raise ChatError("Unknown choice.")
    p = dict(action.get("params") or {})
    try:
        result = ACTIONS[str(action.get("type"))](session, msg, p, user_id, clock)
    except ChatError as exc:
        _set_action(msg, action_id, status="failed", result=str(exc))
        _say(
            session, agent=msg.agent, campaign_id=msg.campaign_id, body=str(exc), clock=clock, author="system"
        )
        return str(exc)
    _set_action(msg, action_id, status="done", result=result)
    _say(session, agent=msg.agent, campaign_id=msg.campaign_id, body=result, clock=clock, author="system")
    record_event(
        session,
        entity_type="chat_message",
        entity_id=msg.id,
        type="chat.action_done",
        actor_type="user",
        actor_id=user_id or "",
        campaign_id=msg.campaign_id,
        payload={"action": action.get("type"), "params": {k: v for k, v in p.items() if k != "text"}},
        clock=clock,
    )
    return result


def _pause(session: Session, msg: ChatMessage, p: dict[str, Any], user_id: str | None, clock: Clock) -> str:
    agent = p["agent"]
    owner_notes.pause_agent(
        session,
        agent=agent,
        campaign_id=msg.campaign_id,
        user_id=user_id,
        reason=p.get("reason", ""),
        clock=clock,
    )
    where = "this campaign" if msg.campaign_id else "every campaign"
    return f"Paused {first_name(agent)} in {where}. New work waits until you resume it."


def _resume(session: Session, msg: ChatMessage, p: dict[str, Any], user_id: str | None, clock: Clock) -> str:
    agent = p["agent"]
    n = owner_notes.resume_agent(
        session, agent=agent, campaign_id=msg.campaign_id, user_id=user_id, clock=clock
    )
    return f"Resumed {first_name(agent)}. {n} waiting job{'' if n == 1 else 's'} went back into the queue."


def _cc(session: Session, campaign_id: str | None, company_id: str) -> CampaignCompany:
    cc = session.scalars(
        select(CampaignCompany).where(
            CampaignCompany.campaign_id == campaign_id, CampaignCompany.company_id == company_id
        )
    ).first()
    if cc is None:
        raise ChatError("That company is not in this campaign.")
    return cc


def _redo(session: Session, msg: ChatMessage, p: dict[str, Any], user_id: str | None, clock: Clock) -> str:
    from paralax.orchestrator.queue import enqueue

    if p.get("note_id"):  # chat steering: "redo these too", the work an instruction held back
        return _redo_held(session, msg, p, user_id, clock)

    agent, company_id = p["agent"], p["company_id"]
    _cc(session, msg.campaign_id, company_id)
    last = session.scalars(
        select(Job)
        .where(
            Job.kind == f"agent.{agent}",
            Job.campaign_id == msg.campaign_id,
            Job.company_id == company_id,
        )
        .order_by(Job.created_at.desc())
    ).first()
    if last is None:
        raise ChatError(f"{first_name(agent)} has not worked on {p.get('company', 'that company')} yet.")
    if last.status in ("queued", "running", "waiting"):
        return f"{first_name(agent)} is already on {p.get('company', 'it')}."
    payload = dict(last.payload or {})
    payload.pop("mode", None)  # always live
    enqueue(
        session,
        kind=last.kind,
        payload=payload,
        idempotency_key=f"chat.redo:{last.id}:{msg.id}:{clock.now().isoformat()}",
        campaign_id=last.campaign_id,
        company_id=last.company_id,
        lead_id=last.lead_id,
        priority=50,
        clock=clock,
    )
    return (
        f"{first_name(agent)} will redo {p.get('company', 'it')} now. "
        "Steps that already ran after it are not "
        "redone on their own."
    )


def _skip(session: Session, msg: ChatMessage, p: dict[str, Any], user_id: str | None, clock: Clock) -> str:
    cc = _cc(session, msg.campaign_id, p["company_id"])
    cc.status = "excluded"
    cc.in_approved_target_list = False  # the approvals send gate then blocks every message to them
    scores = dict(cc.scores or {})
    scores["owner_skip"] = {"reason": p.get("reason", ""), "at": clock.now().isoformat(), "by": user_id}
    cc.scores = scores
    cancelled = 0
    for j in session.scalars(
        select(Job).where(
            Job.campaign_id == msg.campaign_id,
            Job.company_id == cc.company_id,
            Job.status.in_(("queued", "waiting")),
        )
    ):
        if j.kind.startswith(("agent.", "pipeline.")):
            j.status = "cancelled"
            j.waiting_for = None
            cancelled += 1
    record_event(
        session,
        entity_type="campaign_company",
        entity_id=cc.id,
        type="company.skipped_by_owner",
        actor_type="user",
        actor_id=user_id or "",
        campaign_id=msg.campaign_id,
        payload={"reason": p.get("reason", "")[:200], "jobs_cancelled": cancelled},
        clock=clock,
    )
    return (
        f"Skipped {p.get('company', 'the company')}: no more research or messages for them in this campaign."
    )


def _add_company(
    session: Session, msg: ChatMessage, p: dict[str, Any], user_id: str | None, clock: Clock
) -> str:
    from paralax.orchestrator import pipeline
    from paralax.services.research_plans import proxy_input, research_gate

    cid = msg.campaign_id
    camp = session.get(Campaign, cid) if cid else None
    if camp is None:
        raise ChatError("Choose a campaign first.")
    name = str(p.get("name", "")).strip()
    for _cc, c in session.execute(
        select(CampaignCompany, Company)
        .join(Company, Company.id == CampaignCompany.company_id)
        .where(CampaignCompany.campaign_id == cid)
    ):
        if c.name.casefold() == name.casefold():
            return f"{c.name} is already in this campaign."
    website = str(p.get("website") or "")
    domain = urlparse(website).netloc.lower().removeprefix("www.") if website else ""
    company = Company(
        name=name,
        website=website,
        normalized_domain=domain or None,
        country=(list(camp.target_countries or []) or ["AE"])[0],
        sources=[{"type": "owner_chat", "by": user_id, "at": clock.now().isoformat()}],
    )
    session.add(company)
    session.flush()
    industry_id = session.scalar(
        select(CampaignCompany.industry_id)
        .where(CampaignCompany.campaign_id == cid, CampaignCompany.industry_id.is_not(None))
        .group_by(CampaignCompany.industry_id)
        .order_by(func.count().desc())
        .limit(1)
    )
    cc = CampaignCompany(
        campaign_id=cid,
        company_id=company.id,
        industry_id=industry_id,
        status="mapped",
        scores={"source": "owner_chat"},
    )
    session.add(cc)
    session.flush()
    record_event(
        session,
        entity_type="campaign_company",
        entity_id=cc.id,
        type="company.added_by_owner",
        actor_type="user",
        actor_id=user_id or "",
        campaign_id=cid,
        payload={"name": name, "website": website},
        clock=clock,
    )
    gate = research_gate(session, cid)
    if gate.hold:
        return f"Added {name}. Research starts once the research plan is approved."
    inp, key = proxy_input(gate.plan, cc.id)
    pipeline._agent_job(  # noqa: SLF001 - the pipeline's own job helper (same keys as every company)
        session, "proxy_researcher", inp, key=key, clock=clock, campaign_id=cid, company_id=company.id
    )
    pipeline._schedule_research_check(session, cid, clock)  # noqa: SLF001
    return f"Added {name}. {first_name('proxy_researcher')} is researching it now."


def _save_note(
    session: Session, msg: ChatMessage, p: dict[str, Any], user_id: str | None, clock: Clock
) -> str:
    text = str(p.get("text") or "").strip()
    if not text:
        raise ChatError("There is nothing to save.")
    note = owner_notes.add_note(
        session,
        text=text,
        agent=str(p.get("agent") or ""),
        campaign_id=msg.campaign_id,
        user_id=user_id,
        source_message_id=msg.reply_to_id,
        clock=clock,
    )
    msg.note_id = note.id
    return "Kept as a standing note."


def _redo_held(
    session: Session, msg: ChatMessage, p: dict[str, Any], user_id: str | None, clock: Clock
) -> str:
    """Chat steering: redo the work an instruction held back (already approved, or over the auto limit)."""
    from paralax.orchestrator.queue import enqueue
    from paralax.services.steering_effects import _last_job

    note = session.get(OwnerNote, str(p.get("note_id") or ""))
    if note is None or note.status != "active" or not note.campaign_id:
        raise ChatError("That instruction is no longer active.")
    n = 0
    for agent, company_id in (note.params or {}).get("held_redo") or []:
        last = _last_job(session, agent, note.campaign_id, company_id)
        if last is None or last.status in ("queued", "running", "waiting"):
            continue
        payload = {k: v for k, v in (last.payload or {}).items() if k != "mode"}
        payload["steer"] = note.id
        enqueue(
            session,
            kind=last.kind,
            payload=payload,
            idempotency_key=f"chat.steer.held:{note.id}:{last.id}",
            campaign_id=note.campaign_id,
            company_id=company_id,
            lead_id=last.lead_id,
            priority=50,
            clock=clock,
        )
        n += 1
    return f"Redoing {n} more piece(s) of work under your instruction."


def session_company(session: Session, company_id: str) -> Any:
    from paralax.db.models import Company

    return session.get(Company, company_id)


def skip_company_now(
    session: Session,
    msg: ChatMessage,
    company_id: str,
    user_id: str | None,
    clock: Clock,
    *,
    reason: str = "",
) -> str:
    """Chat steering: a skip_company rule applies at once (the same path as the skip button)."""
    return _skip(session, msg, {"company_id": company_id, "reason": reason[:200]}, user_id, clock)


ACTIONS: dict[str, Callable[[Session, ChatMessage, dict[str, Any], str | None, Clock], str]] = {
    "pause_agent": _pause,
    "resume_agent": _resume,
    "redo_company": _redo,
    "skip_company": _skip,
    "add_company": _add_company,
    "save_note": _save_note,
}
