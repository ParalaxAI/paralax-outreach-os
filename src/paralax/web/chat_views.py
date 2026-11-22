"""What the agent chats and the live activity feed show (owner, 21 Nov 2026). Read only.

A chat thread mixes, oldest first:
- the owner's messages and the agent's replies (with their action buttons and any note they saved);
- the agent's own progress updates: its events for that campaign, in the timeline's plain sentences;
- at the top, what is waiting on the owner for that agent (agent decisions get Approve / Reject here; other
  approvals link to the Approvals page, where the full item can be read first).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import Approval, Campaign, Decision, Event, OwnerNote
from paralax.db.models.campaigns import listed_campaigns
from paralax.services import agent_chat, office, owner_notes
from paralax.services.activity import activity_engine, recent_lines

UPDATES_LIMIT = 30


@dataclass
class Item:
    at: datetime
    kind: str  # owner | agent | system | update
    who: str
    text: str
    message_id: str = ""
    status: str = ""
    actions: list[dict[str, Any]] = field(default_factory=list)
    note: OwnerNote | None = None
    note_for: str = ""


def campaigns(db: Session) -> list[Campaign]:
    return list(db.scalars(listed_campaigns().order_by(Campaign.created_at.desc())))


def default_campaign_id(db: Session) -> str:
    rows = campaigns(db)
    live = [c for c in rows if (c.status or "") not in ("archived", "closed", "done")]
    pick = live[0] if live else (rows[0] if rows else None)
    return pick.id if pick is not None else ""


def _updates(db: Session, agent: str, campaign_id: str | None) -> list[Item]:
    if not agent:
        return []
    from paralax.services.campaigns import TimelineItem
    from paralax.web.timeline import humanize_timeline

    q = (
        select(Event)
        .where(Event.actor_id.in_(office.actor_ids_for(agent)))
        .order_by(Event.occurred_at.desc(), Event.id.desc())
        .limit(UPDATES_LIMIT)
    )
    if campaign_id:
        q = q.where(Event.campaign_id == campaign_id)
    events = list(reversed(list(db.scalars(q))))
    items = [
        TimelineItem(
            at=e.occurred_at,
            type=e.type,
            entity_type=e.entity_type,
            entity_id=e.entity_id,
            actor_type=e.actor_type,
            actor_id=e.actor_id,
            payload=dict(e.payload or {}),
            event_id=e.id,
        )
        for e in events
    ]
    out = []
    for line in humanize_timeline(db, items):
        text = line.sentence + (f" (×{line.count})" if line.count > 1 else "")
        out.append(Item(at=line.last_at, kind="update", who=agent_chat.first_name(agent), text=text))
    return out


def _waiting(db: Session, agent: str) -> list[dict[str, Any]]:
    """Pending approvals that sit on this agent's desk."""
    if not agent:
        return []
    out = []
    for a in db.scalars(select(Approval).where(Approval.status == "pending").order_by(Approval.created_at)):
        if a.kind == "decision":
            d = db.scalars(select(Decision).where(Decision.approval_id == a.id)).first()
            if d is None or d.agent != agent:
                continue
            key = str(d.default_key or "").split(".", 1)[-1].replace("_", " ")
            text = f"I'd like to change '{key}'" + (f": {d.reasoning}" if d.reasoning else "")
            out.append({"id": a.id, "kind": a.kind, "text": text[:400], "inline": True, "at": a.created_at})
        elif office.APPROVAL_DESK.get(a.kind) == agent:
            out.append(
                {
                    "id": a.id,
                    "kind": a.kind,
                    "text": office.APPROVAL_WORDS.get(a.kind, "Review an item"),
                    "inline": False,
                    "href": f"/approvals?kind={a.kind}",
                    "at": a.created_at,
                }
            )
    return out


def _note_for(note: OwnerNote | None) -> str:
    if note is None:
        return ""
    who = agent_chat.first_name(note.agent) if note.agent else "everyone"
    return f"for {who}, " + ("every campaign" if note.campaign_id is None else "this campaign")


def thread_view(db: Session, agent: str, campaign_id: str | None, now: datetime) -> dict[str, Any]:
    msgs = agent_chat.thread(db, agent, campaign_id)
    note_ids = {m.note_id for m in msgs if m.note_id}
    notes = (
        {n.id: n for n in db.scalars(select(OwnerNote).where(OwnerNote.id.in_(note_ids)))} if note_ids else {}
    )
    items: list[Item] = []
    for m in msgs:
        who = (
            "You" if m.author == "owner" else (agent_chat.speaker(agent) if m.author == "agent" else "System")
        )
        items.append(
            Item(
                at=m.created_at,
                kind=m.author,
                who=who,
                text=m.body,
                message_id=m.id,
                status=m.status,
                actions=list(m.actions or []),
                note=notes.get(m.note_id or ""),
                note_for=_note_for(notes.get(m.note_id or "")),
            )
        )
    items.extend(_updates(db, agent, campaign_id))
    items.sort(key=lambda it: it.at)
    waiting_reply = any(m.author == "owner" and m.status == "waiting" for m in msgs)
    pause = owner_notes.active_pause(db, agent, campaign_id) if agent else None
    if agent:
        active = owner_notes.active_notes(db, agent, campaign_id)
    else:
        q = select(OwnerNote).where(OwnerNote.status == "active")
        if campaign_id:
            q = q.where((OwnerNote.campaign_id == campaign_id) | OwnerNote.campaign_id.is_(None))
        active = list(db.scalars(q.order_by(OwnerNote.created_at)))
    return {
        "agent": agent,
        "speaker": agent_chat.speaker(agent),
        "role": agent_chat.role(agent),
        "campaign_id": campaign_id or "",
        "entries": items[-agent_chat.THREAD_LIMIT :],
        "waiting_reply": waiting_reply,
        "paused": pause is not None,
        "waiting": _waiting(db, agent),
        "notes": [
            {
                "id": n.id,
                "text": n.text,
                "for": agent_chat.first_name(n.agent) if n.agent else "everyone",
                "where": "every campaign" if n.campaign_id is None else "this campaign",
            }
            for n in active
        ],
        "now": now,
    }


def chat_box(db: Session, agent: str, campaign_id: str | None, now: datetime) -> dict[str, Any]:
    """The whole chat (campaign picker, thread, write box)."""
    rows = campaigns(db)
    return {
        **thread_view(db, agent, campaign_id, now),
        "campaigns": [{"id": c.id, "name": c.name} for c in rows],
    }


def activity_view(db: Session, *, agent: str = "", campaign_id: str = "", limit: int = 60) -> dict[str, Any]:
    try:
        eng = activity_engine(db.get_bind())
    except Exception:  # noqa: BLE001
        eng = None
    lines = recent_lines(eng, agent=agent or None, campaign_id=campaign_id or None, limit=limit)
    names = {c.id: c.name for c in campaigns(db)}
    return {
        "lines": [
            {
                **ln,
                "who": agent_chat.first_name(ln["agent"]) if ln.get("agent") else "System",
                "role": agent_chat.role(ln["agent"]) if ln.get("agent") else "",
                "campaign": names.get(ln.get("campaign_id") or "", ""),
            }
            for ln in lines
        ],
        "agent": agent,
        "campaign_id": campaign_id,
        "enabled": eng is not None,
        "agents": [
            {"name": a, "label": f"{agent_chat.first_name(a)} · {agent_chat.role(a)}"}
            for a in office.ALL_AGENTS
        ],
        "campaigns": [{"id": cid, "name": n} for cid, n in names.items()],
    }
