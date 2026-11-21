"""Company summaries: a versioned, evidence-cited picture of a company per campaign (company_summary).

Written before the Copywriter drafts: what the company is, its size (with the basis), how it works today,
the pain points we would solve (each citing stored findings) and how our offer helps with each. A new row is
added when the inputs change (``content_hash`` over the findings, scores, report and brief); earlier versions
are kept.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from paralax.db.base import Base, IdMixin, TimestampMixin


class CompanySummary(IdMixin, TimestampMixin, Base):
    __tablename__ = "company_summaries"
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"))
    campaign_company_id: Mapped[str] = mapped_column(ForeignKey("campaign_companies.id"))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    content_hash: Mapped[str] = mapped_column(String(64), default="")  # of the inputs (+ prompt version)
    generated_by: Mapped[str] = mapped_column(String(16), default="llm")  # llm | fallback
    # {what_they_are, size{label,basis,finding_ids}, how_they_operate_now, operate_finding_ids,
    #  pain_points[{text, category, severity, finding_ids, how_we_help}], how_we_help, basics, unknowns}
    summary: Mapped[dict[str, Any]] = mapped_column(default=dict)
    finding_ids: Mapped[list[Any]] = mapped_column(default=list)  # every finding the summary cites
    dropped: Mapped[list[Any]] = mapped_column(default=list)  # [{what, reason}] cut by the evidence check
    top_pain_point: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (
        UniqueConstraint("campaign_company_id", "version", name="uq_company_summaries_cc_version"),
        Index("ix_company_summaries_campaign", "campaign_id"),
    )
