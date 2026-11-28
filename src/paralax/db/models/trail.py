"""The agent trail (owner, 29 Nov 2026): what each agent did and why, kept with the work it produced.

``TrailStep``: one thing an agent did (read a page, searched, looked up, checked, asked the AI, skipped,
sent), with its causes: references to things that exist (a plan entry, a rule, an owner note, a finding, a
setting, a decision, a code-checked condition, or the AI's own words quoted). Causes are validated before a
row is written (``services/trail.py``), so the page can only show reasons the system can prove.

``TrailOutput``: what a job produced (a finding, a score, a message, ...) and what it was based on.

``PlaybookSnapshot``: the rules and sources of one playbook version, so a rule shown for old work is the rule
as it was then. Design: ``docs/superpowers/specs/2026-11-29-agent-trail-design.md``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin


class TrailStep(IdMixin, Base):
    __tablename__ = "trail_steps"
    job_id: Mapped[str] = mapped_column(String(36), index=True)
    agent: Mapped[str] = mapped_column(String(48))
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    company_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    lead_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    person_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    at: Mapped[datetime]
    kind: Mapped[str] = mapped_column(String(16))  # read|search|lookup|check|ai|skip|send|decide
    target: Mapped[str] = mapped_column(String(1000), default="")
    label: Mapped[str] = mapped_column(String(300), default="")  # a candidate with no company row yet
    outcome: Mapped[str] = mapped_column(String(16), default="done")  # done | skipped | failed
    detail: Mapped[str] = mapped_column(String(500), default="")
    causes: Mapped[list[Any]] = mapped_column(default=list)  # [{type, ref, quote?, value?}], validated
    notes_given: Mapped[list[Any]] = mapped_column(default=list)  # owner-note ids in that AI call's prompt
    playbook_version_id: Mapped[str | None] = mapped_column(String(36), default=None)


class TrailOutput(IdMixin, Base):
    __tablename__ = "trail_outputs"
    job_id: Mapped[str] = mapped_column(String(36), index=True)
    agent: Mapped[str] = mapped_column(String(48))
    campaign_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    company_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    lead_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    person_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    at: Mapped[datetime]
    output_type: Mapped[str] = mapped_column(String(24))
    output_id: Mapped[str] = mapped_column(String(36), default="")
    intent: Mapped[str] = mapped_column(String(500), default="")
    based_on: Mapped[list[Any]] = mapped_column(default=list)  # [{type, ref}], validated; type "step" too


class PlaybookSnapshot(IdMixin, Base):
    __tablename__ = "playbook_snapshots"
    playbook_version_id: Mapped[str] = mapped_column(String(36), unique=True)
    agent: Mapped[str] = mapped_column(String(48))
    rules: Mapped[list[Any]] = mapped_column(default=list)  # [{id, name, rule, why, source, kind}]
    sources: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"S1": "Loewenstein (1994), ..."}
