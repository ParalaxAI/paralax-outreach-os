"""How templated is this message compared with the campaign's other messages? A signal, not a gate.

Message 1 is formulaic by the SOP (what we did, the peer count, one question), so a gate on similarity would
block it. This measures it instead: with names and numbers masked, how close is the new message to the others
already drafted in the campaign for the same step and channel? The score is stored with the message and shown
on the Lead review page, so the owner can see when the Copywriter is sending the same message to everyone and
decide whether to change the rules or add real hooks."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.domain.optout import strip_opt_out

_WORD = re.compile(r"[\w؀-ۿ']+")
NEAR = 0.8  # masked word sets this alike read as the same message
TEMPLATE_AT = 3  # this many near-copies in the campaign: the message is a template
COMPARE = 40  # the most recent messages compared


def _words(text: str, names: Iterable[str]) -> set[str]:
    t = strip_opt_out(text or "")
    for n in sorted({x.strip() for x in names if x and len(x.strip()) > 1}, key=len, reverse=True):
        t = re.sub(re.escape(n), " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\d+(?:[.,]\d+)?", " ", t)
    return {w.lower() for w in _WORD.findall(t) if len(w) > 2}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def template_signal(
    session: Session,
    *,
    lead_id: str,
    step_index: int,
    gate_channel: str,
    body: str,
    own_names: Iterable[str],
) -> dict[str, Any]:
    from paralax.db.models import CampaignCompany, Company, Lead, Message, Person

    lead = session.get(Lead, lead_id)
    if lead is None:
        return {"compared": 0, "max_similarity": 0.0, "near_copies": 0, "template_like": False}
    rows = session.execute(
        select(Message.body, Company.name, Person.full_name)
        .join(Lead, Lead.id == Message.lead_id)
        .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
        .join(Company, Company.id == CampaignCompany.company_id)
        .join(Person, Person.id == Lead.person_id)
        .where(
            Lead.campaign_id == lead.campaign_id,
            Message.direction == "out",
            Message.lead_id != lead_id,
            Message.channel == gate_channel,
            Message.sequence_step == step_index,
        )
        .order_by(Message.created_at.desc())
        .limit(COMPARE)
    ).all()
    mine = _words(body, own_names)
    best, near = 0.0, 0
    for other_body, company, person in rows:
        score = _jaccard(mine, _words(other_body, [company, person, *str(person).split()]))
        best = max(best, score)
        near += score >= NEAR
    return {
        "compared": len(rows),
        "max_similarity": round(best, 2),
        "near_copies": near,
        "template_like": near >= TEMPLATE_AT,
    }
