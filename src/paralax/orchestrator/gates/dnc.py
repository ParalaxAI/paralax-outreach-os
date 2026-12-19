"""Gate 2, do-not-contact: suppressions (person, company, every contact point of the person, domain),
lead state, company reply-lock, the brief's do-not-target list and allowed channels."""

from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import CampaignCompany, ContactPoint
from paralax.domain.checklist import norm_name
from paralax.domain.lead_states import may_receive_outreach
from paralax.domain.normalize import email_domain, normalize_domain
from paralax.domain.suppression import is_suppressed
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "dnc"


def _company_domains(ctx: SendContext) -> set[str]:
    out: set[str] = set()
    co = ctx.company
    if co is not None:
        for d in (co.normalized_domain, co.website):
            if d:
                out.add(normalize_domain(d))
    cp = ctx.contact_point
    if cp is not None and cp.channel == "email" and cp.value_normalized:
        out.add(email_domain(cp.value_normalized))
    return {d for d in out if d}


def check(ctx: SendContext) -> list[GateBlock]:
    r: list[str] = []
    msg, lead, person, co = ctx.message, ctx.lead, ctx.person, ctx.company
    if lead is None or person is None or co is None:
        return blocks(NAME, ["dnc:lead_person_or_company_missing"])
    if ctx.session is None:
        return blocks(NAME, ["dnc:no_session"])

    # suppressions: the person, the company, the target contact point and EVERY contact point of the person
    values: list[tuple[str, str]] = []
    cps = list(ctx.session.scalars(select(ContactPoint).where(ContactPoint.person_id == person.id)))
    if ctx.contact_point is not None:
        cps.append(ctx.contact_point)
    for cp in cps:
        if cp.value_normalized:
            values.append((cp.channel, cp.value_normalized))
    if person.profile_url and "linkedin" in person.profile_url.lower():
        values.append(("linkedin", person.profile_url))
    domains = _company_domains(ctx)
    r += [
        f"dnc:{x}"
        for x in is_suppressed(
            ctx.session, person_id=person.id, company_id=co.id, contact_values=values, email_domains=domains
        )
    ]
    if person.erased_at is not None:
        r.append("dnc:person_erased")

    # lead state
    try:
        if not may_receive_outreach(lead.state):
            r.append(f"dnc:lead_state:{lead.state}")
    except ValueError:
        r.append(f"dnc:lead_state_unknown:{lead.state}")

    # company lock: any reply at the company pauses everyone there; only a reply to the lead who wrote
    # to us may continue.
    cc = ctx.campaign_company
    if cc is None:
        r.append("dnc:campaign_company_missing")
    elif not ctx.is_reply and (
        cc.company_lock_at is not None
        or ctx.session.scalar(
            select(CampaignCompany.id)
            .where(
                CampaignCompany.company_id == co.id,
                CampaignCompany.company_lock_at.is_not(None),
            )
            .limit(1)
        )
    ):
        r.append("dnc:company_locked")

    if ctx.campaign and (ctx.campaign.options or {}).get("retargeted_by") and not ctx.is_reply:
        if not lead.state or lead.state == "new":
            r.append("dnc:audience_superseded_for_new_outreach")

    # brief limits
    brief = ctx.brief
    if brief is None:
        r.append("dnc:no_approved_brief")
    else:
        limits = brief.limits or {}
        dnt = limits.get("do_not_target") or []
        if isinstance(dnt, str):
            dnt = [dnt]
        own_name = norm_name(co.name)
        for item in dnt:
            item = str(item or "").strip()
            if not item:
                continue
            if "." in item and " " not in item:
                d = normalize_domain(item)
                if d and any(x == d or x.endswith("." + d) for x in domains):
                    r.append("dnc:do_not_target")
                    break
            n = norm_name(item)
            if n and (n == own_name or f" {n} " in f" {own_name} "):
                r.append("dnc:do_not_target")
                break
        allowed = limits.get("channels_allowed")
        if isinstance(allowed, str):
            allowed = [allowed]
        # Fail closed: an approved brief always lists its channels; no list means we can't confirm.
        if not allowed or msg.channel not in {str(c).strip().lower() for c in allowed}:
            r.append("dnc:channel_not_allowed")
    return blocks(NAME, r)
