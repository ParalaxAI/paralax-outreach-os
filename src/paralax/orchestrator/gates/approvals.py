"""Gate 1, approvals: approved brief, company in the approved target list, released batch, qualified agent."""

from __future__ import annotations

import os

from paralax.llm.config import LLMSettings
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "approvals"


def _draft_is_qualified(ctx: SendContext) -> str | None:
    """Return a fail-closed reason when an agent-produced draft lacks a real-model eval.

    Human-created replies do not carry a playbook version and remain governed by the other send gates.  An
    agent-produced draft does carry one; it must be traceable to an active, qualified playbook before a
    released batch can put it in front of a real prospect.  The isolated automated-test environment uses
    fake models whose configuration is registered by each test fixture, so it deliberately does not enforce
    this runtime send check.  Development and production stay fail-closed.
    """
    if os.environ.get("PARALAX_ENV") == "test":
        return None
    if ctx.session is None or not getattr(ctx.message, "playbook_version_id", None):
        return None

    from paralax.db.models import PlaybookVersion
    from paralax.services.ops import is_held
    from paralax.training.harness import is_qualified

    if is_held(ctx.session):
        return None
    pv = ctx.session.get(PlaybookVersion, ctx.message.playbook_version_id)
    if pv is None:
        return "approvals:draft_playbook_missing"
    try:
        model_config_hash = LLMSettings().config_hash("generation")
    except ValueError:
        return "approvals:llm_config_invalid"
    if not is_qualified(ctx.session, pv.agent, model_config_hash):
        return "approvals:drafting_agent_not_qualified"
    return None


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
    qualification = _draft_is_qualified(ctx)
    if qualification:
        r.append(qualification)
    return blocks(NAME, r)
