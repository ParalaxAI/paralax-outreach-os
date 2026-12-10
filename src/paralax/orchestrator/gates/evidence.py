"""Gate 3, evidence: wraps `domain.evidence.check_evidence` over the subject and body."""

from __future__ import annotations

from paralax.domain.checklist import norm_name
from paralax.domain.evidence import check_evidence
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "evidence"


def check(ctx: SendContext) -> list[GateBlock]:
    msg = ctx.message
    if ctx.company is None:
        return blocks(NAME, ["evidence:company_missing"])
    text = f"{msg.subject}\n{msg.body}" if msg.subject else (msg.body or "")
    names = [ctx.company.name, norm_name(ctx.company.name)]
    from paralax.orchestrator.gates.content import recipient_first_name

    first = recipient_first_name(ctx.person)
    if first:
        names.append(first)
    return blocks(
        NAME,
        check_evidence(
            text,
            ctx.claims,
            ctx.findings_by_id,
            ctx.allowlist,
            company_id=ctx.company.id,
            person_id=ctx.person.id if ctx.person is not None else None,
            now=ctx.now,
            prospect_names=names,
        ),
    )
