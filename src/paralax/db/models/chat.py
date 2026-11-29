"""Talking to the agents (owner, 21 Nov 2026).

- ``ChatMessage``: one line in a chat. A chat is one agent (``agent``) or the team chat (``agent == ""``),
  for one campaign (``campaign_id``) or for none. The owner writes, the agent replies; a reply can carry
  proposed actions that only run when the owner presses their button.
- ``OwnerNote``: a standing instruction the owner gave in a chat. Every later AI prompt of the agent it is
  for (or of every agent) in that campaign (or in every campaign) carries it, until it is withdrawn. Notes
  never override the locked rules: the gates are code.
- ``AgentPause``: the owner paused one agent in one campaign (or in every campaign). Its jobs wait until it
  is resumed.
- ``ActivityLine``: one live "what I am doing" line (which website, which map search, which AI task). Best
  effort and short-lived: see ``services/activity.py``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class ChatMessage(IdMixin, TimestampMixin, Base):
    __tablename__ = "chat_messages"
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    agent: Mapped[str] = mapped_column(String(48), default="")  # "" = the team chat
    author: Mapped[str] = mapped_column(String(16))  # owner | agent | system
    user_id: Mapped[str | None] = mapped_column(String(36), default=None)
    body: Mapped[str] = mapped_column(Text, default="")
    # owner messages: waiting (for the reply) | answered | failed; agent and system messages: ""
    status: Mapped[str] = mapped_column(String(16), default="")
    reply_to_id: Mapped[str | None] = mapped_column(String(36), default=None)
    # [{id, type, label, params, status: proposed | done | declined | failed, result}]
    actions: Mapped[list[Any]] = mapped_column(default=list)
    note_id: Mapped[str | None] = mapped_column(String(36), default=None)

    __table_args__ = (Index("ix_chat_messages_thread", "agent", "campaign_id", "created_at"),)


class OwnerNote(IdMixin, TimestampMixin, Base):
    __tablename__ = "owner_notes"
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)  # None = every campaign
    agent: Mapped[str] = mapped_column(String(48), default="")  # "" = every agent
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | withdrawn
    created_by: Mapped[str | None] = mapped_column(String(36), default=None)
    source_message_id: Mapped[str | None] = mapped_column(String(36), default=None)
    withdrawn_at: Mapped[datetime | None] = mapped_column(default=None)
    # Chat steering (owner, 30 Nov 2026): "guidance" goes to the AI; the other kinds are rules the code
    # enforces (services/steering.py RULE_KINDS) with their parameters (a host, a URL, a company, a method).
    kind: Mapped[str] = mapped_column(String(24), default="guidance", server_default="guidance")
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)


class AgentPause(IdMixin, TimestampMixin, Base):
    __tablename__ = "agent_pauses"
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)  # None = every campaign
    agent: Mapped[str] = mapped_column(String(48))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    set_by: Mapped[str | None] = mapped_column(String(36), default=None)
    released_at: Mapped[datetime | None] = mapped_column(default=None)


class ActivityLine(IdMixin, Base):
    __tablename__ = "activity_lines"
    at: Mapped[datetime] = mapped_column()
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None)
    agent: Mapped[str] = mapped_column(String(48), default="")
    job_id: Mapped[str | None] = mapped_column(String(36), default=None)
    company_id: Mapped[str | None] = mapped_column(String(36), default=None)
    company: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(16), default="")  # start | read | search | check | think | ...
    text: Mapped[str] = mapped_column(String(500), default="")
    url: Mapped[str] = mapped_column(String(1000), default="")

    __table_args__ = (
        Index("ix_activity_lines_at", "at"),
        Index("ix_activity_lines_agent_at", "agent", "at"),
    )
