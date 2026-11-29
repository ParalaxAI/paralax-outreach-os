"""Chat steering effects: what an owner instruction changes right away (owner, 30 Nov 2026).

Every line returned is a fact about what this code just did; the chat reply shows them under "What I did".

- Work already finished that the instruction affects is redone (live, at priority 50), at most
  ``STEERING_AUTO_REDO_MAX`` companies; more, or companies the owner already approved (on an approved target
  list, or with drafts in or past a sample), are offered as one "redo these too" button with the count and the
  estimated cost (the owner's cost rule).
- A redo job carries ``steer`` = the instruction's id: the pipeline gives the steps after it fresh keys, so
  the redone research flows on (``steering.STEER``).
- Nothing here sends anything: sends still pass all 9 gates.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.services.steering import STEERING_AUTO_REDO_MAX, host_matches

PAGE_AGENTS = ("proxy_researcher", "qualifier", "buyer_mapper")  # they read company pages
SENT_OR_APPROVED = ("approved", "queued", "sending", "sent", "delivered", "in_sample")


def _first(agent: str) -> str:
    from paralax.services.office import FIRST_NAMES

    return FIRST_NAMES.get(agent, agent)


def _approved(session: Session, campaign_id: str, company_id: str) -> bool:
    """On an approved target list, or with drafts in or past a sample: redone only if the owner says so."""
    from paralax.db.models import CampaignCompany, Lead, Message

    cc = session.scalar(
        select(CampaignCompany).where(
            CampaignCompany.campaign_id == campaign_id, CampaignCompany.company_id == company_id
        )
    )
    if cc is not None and cc.in_approved_target_list:
        return True
    return bool(
        session.scalar(
            select(func.count(Message.id))
            .join(Lead, Lead.id == Message.lead_id)
            .where(
                Lead.campaign_id == campaign_id,
                Lead.campaign_company_id == (cc.id if cc else ""),
                Message.status.in_(SENT_OR_APPROVED),
            )
        )
    )


def _last_job(session: Session, agent: str, campaign_id: str, company_id: str) -> Any:
    from paralax.db.models import Job

    return session.scalars(
        select(Job)
        .where(
            Job.kind == f"agent.{agent}",
            Job.campaign_id == campaign_id,
            Job.company_id == company_id,
        )
        .order_by(Job.created_at.desc())
    ).first()


def _cost_each(session: Session, agent: str, campaign_id: str) -> float | None:
    """The agent's average AI and data cost per finished job in this campaign, or None with no history."""
    from paralax.db.models import AdapterCall, Job

    jobs = session.scalar(
        select(func.count(Job.id)).where(
            Job.kind == f"agent.{agent}", Job.campaign_id == campaign_id, Job.status == "succeeded"
        )
    )
    if not jobs:
        return None
    spent = session.scalar(
        select(func.coalesce(func.sum(AdapterCall.cost_usd), 0.0))
        .join(Job, Job.id == AdapterCall.job_id)
        .where(Job.kind == f"agent.{agent}", Job.campaign_id == campaign_id)
    )
    return float(spent or 0.0) / int(jobs)


def redo(session: Session, note: Any, pairs: list[tuple[str, str]], clock: Any) -> list[str]:
    """Redo (agent, company) work for this instruction, within the cap; returns the "What I did" lines."""
    from paralax.db.models import Company
    from paralax.orchestrator.queue import enqueue

    cid = note.campaign_id
    if not cid or not pairs:
        return []
    done: list[str] = []
    held: list[tuple[str, str]] = []
    for agent, company_id in dict.fromkeys(pairs):
        last = _last_job(session, agent, cid, company_id)
        if last is None or last.status in ("queued", "running", "waiting"):
            continue  # not started yet, or about to run: it will follow the new instruction anyway
        if _approved(session, cid, company_id) or len(done) >= STEERING_AUTO_REDO_MAX:
            held.append((agent, company_id))
            continue
        payload = {k: v for k, v in (last.payload or {}).items() if k != "mode"}
        payload["steer"] = note.id
        enqueue(
            session,
            kind=last.kind,
            payload=payload,
            idempotency_key=f"chat.steer:{note.id}:{last.id}",
            campaign_id=cid,
            company_id=company_id,
            lead_id=last.lead_id,
            priority=50,
            clock=clock,
        )
        done.append(f"{_first(agent)} at {getattr(session.get(Company, company_id), 'name', 'a company')}")
    lines = []
    if done:
        lines.append(
            f"Redoing {len(done)} piece(s) of finished work under it: {', '.join(done[:8])}"
            + (" …" if len(done) > 8 else "")
            + "."
        )
    if held:
        agents = {a for a, _ in held}
        costs = [_cost_each(session, a, cid) for a in agents]
        cost = (
            f"about ${sum(c for c in costs if c is not None) * len(held) / max(1, len(agents)):.2f}"
            if all(c is not None for c in costs)
            else "cost unknown (no history yet)"
        )
        lines.append(
            f"Not redone on its own: {len(held)} more (already approved by you, or over the "
            f"{STEERING_AUTO_REDO_MAX}-company limit; {cost}). Press the button to redo them too."
        )
        note.params = {**(note.params or {}), "held_redo": [list(p) for p in held]}
    return lines


def _hosts_read(session: Session, campaign_id: str, host: str) -> list[tuple[str, str]]:
    from paralax.db.models import TrailStep

    rows = session.execute(
        select(TrailStep.agent, TrailStep.company_id, TrailStep.target).where(
            TrailStep.campaign_id == campaign_id,
            TrailStep.company_id.is_not(None),
            TrailStep.outcome == "done",
        )
    ).all()
    return [(a, c) for a, c, t in rows if t and host_matches(t, host)]


def _finished(session: Session, agent: str, campaign_id: str) -> list[tuple[str, str]]:
    from paralax.db.models import Job

    ids = session.scalars(
        select(Job.company_id)
        .where(
            Job.kind == f"agent.{agent}",
            Job.campaign_id == campaign_id,
            Job.status == "succeeded",
            Job.company_id.is_not(None),
        )
        .distinct()
    )
    return [(agent, c) for c in ids]


def _rewrite(session: Session, note: Any, msg: Any, clock: Any) -> str:
    """Redraft the Copywriter drafts that are not yet approved (company-scoped when the rule names one)."""
    from paralax.db.models import CampaignCompany, Job, Lead, Message
    from paralax.orchestrator.queue import enqueue

    q = (
        select(Message, Lead)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_id == note.campaign_id,
            Message.direction == "out",
            Message.status.in_(("draft", "checked")),
        )
    )
    company_id = (note.params or {}).get("company_id")
    if company_id:
        q = q.join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id).where(
            CampaignCompany.company_id == company_id
        )
    n = 0
    for m, lead in session.execute(q).all():
        last = session.scalars(
            select(Job)
            .where(Job.kind == "agent.copywriter", Job.lead_id == lead.id, Job.status == "succeeded")
            .order_by(Job.created_at.desc())
        ).first()
        if last is None:
            continue
        payload = {k: v for k, v in (last.payload or {}).items() if k != "mode"}
        enqueue(
            session,
            kind="agent.copywriter",
            payload=payload,
            idempotency_key=f"chat.rewrite:{note.id}:{m.id}",
            campaign_id=last.campaign_id,
            company_id=last.company_id,
            lead_id=lead.id,
            priority=50,
            clock=clock,
        )
        n += 1
    return f"Rewriting {n} draft(s) that are not yet approved." if n else "No unapproved drafts to rewrite."


def apply(session: Session, msg: Any, saved: list[Any], clock: Any) -> list[str]:
    from paralax.services import agent_chat

    lines: list[str] = []
    for note in saved:
        p, cid = note.params or {}, note.campaign_id
        where = "this campaign" if cid else "every campaign"
        if note.kind == "guidance":
            who = _first(note.agent) if note.agent else "every agent"
            lines.append(
                f"Saved your instruction for {who} in {where}: every AI step follows it from now on, "
                "work already running included."
            )
        elif note.kind == "block_source":
            lines.append(
                f"Blocked {p['host']} for every agent in {where}. Work already running stops at its "
                "next step and restarts without it."
            )
            if cid:
                lines += redo(session, note, _hosts_read(session, cid, p["host"]), clock)
        elif note.kind == "use_source":
            name = getattr(agent_chat.session_company(session, p["company_id"]), "name", "that company")
            lines.append(f"For {name}, every agent that reads company pages will read {p['url']}.")
            if cid:
                pairs = [(a, p["company_id"]) for a in PAGE_AGENTS]
                lines += redo(session, note, pairs, clock)
        elif note.kind in ("method_off", "method_on"):
            verb = "Switched off" if note.kind == "method_off" else "Switched on"
            lines.append(f"{verb} the {p['method'].replace('_', ' ')} method in {where}.")
            if cid:
                lines += redo(session, note, _finished(session, "proxy_researcher", cid), clock)
        elif note.kind == "skip_company":
            lines.append(
                agent_chat.skip_company_now(
                    session, msg, p["company_id"], msg.user_id, clock, reason=msg.body
                )
            )
        elif note.kind == "rewrite_drafts":
            lines.append(_rewrite(session, note, msg, clock))
    return lines
