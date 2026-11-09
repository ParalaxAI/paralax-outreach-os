"""Gate: per-campaign owner switches (services.campaign_options).

LinkedIn automation off → no LinkedIn send. Arabic auto-send off → no Arabic message is sent automatically.
(The WhatsApp cold-first-touch switch is applied inside the compliance pack; review scraping is applied in
the adapter registry.) Fails closed: a campaign that can't be read blocks.
"""

from __future__ import annotations

from paralax.orchestrator.gates.base import GateBlock, SendContext

NAME = "campaign_options"


def check(ctx: SendContext) -> list[GateBlock]:
    if ctx.campaign is None:
        return [GateBlock(NAME, "campaign_options:no_campaign")]
    from paralax.services.campaign_options import campaign_options

    opts = campaign_options(ctx.campaign)
    out: list[GateBlock] = []
    channel = (ctx.message.channel or "").lower()
    if channel == "linkedin" and not opts["linkedin_automation"]:
        out.append(GateBlock(NAME, "campaign_options:linkedin_automation_off"))
    if (ctx.message.language or "en").lower().startswith("ar") and not opts["arabic_auto_send"]:
        out.append(GateBlock(NAME, "campaign_options:arabic_auto_send_off"))
    return out
