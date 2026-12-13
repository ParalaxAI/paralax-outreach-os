"""Builds the SendContext for a message and runs ALL send gates (no short-circuit, so the report is complete).

Call `run_send_gates` inside the send transaction, immediately before the outbox intent is written.
It writes one `gate.blocked` event per block, stores the report in `message.gate_results`, and sets
`message.status = "blocked"` when anything blocks. An exception anywhere is a block, never a pass.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import (
    AccountPool,
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Finding,
    KillSwitch,
    Lead,
    Message,
    MessageBatch,
    MessageClaim,
    NumberAllowlist,
    Person,
    Policy,
    SendingAccount,
    Thread,
)
from paralax.domain.evidence import allowlist_from_brief
from paralax.orchestrator.gates import (
    approvals,
    compliance,
    content,
    decisions,
    dnc,
    evidence,
    health,
    options,
    target,
)
from paralax.orchestrator.gates.base import GateBlock, GateReport, SendContext

log = logging.getLogger(__name__)

# Order is presentation only: every gate always runs.
GATES: tuple[tuple[str, Any], ...] = (
    ("approvals", approvals),
    ("dnc", dnc),
    ("evidence", evidence),
    ("health", health),
    ("target", target),
    ("content", content),
    ("decisions", decisions),
    ("compliance", compliance),
    ("campaign_options", options),
)

ALREADY_SENT = ("sending", "sent", "delivered", "bounced")
NOT_COMPARED = ("blocked", "failed")  # statuses excluded from the same-company similarity check
_POLICY_SCOPE_KEYS = frozenset(
    {"channel", "company_id", "lead_id", "campaign_company_id", "priority", "wave", "industry_id", "country"}
)


def _policy_applies(scope_filter: Mapping[str, Any], facts: Mapping[str, Any]) -> bool:
    """A policy with a scope filter applies only if every key is known and matches (unknown key -> no)."""
    for k, want in (scope_filter or {}).items():
        if k not in _POLICY_SCOPE_KEYS:
            return False
        have = facts.get(k)
        if isinstance(want, list | tuple | set):
            if have not in want:
                return False
        elif have != want:
            return False
    return True


def _load_policies(session: Session, campaign: Any, facts: Mapping[str, Any]) -> dict[str, Any]:
    if campaign is None:
        return {}
    rows = session.scalars(
        select(Policy).where(
            Policy.active.is_(True),
            Policy.revoked_at.is_(None),
            or_(Policy.campaign_id.is_(None), Policy.campaign_id == campaign.id),
        )
    ).all()
    out: dict[str, Any] = {}
    # Same precedence as agents.defaults.effective_defaults: global < campaign, then a more specific
    # scope filter wins over a less specific one, then the newest wins.
    for p in sorted(rows, key=lambda p: (p.campaign_id is not None, len(p.scope_filter or {}), p.created_at)):
        if _policy_applies(p.scope_filter or {}, facts):
            out[p.default_key] = p.value
    return out


def _linkedin_invite_counts(session: Session, sa: SendingAccount, now: datetime) -> tuple[int, int]:
    """Connection notes we sent (first touches on LinkedIn) today (account tz) and in the last 7 days."""
    try:
        start, end = health.day_window_utc(now, sa.timezone or "")
    except Exception:  # noqa: BLE001 - invalid tz: count the last 24h instead
        start, end = now - timedelta(days=1), now + timedelta(seconds=1)
    base = select(func.count(Message.id)).where(
        Message.sending_account_id == sa.id,
        Message.channel == "linkedin",
        Message.direction == "out",
        # a stored kind says exactly which sends were invitations; older rows without one: first touches
        or_(
            Message.linkedin_kind == "connection_note",
            and_(Message.linkedin_kind == "", Message.is_first_touch.is_(True)),
        ),
        Message.status.in_(ALREADY_SENT),
    )
    today = int(session.scalar(base.where(Message.sent_at >= start, Message.sent_at < end)) or 0)
    week = int(session.scalar(base.where(Message.sent_at >= now - timedelta(days=7))) or 0)
    return today, week


def _linkedin_pending_invites(session: Session, sa: SendingAccount, now: datetime, days: int = 21) -> int:
    """Connection notes this account sent in the last ``days`` that the person hasn't accepted (yet)."""
    from paralax.db.models import ContactPoint

    q = (
        select(func.count(Message.id))
        .join(ContactPoint, ContactPoint.id == Message.contact_point_id)
        .where(
            Message.sending_account_id == sa.id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
            Message.status.in_(ALREADY_SENT),
            Message.sent_at >= now - timedelta(days=days),
            ContactPoint.linkedin_connected_at.is_(None),
        )
    )
    return int(session.scalar(q) or 0)


def stored_linkedin_kind(message: Message) -> str:
    """The LinkedIn kind stored on the message (column first, then the Copywriter's record); "message" if
    neither says (the strictest kind for a non-connection: it needs an accepted connection)."""
    kind = (getattr(message, "linkedin_kind", "") or "").strip().lower()
    if not kind:
        cw = (message.gate_results or {}).get("copywriter") or {}
        kind = str(cw.get("linkedin_kind") or "").strip().lower() if isinstance(cw, dict) else ""
    return kind or "message"


def linkedin_connected(cp: ContactPoint | None, sa: SendingAccount | None) -> bool:
    """True only if this person accepted a connection request from THIS sending account (stored flag)."""
    if cp is None or sa is None or getattr(cp, "linkedin_connected_at", None) is None:
        return False
    return getattr(cp, "linkedin_connected_account_id", None) == sa.id  # unknown account: not connected


def build_context(
    session: Session, message: Message, *, clock: Clock, extras: Mapping[str, Any] | None = None
) -> SendContext:
    ex = dict(extras or {})
    now = clock.now()
    get = session.get

    lead = get(Lead, message.lead_id) if message.lead_id else None
    person = get(Person, lead.person_id) if lead is not None else None
    cc = get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    company = get(Company, cc.company_id) if cc is not None else None
    campaign = get(Campaign, lead.campaign_id) if lead is not None else None
    brief = None
    if campaign is not None and campaign.approved_brief_id:
        b = get(Brief, campaign.approved_brief_id)
        if b is not None and b.campaign_id == campaign.id and b.approved_at is not None:
            brief = b
    batch = get(MessageBatch, message.batch_id) if message.batch_id else None
    cp = get(ContactPoint, message.contact_point_id) if message.contact_point_id else None
    sa = get(SendingAccount, message.sending_account_id) if message.sending_account_id else None
    pool = get(AccountPool, sa.pool_id) if sa is not None else None
    thread = get(Thread, message.thread_id) if message.thread_id else None

    claims = list(session.scalars(select(MessageClaim).where(MessageClaim.message_id == message.id)))
    fids = {c.finding_id for c in claims if c.finding_id}
    findings = {f.id: f for f in session.scalars(select(Finding).where(Finding.id.in_(fids)))} if fids else {}

    allow: list[Any] = []
    if brief is not None:
        allow += list(
            session.scalars(
                select(NumberAllowlist).where(
                    NumberAllowlist.campaign_id == campaign.id, NumberAllowlist.brief_id == brief.id
                )
            )
        )
        allow += allowlist_from_brief(brief)

    prior_company: list[Message] = []
    other_names: list[str] = []
    if company is not None:
        prior_company = list(
            session.scalars(
                select(Message)
                .join(Lead, Lead.id == Message.lead_id)
                .join(CampaignCompany, CampaignCompany.id == Lead.campaign_company_id)
                .where(
                    CampaignCompany.company_id == company.id,
                    Message.id != message.id,
                    Message.direction == "out",
                    Message.status.not_in(NOT_COMPARED),
                )
            )
        )
        if campaign is not None:
            other_names = list(
                session.scalars(
                    select(Company.name)
                    .join(CampaignCompany, CampaignCompany.company_id == Company.id)
                    .where(CampaignCompany.campaign_id == campaign.id, Company.id != company.id)
                )
            )

    prior_lead: list[Message] = []
    last_in: datetime | None = None
    lead_has_inbound = False
    if lead is not None:
        prior_lead = list(
            session.scalars(
                select(Message)
                .where(
                    Message.lead_id == lead.id,
                    Message.id != message.id,
                    Message.direction == "out",
                    Message.status.in_(ALREADY_SENT),
                )
                .order_by(Message.sent_at)
            )
        )
        inbound = list(
            session.scalars(select(Message).where(Message.lead_id == lead.id, Message.direction == "in"))
        )
        threads = list(session.scalars(select(Thread).where(Thread.lead_id == lead.id)))
        lead_has_inbound = bool(inbound) or any(t.last_inbound_at is not None for t in threads)
        stamps = [m.received_at or m.sent_at or m.created_at for m in inbound if m.channel == message.channel]
        stamps += [t.last_inbound_at for t in threads if t.channel == message.channel and t.last_inbound_at]
        stamps = [s for s in stamps if s is not None]
        last_in = max(stamps) if stamps else None

    flag = bool((message.gate_results or {}).get("is_reply") or ex.get("is_reply"))
    is_reply = flag and lead_has_inbound  # a reply only counts if this lead actually wrote to us
    is_first = bool(message.is_first_touch) or (not prior_lead and not is_reply)

    facts = {
        "channel": message.channel,
        "company_id": company.id if company is not None else None,
        "lead_id": lead.id if lead is not None else None,
        "campaign_company_id": cc.id if cc is not None else None,
        "priority": cc.priority if cc is not None else None,
        "wave": lead.wave if lead is not None else None,
        "industry_id": cc.industry_id if cc is not None else None,
        "country": company.country if company is not None else None,
    }
    policies = _load_policies(session, campaign, facts)
    # Owner switches (not agent policies): they always win over any stored policy with the same key.
    from paralax.services.campaign_options import as_policies

    policies.update(as_policies(campaign))
    kills = list(session.scalars(select(KillSwitch).where(KillSwitch.engaged.is_(True))))

    inv_today = ex.get("linkedin_invites_today")
    inv_week = ex.get("linkedin_invites_week")
    if message.channel == "linkedin" and sa is not None and (inv_today is None or inv_week is None):
        t, w = _linkedin_invite_counts(session, sa, now)
        inv_today = t if inv_today is None else inv_today
        inv_week = w if inv_week is None else inv_week
    inv_pending = ex.get("linkedin_pending_invites")
    if message.channel == "linkedin" and sa is not None and inv_pending is None:
        inv_pending = _linkedin_pending_invites(session, sa, now)

    # A ticked personalised video is the one attachment a first message may carry (domain/attachments.py).
    # Owner decision (21 Nov 2026): a ticked video that was never made is not attached and does not hold the
    # message; the text is checked and sent on its own.
    if "attachments" not in ex and message.video_enabled and message.video_file:
        ex["attachments"] = [{"kind": "video", "owner_approved": True, "rendered": bool(message.video_file)}]

    # LinkedIn facts come from stored data (extras may override, e.g. in tests or previews):
    # the kind the Copywriter drafted for, whether the person accepted our connection request, and whether
    # a connection request is suitable for them (InMail needs an explicit "not suitable").
    if "linkedin_kind" not in ex:
        ex["linkedin_kind"] = stored_linkedin_kind(message)
    if "linkedin_connected" not in ex:
        ex["linkedin_connected"] = linkedin_connected(cp, sa)
    if "connection_request_suitable" not in ex and "connection_request_suitable" in (
        message.gate_results or {}
    ):
        ex["connection_request_suitable"] = bool(message.gate_results["connection_request_suitable"])

    recipients = ex.get("recipients")
    if recipients is None:
        recipients = [cp.value_normalized] if cp is not None else []

    # owner-set limits (12 Dec 2026): the sending account's (shared by every campaign on it) and this
    # campaign's; unset values are today's. A failure here fails the whole context: a block, never a pass.
    from paralax.services.campaign_limits import account_limits, campaign_limits

    acc_limits = account_limits(sa, now) if sa is not None else None
    camp_limits = campaign_limits(campaign)

    return SendContext(
        message=message,
        now=now,
        session=session,
        lead=lead,
        person=person,
        company=company,
        campaign_company=cc,
        campaign=campaign,
        brief=brief,
        batch=batch,
        contact_point=cp,
        sending_account=sa,
        pool=pool,
        thread=thread,
        claims=claims,
        findings_by_id=findings,
        allowlist=allow,
        prior_messages_same_company=prior_company,
        prior_outbound_to_lead=prior_lead,
        last_inbound_at=last_in,
        lead_has_inbound=lead_has_inbound,
        other_company_names=other_names,
        policies=policies,
        kill_switches=kills,
        is_first_touch=is_first,
        is_reply=is_reply,
        linkedin_connected=bool(ex["linkedin_connected"]),
        linkedin_kind=str(ex["linkedin_kind"]),
        linkedin_invites_today=inv_today,
        linkedin_invites_week=inv_week,
        linkedin_pending_invites=inv_pending,
        attachments=list(ex.get("attachments") or []),
        recipients=list(recipients),
        is_group=bool(ex.get("is_group", False)),
        provider_thread_id=ex.get("provider_thread_id"),
        extras=ex,
        account_limits=acc_limits,
        campaign_limits=camp_limits,
    )


def _run_gate(name: str, module: Any, ctx: SendContext) -> list[GateBlock]:
    try:
        res = module.check(ctx)
    except Exception:  # noqa: BLE001 - a crashing gate is a block, never a pass
        log.exception("send gate %s raised", name)
        return [GateBlock(name, f"gate:{name}:error")]
    if not isinstance(res, list) or not all(isinstance(b, GateBlock) for b in res):
        return [GateBlock(name, f"gate:{name}:error")]
    return res


def run_send_gates(
    session: Session, message: Message, *, clock: Clock, extras: Mapping[str, Any] | None = None
) -> GateReport:
    blocks: list[GateBlock] = []
    checked: list[str] = []
    ctx: SendContext | None = None
    try:
        if message not in session:
            session.add(message)
        session.flush()
        ctx = build_context(session, message, clock=clock, extras=extras)
    except Exception:  # noqa: BLE001
        log.exception("building the send context failed for message %s", getattr(message, "id", None))
        blocks.append(GateBlock("context", "gate:context:error"))
    if ctx is not None:
        for name, module in GATES:
            checked.append(name)
            blocks += _run_gate(name, module, ctx)

    report = GateReport(allowed=not blocks, blocks=blocks, checked=checked)
    now = clock.now()
    campaign_id = ctx.campaign.id if ctx is not None and ctx.campaign is not None else None
    for b in blocks:
        record_event(
            session,
            entity_type="message",
            entity_id=message.id,
            type="gate.blocked",
            actor_type="system",
            actor_id="send_gates",
            campaign_id=campaign_id,
            payload={
                "gate": b.gate,
                "reason": b.reason,
                "channel": message.channel,
                "lead_id": message.lead_id,
            },
            clock=clock,
        )
    results = dict(message.gate_results or {})
    results.update(
        {
            "allowed": report.allowed,
            "blocks": [b.as_dict() for b in blocks],
            "checked": checked,
            "checked_at": now.astimezone(UTC).isoformat(),
        }
    )
    message.gate_results = results
    if not report.allowed:
        message.status = "blocked"
    session.flush()
    return report
