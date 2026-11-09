"""The SOP §9 checklist as the Channel Operator's acceptance rule for a Copywriter message.

    1. Every fact matches the report and the card    -> Gate 3 evidence (claims, findings, allow-list)
    2. Name, company and title are right             -> Gate 6 locked content
    3. First message: no links, attachments, price   -> Gate 6 locked + defaults
    4. Under 60/80 words; one question, at the end   -> Gate 6 defaults + playbook limits
    5. Opt-out line present and exact                -> compliance pack + last-line rule
    6. Passed the humanizer pass                     -> banned phrases, AI tells, emoji, markup
    7. Different from every message at the company   -> Gate 6 similarity + KB Jaccard rule

``accept(session, message, clock=)`` returns the reasons it fails (empty = accepted). It rebuilds the record
from the database exactly as the Copywriter saw it and runs the same self-check, on the gate context the send
gates build. ``check_copywriter_handover`` records the result as a ``HandoverCheck`` (copywriter ->
channel_operator), which feeds the Copywriter's SOP quality score.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import AgentContext
from paralax.agents.copywriter import self_check
from paralax.agents.copywriter.information import build_brief
from paralax.agents.defaults import effective_defaults
from paralax.agents.handover import check_handover
from paralax.core.clock import Clock
from paralax.db.models import Lead, Message, MessageClaim
from paralax.orchestrator.gates import content as content_gate
from paralax.orchestrator.gates import evidence as evidence_gate
from paralax.orchestrator.gates.runner import build_context

CHECKLIST = (
    "facts_match_report",
    "names_correct",
    "first_message_clean",
    "length_and_one_question",
    "opt_out_exact",
    "humanizer_passed",
    "unique_within_company",
)


def _claims_as_dicts(session: Session, message: Message) -> list[dict[str, Any]]:
    return [
        {"claim_text": c.claim_text, "about": c.about, "finding_id": c.finding_id, "fact_id": c.finding_id}
        for c in session.scalars(select(MessageClaim).where(MessageClaim.message_id == message.id))
    ]


def accept(session: Session, message: Message, *, clock: Clock) -> list[str]:
    """Why the Channel Operator must send this message back (empty list = accept)."""
    from paralax.agents.copywriter.agent import load_from_db

    if message.direction != "out":
        return ["acceptance:not_outbound"]
    meta = (message.gate_results or {}).get("copywriter") or {}
    step, channel = meta.get("step"), meta.get("channel")
    if not step or not channel:
        return ["acceptance:not_a_copywriter_message"]
    lead = session.get(Lead, message.lead_id)
    if lead is None:
        return ["acceptance:lead_missing"]

    reasons: list[str] = []
    extras = {
        "is_reply": bool((message.gate_results or {}).get("is_reply")),
        "linkedin_kind": meta.get("linkedin_kind") or "message",
        "linkedin_connected": True,
    }
    sctx = build_context(session, message, clock=clock, extras=extras)
    reasons += [b.reason for b in content_gate.check(sctx)]
    reasons += [b.reason for b in evidence_gate.check(sctx)]

    # the playbook checklist on the record the Copywriter used
    defaults = effective_defaults(
        session,
        "copywriter",
        campaign_id=lead.campaign_id,
        scope={"lead_id": lead.id, "channel": message.channel, "wave": lead.wave},
    )
    ctx = AgentContext(
        session=session,
        clock=clock,
        settings=None,
        campaign_id=lead.campaign_id,
        job_id=None,
        adapters={},
        llm=None,
        knowledge=None,
        defaults=defaults,
        agent_name="copywriter",
        mode="dry_run",
    )
    raw = load_from_db(
        ctx,
        {
            "lead_id": lead.id,
            "step": step,
            "channel": channel,
            "language": message.language,
            "sender": {"name": meta.get("sender_name") or ""},
            "is_first_touch": bool(message.is_first_touch),
        },
    )
    # the message itself is not its own colleague, and the thread is what preceded it
    raw["prior_thread"] = [t for t in raw["prior_thread"] if t.get("text") != message.body]
    brief = build_brief(raw, defaults=defaults, now=clock.now())
    msg = {
        "body": message.body,
        "subject": message.subject,
        "language": message.language,
        "claims": _claims_as_dicts(session, message),
        "hook_used": meta.get("hook_used"),
        "attachments": [],
    }
    reasons += self_check.gate_compliance(msg, brief, clock.now())
    reasons += self_check.kb_rules(msg, brief, defaults)
    return list(dict.fromkeys(reasons))


def check_copywriter_handover(session: Session, message: Message, *, clock: Clock) -> bool:
    """Run the acceptance rule and record it (copywriter -> channel_operator)."""
    return check_handover(
        session,
        from_agent="copywriter",
        to_agent="channel_operator",
        subject_type="message",
        subject_id=message.id,
        check_fn=lambda: accept(session, message, clock=clock),
        clock=clock,
    )
