"""Research plans written by the Proxy Researcher's Research Planner (owner decision M1, Day 6).

One row per plan version for a campaign. The plan (moment, methods with a reason each, sample size, cost,
time, risks, Qualifier feeds, owner-instruction notes) is stored as JSON and hashed; the hash is the
``research_plan`` approval's snapshot hash. Research on the campaign's companies waits while the latest plan
is ``planning`` / ``pending`` / ``rejected`` and runs the plan's methods once it is ``approved``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class ResearchPlan(IdMixin, TimestampMixin, Base):
    __tablename__ = "research_plans"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    brief_id: Mapped[str | None] = mapped_column(String(36), default=None)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # planning | pending | approved | rejected | changes_requested | superseded | failed
    status: Mapped[str] = mapped_column(String(24), default="planning")
    planned_by: Mapped[str] = mapped_column(String(24), default="")  # llm | fallback
    plan: Mapped[dict[str, Any]] = mapped_column(default=dict)
    methods: Mapped[list[Any]] = mapped_column(default=list)  # playbook method names in the plan
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    instructions: Mapped[str] = mapped_column(Text, default="")  # extra owner notes for a re-plan
    approval_id: Mapped[str | None] = mapped_column(String(36), default=None)
    # how it was approved: "approval:<id>" | "auto: methods already approved for this campaign"
    basis: Mapped[str] = mapped_column(String(200), default="")
    job_id: Mapped[str | None] = mapped_column(String(36), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (UniqueConstraint("campaign_id", "version", name="uq_research_plans_campaign_version"),)
