"""Gate 1, approvals: approved brief, company in the approved target list, released batch, qualified agent."""

from __future__ import annotations

from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "approvals"


def check(ctx: SendContext) -> list[GateBlock]:
    r: list[str] = []
    msg, camp, cc = ctx.message, ctx.campaign, ctx.campaign_company
    if camp is None:
        return blocks(NAME, ["approvals:campaign_missing"])
    if camp.status != "active":
        r.append("approvals:campaign_not_active")
    brief = ctx.brief
    if (
        not camp.approved_brief_id
        or brief is None
        or brief.approved_at is None
        or brief.campaign_id != camp.id
        or brief.id != camp.approved_brief_id
    ):
        r.append("approvals:brief_not_approved")
    if cc is None:
        r.append("approvals:company_not_in_campaign")
    else:
        if cc.campaign_id != camp.id:
            r.append("approvals:company_not_in_campaign")
        if not cc.in_approved_target_list:
            r.append("approvals:company_not_in_approved_target_list")
    if msg.batch_id:
        b = ctx.batch
        if b is None:
            r.append("approvals:batch_missing")
        else:
            if b.status != "released":
                r.append("approvals:batch_not_released")
            if b.campaign_id != camp.id:
                r.append("approvals:batch_other_campaign")
            if b.channel and b.channel != msg.channel:
                r.append("approvals:batch_channel_mismatch")
    elif ctx.is_first_touch:
        # a first message always goes through a batch whose sample a human approved (decision #2)
        r.append("approvals:first_touch_without_batch")
    # TODO(day 6): block when the drafting agent has not passed its test set (agent qualification).
    return blocks(NAME, r)
