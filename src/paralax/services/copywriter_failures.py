"""Read-only: which self-checks make the Copywriter rewrite, and which make it hand over to a person?

The Copywriter checks every draft with the same rules the send gates use. A draft that fails is rewritten (up
to twice); one that still fails is escalated. Retrying blindly hides the cause, so this counts the check codes
(for example ``evidence:unsupported_number`` or ``copy:note_too_long``) on both paths: the first failures of
the messages that were written, and the reasons of the ones that were escalated. It changes nothing."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import DecisionLog, Lead, Message

_CODE = re.compile(r"\b(?:evidence|content|copy|compliance):[a-z0-9_]+(?::[a-z0-9_]+)?")


def _family(code: str) -> str:
    """A code without its variable tail: 'evidence:unsupported_number:3' -> 'evidence:unsupported_number'."""
    parts = code.split(":")
    return ":".join(parts[:2])


def copywriter_failures(session: Session, campaign_id: str) -> dict[str, Any]:
    lead_ids = list(session.scalars(select(Lead.id).where(Lead.campaign_id == campaign_id)))
    written = rewritten = 0
    first: Counter[str] = Counter()
    if lead_ids:
        for m in session.scalars(
            select(Message).where(Message.lead_id.in_(lead_ids), Message.direction == "out")
        ):
            sc = ((m.gate_results or {}).get("copywriter") or {}).get("self_check") or {}
            if not sc:
                continue
            written += 1
            fails = [str(f) for f in sc.get("first_failures") or []]
            if fails:
                rewritten += 1
                first.update({_family(f) for f in fails})
    escalated = 0
    why: Counter[str] = Counter()
    if lead_ids:
        for d in session.scalars(
            select(DecisionLog).where(
                DecisionLog.agent == "copywriter",
                DecisionLog.choice == "escalate",
                DecisionLog.lead_id.in_(lead_ids),
            )
        ):
            escalated += 1
            codes = {_family(c) for c in _CODE.findall(d.reasoning or "")}
            why.update(codes or {str(d.reasoning or "unknown").split(":")[0][:60]})
    attempts = written + escalated
    return {
        "drafted": attempts,
        "written": written,
        "needed_a_rewrite": rewritten,
        "escalated": escalated,
        "escalated_share": round(escalated / attempts, 3) if attempts else None,
        "rewrite_reasons": dict(first.most_common()),
        "escalation_reasons": dict(why.most_common()),
    }
