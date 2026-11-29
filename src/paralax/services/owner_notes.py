"""The owner's standing instructions to agents, and pausing an agent (owner, 21 Nov 2026).

Notes. Every AI prompt of an agent job carries the active notes for that agent (or for every agent), in
that campaign (or in every campaign), as an extra block at the end of the system prompt. A note steers the
AI's judgement only: thresholds, scores and rules written in code do not change (a change to one of those
goes through a Gate 4 proposal), and the block says plainly that the locked rules, the evidence rule,
do-not-contact, sending hours, message limits and approvals always win. The send gates enforce those in
code whatever any prompt says.

Pauses. A paused agent's live jobs in that campaign park (``waiting_for = agent_paused:<agent>:<campaign>``)
when they come up, without using an attempt; resuming puts them back in the queue.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import AgentPause, OwnerNote

MAX_NOTES = 12
MAX_NOTE_CHARS = 600

NOTES_HEADER = (
    "Instructions from the owner (Ronit). Follow them exactly wherever they apply to the task; they come "
    "before your playbook's defaults and your own preferences. Only the locked rules come before them: the "
    "evidence rule (every claim must cite a stored finding), do-not-contact, sending hours, message limits "
    "and approvals. If an instruction conflicts with one of those, keep to the rule."
)


# ------------------------------------------------------------------------------------------ notes


def active_notes(session: Session, agent: str, campaign_id: str | None) -> list[OwnerNote]:
    """Notes for this agent (or every agent) in this campaign (or every campaign), oldest first."""
    q = select(OwnerNote).where(
        OwnerNote.status == "active",
        or_(OwnerNote.agent == agent, OwnerNote.agent == ""),
    )
    if campaign_id:
        q = q.where(or_(OwnerNote.campaign_id == campaign_id, OwnerNote.campaign_id.is_(None)))
    else:
        q = q.where(OwnerNote.campaign_id.is_(None))
    with session.no_autoflush:
        return list(session.scalars(q.order_by(OwnerNote.created_at)).all())[-MAX_NOTES:]


def notes_block(notes: list[str]) -> str:
    lines = [f"- {n.strip()[:MAX_NOTE_CHARS]}" for n in notes if n and n.strip()]
    return f"{NOTES_HEADER}\n" + "\n".join(lines) if lines else ""


def add_note(
    session: Session,
    *,
    text: str,
    agent: str,
    campaign_id: str | None,
    user_id: str | None,
    source_message_id: str | None,
    clock: Clock,
    kind: str = "guidance",
    params: dict[str, Any] | None = None,
) -> OwnerNote:
    note = OwnerNote(
        kind=kind,
        params=dict(params or {}),
        text=text.strip()[:MAX_NOTE_CHARS],
        agent=agent or "",
        campaign_id=campaign_id,
        created_by=user_id,
        source_message_id=source_message_id,
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    session.add(note)
    session.flush()
    record_event(
        session,
        entity_type="owner_note",
        entity_id=note.id,
        type="owner_note.added",
        actor_type="user",
        actor_id=user_id or "",
        campaign_id=campaign_id,
        payload={"agent": agent or "all", "text": note.text[:200], "kind": kind},
        clock=clock,
    )
    return note


def withdraw_note(session: Session, note_id: str, *, user_id: str | None, clock: Clock) -> OwnerNote | None:
    note = session.get(OwnerNote, note_id)
    if note is None or note.status != "active":
        return note
    note.status = "withdrawn"
    note.withdrawn_at = clock.now()
    session.flush()
    record_event(
        session,
        entity_type="owner_note",
        entity_id=note.id,
        type="owner_note.withdrawn",
        actor_type="user",
        actor_id=user_id or "",
        campaign_id=note.campaign_id,
        payload={"agent": note.agent or "all"},
        clock=clock,
    )
    return note


class SteeredLLM:
    """The job's LLM with the owner's notes added to every system prompt. ``on_task(task)`` is told each AI
    task's name (the live activity feed). Everything else is the wrapped client's own."""

    def __init__(
        self,
        inner: Any,
        notes: list[str],
        on_task: Callable[[str], None] | None = None,
        *,
        note_ids: list[str] | None = None,
        trail: Any = None,
    ) -> None:
        self._inner = inner
        self._notes = list(notes)
        self._block = notes_block(self._notes)
        self._on_task = on_task
        self._note_ids = list(note_ids or [])
        self._trail = trail  # services.trail.TrailRecorder: one "ai" step per call (agent trail)

    def complete_json(self, task: str, *, system: str, user: str, schema: Any, **kwargs: Any) -> Any:
        if self._on_task is not None:
            try:
                self._on_task(task)
            except Exception:  # noqa: BLE001, S110 - the activity line is best effort
                pass
        guard = getattr(self._trail, "guard", None)
        if guard is not None:
            guard.check()  # read the owner's chat first: a newer instruction restarts the job under it
        if self._block:
            system = f"{system}\n\n{self._block}"
        try:
            out = self._inner.complete_json(task, system=system, user=user, schema=schema, **kwargs)
        except Exception as exc:
            self._trace(task, None, failed=type(exc).__name__)
            raise
        self._trace(task, out)
        return out

    def _trace(self, task: str, reply: Any, failed: str = "") -> None:
        if self._trail is None or not getattr(self._trail, "on", False):
            return
        try:
            seq = self._trail.ai(task, reply, self._note_ids if self._block else [])
            if failed:
                for s in self._trail.steps:
                    if s.seq == seq:
                        s.outcome, s.detail = "failed", failed
        except Exception:  # noqa: BLE001 - the trail never breaks the work
            logging.getLogger(__name__).debug("trail: ai step not recorded", exc_info=True)

    def bind(self, **kwargs: Any) -> SteeredLLM:
        return SteeredLLM(
            self._inner.bind(**kwargs), self._notes, self._on_task, note_ids=self._note_ids, trail=self._trail
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


# ------------------------------------------------------------------------------------------ pauses


def pause_key(agent: str, campaign_id: str | None) -> str:
    return f"agent_paused:{agent}:{campaign_id or '*'}"


def active_pause(session: Session, agent: str, campaign_id: str | None) -> AgentPause | None:
    q = select(AgentPause).where(AgentPause.active.is_(True), AgentPause.agent == agent)
    if campaign_id:
        q = q.where(or_(AgentPause.campaign_id == campaign_id, AgentPause.campaign_id.is_(None)))
    else:
        q = q.where(AgentPause.campaign_id.is_(None))
    with session.no_autoflush:
        return session.scalars(q.order_by(AgentPause.created_at)).first()


def pause_agent(
    session: Session, *, agent: str, campaign_id: str | None, user_id: str | None, reason: str, clock: Clock
) -> AgentPause:
    existing = session.scalars(
        select(AgentPause).where(
            AgentPause.active.is_(True),
            AgentPause.agent == agent,
            AgentPause.campaign_id.is_(None)
            if campaign_id is None
            else AgentPause.campaign_id == campaign_id,
        )
    ).first()
    if existing is not None:
        return existing
    p = AgentPause(
        agent=agent,
        campaign_id=campaign_id,
        reason=reason[:500],
        set_by=user_id,
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    session.add(p)
    session.flush()
    record_event(
        session,
        entity_type="agent",
        entity_id=agent,
        type="agent.paused",
        actor_type="user",
        actor_id=user_id or "",
        campaign_id=campaign_id,
        payload={"reason": reason[:200]},
        clock=clock,
    )
    return p


def resume_agent(
    session: Session, *, agent: str, campaign_id: str | None, user_id: str | None, clock: Clock
) -> int:
    """Lift the pause for this agent in this campaign (``None``: the every-campaign pause). Returns how many
    parked jobs went back into the queue."""
    from paralax.orchestrator.queue import resume_waiting

    found = False
    for p in session.scalars(
        select(AgentPause).where(
            AgentPause.active.is_(True),
            AgentPause.agent == agent,
            AgentPause.campaign_id.is_(None)
            if campaign_id is None
            else AgentPause.campaign_id == campaign_id,
        )
    ):
        p.active = False
        p.released_at = clock.now()
        found = True
    n = resume_waiting(session, pause_key(agent, campaign_id), clock)
    if found or n:
        record_event(
            session,
            entity_type="agent",
            entity_id=agent,
            type="agent.resumed",
            actor_type="user",
            actor_id=user_id or "",
            campaign_id=campaign_id,
            payload={"jobs_released": n},
            clock=clock,
        )
    return n
