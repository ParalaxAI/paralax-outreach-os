"""Where a campaign stands: the eight steps from brief to replies, and what is waiting on the owner.

Read-only. Built from the same counts as the pipeline page (``research_views.pipeline``) plus approvals.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.models import Approval, Campaign, HumanTask
from paralax.services import research_views as rv

APPROVAL_LABELS = {
    "brief": "Approve the brief",
    "target_list": "Approve the target list",
    "message_sample": "Approve the message sample",
    "decision": "Decide on an agent's proposal",
    "escalation": "Handle an escalated conversation",
    "research_plan": "Approve the research plan",
}
KIND_PLAIN = {
    "brief": "brief",
    "target_list": "target list",
    "message_sample": "message sample",
    "decision": "agent proposal",
    "escalation": "escalation",
}


@dataclass
class ProgressStep:
    key: str
    label: str
    state: str  # done | waiting | current | todo
    note: str = ""


@dataclass
class Waiting:
    label: str
    href: str
    count: int = 1


@dataclass
class Progress:
    steps: list[ProgressStep] = field(default_factory=list)
    waiting: list[Waiting] = field(default_factory=list)

    @property
    def current(self) -> ProgressStep | None:
        return next((s for s in self.steps if s.state in ("waiting", "current")), None)

    @property
    def done_count(self) -> int:
        return sum(1 for s in self.steps if s.state == "done")


def _approval_state(db: Session, campaign_id: str, kind: str) -> str | None:
    rows = set(
        db.scalars(select(Approval.status).where(Approval.campaign_id == campaign_id, Approval.kind == kind))
    )
    if "approved" in rows:
        return "approved"
    if "pending" in rows:
        return "pending"
    return None


def pending_for_campaign(db: Session, campaign_id: str) -> list[Waiting]:
    rows = db.execute(
        select(Approval.kind, func.count())
        .where(Approval.campaign_id == campaign_id, Approval.status == "pending")
        .group_by(Approval.kind)
    ).all()
    order = list(APPROVAL_LABELS)
    out = [
        Waiting(APPROVAL_LABELS.get(kind, f"Review a {kind}"), f"/approvals?kind={kind}", int(n))
        for kind, n in rows
    ]
    out.sort(key=lambda w: order.index(w.href.split("=")[-1]) if w.href.split("=")[-1] in order else 99)
    tasks = int(
        db.scalar(
            select(func.count(HumanTask.id)).where(
                HumanTask.campaign_id == campaign_id, HumanTask.status == "open"
            )
        )
        or 0
    )
    if tasks:
        out.append(Waiting("Take over a conversation", f"/leads?campaign_id={campaign_id}", tasks))
    return out


def campaign_progress(db: Session, campaign: Campaign) -> Progress:
    counts = {s.key: s.count or 0 for s in rv.pipeline(db, campaign)}
    brief_state = "approved" if campaign.approved_brief_id else _approval_state(db, campaign.id, "brief")
    target = _approval_state(db, campaign.id, "target_list")
    sample = _approval_state(db, campaign.id, "message_sample")

    def appr(state: str | None) -> str:
        return {"approved": "done", "pending": "waiting"}.get(state or "", "todo")

    steps = [
        ProgressStep(
            "brief",
            "Brief",
            appr(brief_state),
            {"approved": "Approved", "pending": "Waiting for your approval"}.get(
                brief_state or "", "Not yet"
            ),
        ),
        ProgressStep(
            "companies",
            "Companies",
            "done" if counts.get("merged") else "todo",
            f"{counts.get('merged', 0)} found" if counts.get("merged") else "Not yet",
        ),
        ProgressStep(
            "research",
            "Research",
            "done" if counts.get("researched") else "todo",
            f"{counts.get('researched', 0)} researched" if counts.get("researched") else "Not yet",
        ),
        ProgressStep(
            "target_list",
            "Target list approval",
            appr(target),
            {"approved": "Approved", "pending": "Waiting for your approval"}.get(target or "", "Not yet"),
        ),
        ProgressStep(
            "messages",
            "Messages",
            "done" if counts.get("written") else "todo",
            f"{counts.get('written', 0)} written" if counts.get("written") else "Not yet",
        ),
        ProgressStep(
            "sample",
            "Sample approval",
            appr(sample),
            {"approved": "Approved", "pending": "Waiting for your approval"}.get(sample or "", "Not yet"),
        ),
        ProgressStep(
            "sending",
            "Sending",
            "done" if counts.get("sent") else "todo",
            f"{counts.get('sent', 0)} sent" if counts.get("sent") else "Not yet",
        ),
        ProgressStep(
            "replies",
            "Replies",
            "done" if counts.get("replied") else "todo",
            f"{counts.get('replied', 0)} replied" if counts.get("replied") else "None yet",
        ),
    ]
    # the first unfinished step is the current one (unless it is already waiting on the owner)
    for s in steps:
        if s.state == "waiting":
            break
        if s.state == "todo":
            s.state = "current"
            break
    return Progress(steps=steps, waiting=pending_for_campaign(db, campaign.id))
