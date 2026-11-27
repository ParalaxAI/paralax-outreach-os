"""Gate 8, compliance: resolve the recipient's country -> its pack -> the pack's outbound checks.
No country, a country the campaign does not target, or no pack for it -> blocked (fail closed).

PDPL lawful basis (Day 5, every country): a FIRST message is blocked unless the lead has a valid lawful-basis
record (``compliance/lawful_basis.py``). No session, no lead or no record -> blocked (fail closed)."""

from __future__ import annotations

import re

from paralax.compliance.base import get_pack, resolve_country
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "compliance"


def lawful_basis_reasons(ctx: SendContext) -> list[str]:
    if not ctx.is_first_touch:
        return []
    if ctx.session is None or ctx.lead is None:
        return ["compliance:no_lawful_basis_record"]
    from paralax.compliance.lawful_basis import get_record, problems

    return problems(get_record(ctx.session, ctx.lead.id))


def sender_name_reasons(ctx: SendContext) -> list[str]:
    """Locked (honest identity, CO-021): an email is signed by the person whose inbox sends it. A draft signed
    'Ronit' must not leave from ali@ (the brief's sender and the inbox's name must agree)."""
    sa = ctx.sending_account
    if ctx.message.channel != "email" or sa is None:
        return []
    first = next(iter(re.findall(r"[^\W\d_]{2,}", sa.display_name or "")), "")
    if not first:
        return []
    if re.search(rf"(?<!\w){re.escape(first)}(?!\w)", ctx.message.body or "", re.IGNORECASE):
        return []
    return ["compliance:sender_name_missing"]


def check(ctx: SendContext) -> list[GateBlock]:
    lb = lawful_basis_reasons(ctx) + sender_name_reasons(ctx)
    country = resolve_country(ctx.company, ctx.contact_point)
    if not country:
        return blocks(NAME, [*lb, "compliance:unknown_country"])
    r: list[str] = list(lb)
    targets = {
        str(c).upper() for c in ((ctx.campaign.target_countries if ctx.campaign is not None else None) or [])
    }
    if country not in targets:
        r.append(f"compliance:country_not_targeted:{country}")
    pack = get_pack(country)
    if pack is None:
        return blocks(NAME, [*r, f"compliance:no_pack:{country}"])
    return blocks(NAME, r + pack.check_outbound(ctx))
