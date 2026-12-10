"""Gate 6, content: the locked checklist plus the default rules (overridable by approved policies)."""

from __future__ import annotations

from paralax.domain.attachments import video_of
from paralax.domain.checklist import ContentContext, default_content_blocks, locked_content_blocks
from paralax.domain.evidence import finding_problems
from paralax.orchestrator.gates.base import GateBlock, SendContext, blocks

NAME = "content"


def _cited_measured_count(ctx: SendContext) -> int:
    n = 0
    company_id = ctx.company.id if ctx.company is not None else None
    person_id = ctx.person.id if ctx.person is not None else None
    for c in ctx.claims:
        if (c.about or "prospect") == "offer" or not c.finding_id:
            continue
        f = ctx.findings_by_id.get(c.finding_id)
        if f is None or f.kind != "measured":
            continue
        if not finding_problems(f, company_id=company_id, person_id=person_id, now=ctx.now):
            n += 1
    return n


def recipient_first_name(person) -> str | None:  # type: ignore[no-untyped-def]
    """The name the message must greet: the first word of the person's name, or the first name the owner gave
    in a send-only list (``Person.card["preferred_first_name"]``, owner, 10 Dec 2026). None for a company
    contact (greeted "Hey there")."""
    if person is None or person.is_company_contact or not (person.full_name or "").strip():
        return None
    preferred = str((person.card or {}).get("preferred_first_name") or "").strip()
    return preferred or person.full_name.split()[0]


def build_content_context(ctx: SendContext) -> ContentContext:
    from paralax.domain.send_only import is_send_only

    msg, person, co = ctx.message, ctx.person, ctx.company
    first_name = recipient_first_name(person)
    cited = _cited_measured_count(ctx)
    # owner, 6 Dec 2026: a first message may lead with our offer's result instead of a finding about the
    # company (its numbers still only from the offer: evidence gate). LinkedIn invite notes stay non-salesy
    # (compliance gate).
    offer_led = bool(ctx.is_first_touch and cited == 0)
    # Owner, 10 Dec 2026 (D4): in a send-only campaign the owner's own template goes to several people at one
    # company, so the "too similar to another message to the same company" check does not apply. Every other
    # content check still does.
    prior = [] if is_send_only(ctx.campaign) else [m.body or "" for m in ctx.prior_messages_same_company]
    return ContentContext(
        body=msg.body or "",
        subject=msg.subject or "",
        channel=msg.channel,
        is_first_touch=ctx.is_first_touch,
        is_reply=ctx.is_reply,
        recipient_first_name=first_name,
        company_name=co.name if co is not None else "",
        other_company_names=list(ctx.other_company_names),
        cited_measured_count=cited,
        prior_texts_same_company=prior,
        attachments=list(ctx.attachments),
        offer_led=offer_led,
    )


def check(ctx: SendContext) -> list[GateBlock]:
    if ctx.company is None:
        return blocks(NAME, ["content:company_missing"])
    cc = build_content_context(ctx)
    found = locked_content_blocks(cc) + default_content_blocks(cc, ctx.policies)
    video = video_of(ctx.attachments)
    if video is not None:
        if ctx.message.channel != "whatsapp":
            found.append("content:video_channel_unsupported")
        if not video.get("rendered"):
            found.append("content:video_not_rendered")
    return blocks(NAME, found)
