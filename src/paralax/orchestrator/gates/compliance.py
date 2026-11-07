"""Gate 8, compliance: resolve the recipient's country -> its pack -> the pack's outbound checks.
No country, a country the campaign does not target, or no pack for it -> blocked (fail closed)."""

from __future__ import annotations

from paralax.compliance.base import get_pack, resolve_country
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "compliance"


def check(ctx: SendContext) -> list[GateBlock]:
    country = resolve_country(ctx.company, ctx.contact_point)
    if not country:
        return blocks(NAME, ["compliance:unknown_country"])
    r: list[str] = []
    targets = {
        str(c).upper() for c in ((ctx.campaign.target_countries if ctx.campaign is not None else None) or [])
    }
    if country not in targets:
        r.append(f"compliance:country_not_targeted:{country}")
    pack = get_pack(country)
    if pack is None:
        return blocks(NAME, [*r, f"compliance:no_pack:{country}"])
    return blocks(NAME, r + pack.check_outbound(ctx))
