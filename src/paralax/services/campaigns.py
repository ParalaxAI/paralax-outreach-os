"""Campaigns, Direction Briefs and approvals (Gate 1). Pure DB logic: no web, no commits.

Callers own the transaction: every function here only adds/flushes; the caller commits.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from paralax.agents.market_mapper.brief_validation import validate_brief
from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event
from paralax.db.models import (
    Approval,
    Brief,
    Campaign,
    CampaignCompany,
    Event,
    Job,
    Lead,
    Message,
    MessageClaim,
    NumberAllowlist,
    User,
)
from paralax.db.models.campaigns import ARCHIVED

APPROVAL_KINDS = (
    "brief",
    "target_list",
    "message_sample",
    "decision",
    "escalation",
    "research_plan",
    "enquiry_script",
)
DECISIONS = ("approved", "rejected", "changes_requested")
RESEARCH_GUIDANCE_MAX = 1500  # "How should we research?" (owner decision M1)


class ApprovalError(Exception):
    """Base class for approval problems shown to the user."""


class ApprovalNotFound(ApprovalError):
    pass


class ApprovalAlreadyDecided(ApprovalError):
    pass


class StaleApproval(ApprovalError):
    """The subject changed after the snapshot was taken (or cannot be verified): refuse to approve."""


# ---------------------------------------------------------------- helpers


def _lazy(module: str, attr: str) -> Any:
    """Import a collaborator at call time (built in parallel by other modules)."""
    return getattr(importlib.import_module(module), attr)


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_limits(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Limits in one shape: budget (number, raw string if unparseable, or None), channels, languages,
    do_not_target (list of non-empty lines)."""
    raw = raw or {}
    budget: Any = raw.get("budget")
    if isinstance(budget, str):
        text = budget.strip().replace(",", "")
        if not text:
            budget = None
        else:
            try:
                budget = float(text)
            except ValueError:
                budget = budget.strip()
    elif isinstance(budget, int | float) and not isinstance(budget, bool):
        budget = float(budget)
    dnt = raw.get("do_not_target") or []
    if isinstance(dnt, str):
        dnt = dnt.splitlines()
    # "What makes a good target?" (QL-039): kept only when given, so older briefs keep their shape and hash
    good = str(raw.get("good_target") or "").strip()[:1000]
    # "Emails a week" (owner, 29 Nov 2026): kept only when given and Email is allowed (older briefs keep
    # their shape and hash)
    try:
        epw = int(str(raw.get("emails_per_week") or "").replace(",", "").strip() or 0)
    except ValueError:
        epw = 0
    chans = {str(c).strip().lower() for c in (raw.get("channels_allowed") or raw.get("channels") or [])}
    targeting = {}
    if "targeting" in raw:
        from paralax.services.campaign_targeting import normalize_targeting

        targeting = {"targeting": normalize_targeting(raw["targeting"])}
    return {
        **targeting,
        **({"good_target": good} if good else {}),
        **({"emails_per_week": epw} if epw > 0 and "email" in chans else {}),
        "budget": budget,
        "channels_allowed": sorted(
            {
                str(c).strip().lower()
                for c in (raw.get("channels_allowed") or raw.get("channels") or [])
                if str(c).strip()
            }
        ),
        "languages": sorted({str(x).strip().lower() for x in raw.get("languages") or [] if str(x).strip()}),
        "do_not_target": [line.strip() for line in dnt if str(line).strip()],
    }


def brief_content(brief: Brief) -> dict[str, Any]:
    """The hashed content of a brief: the five fields (goal = number + metric + date), price hint, limits."""
    return {
        "direction": brief.direction or "",
        "offer": brief.offer or "",
        "offer_price_hint": brief.offer_price_hint or "",
        "geography": brief.geography or "",
        "goal_number": brief.goal_number,
        "goal_metric": brief.goal_metric or "",
        "goal_date": brief.goal_date.isoformat() if brief.goal_date else None,
        "limits": brief.limits or {},
        "sender_name": brief.sender_name or "",
        "sender_company": brief.sender_company or "",
        "sender_signature": brief.sender_signature or "",
    } | (
        # "How should we research?" (M1) is hashed only when filled in, so briefs written before the field
        # existed keep their hashes (and their pending approvals stay valid).
        {"research_guidance": brief.research_guidance} if (brief.research_guidance or "").strip() else {}
    )


def brief_hash(brief: Brief) -> str:
    return sha256_hex(canonical_json(brief_content(brief)))


# Subject hashers recompute an approval subject's current content hash. Approving a subject type with no
# registered hasher fails closed (StaleApproval). Other modules register theirs with register_subject_hasher.
SubjectHasher = Callable[[Session, str], str | None]
SUBJECT_HASHERS: dict[str, SubjectHasher] = {}


def register_subject_hasher(subject_type: str, hasher: SubjectHasher) -> None:
    SUBJECT_HASHERS[subject_type] = hasher


def _brief_subject_hash(session: Session, subject_id: str) -> str | None:
    brief = session.get(Brief, subject_id)
    return brief_hash(brief) if brief else None


register_subject_hasher("brief", _brief_subject_hash)

# Side effects of a decision, per approval kind (target_list, message_sample, decision, ...).
ApprovalEffect = Callable[[Session, Approval, str, User, Clock], None]
APPROVAL_EFFECTS: dict[str, ApprovalEffect] = {}


def register_approval_effect(kind: str, effect: ApprovalEffect) -> None:
    APPROVAL_EFFECTS[kind] = effect


def load_approval_modules() -> None:
    """Import the modules that register hashers/effects for non-brief approval kinds."""
    import importlib

    for name in (
        "paralax.services.target_lists",
        "paralax.services.batches",
        "paralax.services.decisions",
        "paralax.services.research_plans",
        "paralax.services.enquiry_scripts",
    ):
        importlib.import_module(name)


def campaign_today(campaign: Campaign, clock: Clock) -> date:
    try:
        tz = ZoneInfo(campaign.timezone or "Asia/Dubai")
    except (KeyError, ValueError):  # bad tz name must not break validation
        tz = ZoneInfo("Asia/Dubai")
    return clock.now().astimezone(tz).date()


# ---------------------------------------------------------------- campaigns and briefs


def create_campaign(
    session: Session,
    *,
    name: str,
    timezone: str = "Asia/Dubai",
    target_countries: list[str] | None = None,
    owner_user_id: str | None,
    clock: Clock | None = None,
) -> Campaign:
    clock = clock or SystemClock()
    name = (name or "").strip()
    if not name:
        raise ValueError("Campaign name is required.")
    ZoneInfo(timezone)  # raises for an unknown time zone
    countries = to_iso_codes(target_countries or ["AE"]) or ["AE"]
    campaign = Campaign(
        name=name, timezone=timezone, target_countries=countries, owner_user_id=owner_user_id, status="draft"
    )
    session.add(campaign)
    session.flush()
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.created",
        actor_type="user",
        actor_id=owner_user_id or "",
        campaign_id=campaign.id,
        payload={"name": name, "timezone": timezone, "target_countries": countries},
        clock=clock,
    )
    return campaign


def to_iso_codes(values: list[str]) -> list[str]:
    """Country names or codes -> ISO codes, in order, without repeats. Raises ValueError (plain English)."""
    from paralax.domain.countries import to_iso

    out: list[str] = []
    for raw in values:
        if not raw or not str(raw).strip():
            continue
        code = to_iso(str(raw))
        if code is None:
            raise ValueError(f'"{raw}" is not a country we recognise. Pick the country from the list.')
        if code not in out:
            out.append(code)
    return out


def normalize_campaign_countries(
    session: Session, clock: Clock | None = None
) -> list[tuple[str, list, list]]:
    """Repair campaigns whose countries were stored as names (e.g. "UNITED ARAB EMIRATES" -> "AE").
    Unknown values are left as they are. Returns (campaign name, before, after) for each change."""
    from paralax.domain.countries import to_iso

    changed = []
    for c in session.scalars(select(Campaign)):
        before = list(c.target_countries or [])
        after: list[str] = []
        for v in before:
            code = to_iso(str(v)) or str(v)
            if code not in after:
                after.append(code)
        if after != before:
            c.target_countries = after
            record_event(
                session,
                entity_type="campaign",
                entity_id=c.id,
                type="campaign.countries_normalized",
                actor_type="system",
                campaign_id=c.id,
                payload={"before": before, "after": after},
                clock=clock,
            )
            changed.append((c.name, before, after))
    session.flush()
    return changed


def latest_brief(session: Session, campaign_id: str) -> Brief | None:
    return session.scalars(
        select(Brief).where(Brief.campaign_id == campaign_id).order_by(Brief.version.desc()).limit(1)
    ).first()


def _supersede_pending_brief_approvals(session: Session, campaign_id: str, clock: Clock) -> int:
    pending = session.scalars(
        select(Approval).where(
            Approval.campaign_id == campaign_id, Approval.kind == "brief", Approval.status == "pending"
        )
    ).all()
    for approval in pending:
        approval.status = "superseded"
        approval.decided_at = clock.now()
    return len(pending)


# ------------------------------------------------------------------------------------------ archive


def archive_campaign(session: Session, campaign: Campaign, *, user_id: str, clock: Clock) -> dict[str, int]:
    """Archive a campaign instead of deleting it: it leaves every list, its queued and parked work is
    cancelled, and its pending approvals are withdrawn. Nothing is deleted. The send gate already blocks
    any campaign that is not active, so an archived campaign can never send."""
    if campaign.status == ARCHIVED:
        return {"jobs": 0, "approvals": 0}
    previous = campaign.status
    jobs = list(
        session.scalars(
            select(Job).where(Job.campaign_id == campaign.id, Job.status.in_(("queued", "waiting")))
        )
    )
    for job in jobs:
        job.status = "cancelled"
        job.waiting_for = None
    approvals = list(
        session.scalars(
            select(Approval).where(Approval.campaign_id == campaign.id, Approval.status == "pending")
        )
    )
    for approval in approvals:
        approval.status = "superseded"
        approval.decided_at = clock.now()
    campaign.status = ARCHIVED
    session.flush()
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.archived",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={
            "previous_status": previous,
            "cancelled_jobs": len(jobs),
            "withdrawn_approvals": [a.id for a in approvals],
        },
        clock=clock,
    )
    return {"jobs": len(jobs), "approvals": len(approvals)}


def restore_campaign(session: Session, campaign: Campaign, *, user_id: str, clock: Clock) -> str:
    """Bring an archived campaign back with the status it had. Work cancelled by the archive is not
    restarted, and withdrawn approvals stay withdrawn. Returns the restored status."""
    if campaign.status != ARCHIVED:
        return campaign.status
    last = session.scalars(
        select(Event)
        .where(Event.entity_id == campaign.id, Event.type == "campaign.archived")
        .order_by(Event.occurred_at.desc())
    ).first()
    previous = str((last.payload or {}).get("previous_status") or "draft") if last else "draft"
    campaign.status = previous if previous != ARCHIVED else "draft"
    session.flush()
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.restored",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={"status": campaign.status},
        clock=clock,
    )
    return campaign.status


# URLs, bare domains and email addresses: mail clients turn all of them into links.
_LINK_IN_SIGNATURE = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|ae|io|co|net|org|ai|sa)\b", re.I)


def _clean_signature(signature: str) -> str:
    """Plain text, no links: message 1 carries no link anywhere, signature included (locked content rule)."""
    sig = "\n".join(line.rstrip() for line in (signature or "").strip().splitlines())
    if _LINK_IN_SIGNATURE.search(sig):
        raise ValueError("the signature can't contain a link (message 1 never carries links)")
    return sig[:600]


def submit_brief(
    session: Session,
    campaign: Campaign,
    *,
    direction: str,
    offer: str,
    geography: str,
    goal_number: Any,
    goal_metric: str,
    goal_date: Any,
    offer_price_hint: str = "",
    limits: dict[str, Any] | None = None,
    sender_name: str = "",
    sender_company: str = "Paralax AI",
    sender_signature: str = "",
    research_guidance: str = "",
    user_id: str | None,
    clock: Clock | None = None,
) -> Brief:
    """Store a new brief version and validate it. Valid -> pending brief approval; invalid -> returned."""
    clock = clock or SystemClock()
    norm_limits = normalize_limits(limits)
    previous = latest_brief(session, campaign.id)
    if previous and (previous.limits or {}).get("targeting") and "targeting" not in norm_limits:
        from paralax.services.campaign_targeting import normalize_targeting

        # Editing goal/budget through the legacy form must not discard an agency's approved audience.
        norm_limits["targeting"] = normalize_targeting(
            {
                **previous.limits["targeting"],
                "geography": (geography or "").strip(),
                "countries": list(campaign.target_countries),
            }
        )
    result = validate_brief(
        direction,
        offer,
        geography,
        goal_number,
        goal_metric,
        goal_date,
        norm_limits,
        today=campaign_today(campaign, clock),
    )
    version = (
        session.scalar(select(func.max(Brief.version)).where(Brief.campaign_id == campaign.id)) or 0
    ) + 1
    validation: dict[str, Any] = result.as_dict()
    raw_inputs = {}
    if result.goal_number is None and goal_number not in (None, ""):
        raw_inputs["goal_number"] = str(goal_number)
    if result.goal_date is None and goal_date not in (None, ""):
        raw_inputs["goal_date"] = str(goal_date)
    if raw_inputs:
        validation["raw"] = raw_inputs

    brief = Brief(
        campaign_id=campaign.id,
        version=version,
        direction=(direction or "").strip(),
        offer=(offer or "").strip(),
        offer_price_hint=(offer_price_hint or "").strip(),
        geography=(geography or "").strip(),
        goal_number=result.goal_number,
        goal_metric=(goal_metric or "").strip(),
        goal_date=result.goal_date,
        limits=norm_limits,
        sender_name=(sender_name or "").strip(),
        sender_company=(sender_company or "").strip() or "Paralax AI",
        sender_signature=_clean_signature(sender_signature),
        research_guidance=(research_guidance or "").strip()[:RESEARCH_GUIDANCE_MAX],
        validation=validation,
        created_by=user_id,
    )
    brief.content_hash = brief_hash(brief)
    session.add(brief)
    session.flush()

    # A newer brief always replaces any older one still waiting for approval.
    superseded = _supersede_pending_brief_approvals(session, campaign.id, clock)

    if not result.ok:
        campaign.status = "brief_returned"
        record_event(
            session,
            entity_type="brief",
            entity_id=brief.id,
            type="brief.returned",
            actor_type="agent",
            actor_id="market_mapper",
            campaign_id=campaign.id,
            payload={"version": version, "reasons": result.reasons, "submitted_by": user_id or ""},
            clock=clock,
        )
        session.flush()
        return brief

    approval = Approval(
        kind="brief",
        campaign_id=campaign.id,
        subject_type="brief",
        subject_id=brief.id,
        snapshot_hash=brief.content_hash,
        snapshot=brief_content(brief),
        status="pending",
        requested_by=user_id or "",
    )
    session.add(approval)
    campaign.status = "brief_pending"
    session.flush()
    record_event(
        session,
        entity_type="brief",
        entity_id=brief.id,
        type="brief.submitted",
        actor_type="user",
        actor_id=user_id or "",
        campaign_id=campaign.id,
        payload={"version": version, "approval_id": approval.id, "superseded": superseded},
        clock=clock,
    )
    session.flush()
    return brief


# ---------------------------------------------------------------- approvals


def pending_approvals(session: Session, kind: str | None = None) -> list[Approval]:
    stmt = select(Approval).where(Approval.status == "pending")
    if kind:
        stmt = stmt.where(Approval.kind == kind)
    return list(session.scalars(stmt.order_by(Approval.created_at)).all())


def pending_approval_counts(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Approval.kind, func.count()).where(Approval.status == "pending").group_by(Approval.kind)
    ).all()
    return {kind: int(n) for kind, n in rows}


def _current_subject_hash(session: Session, approval: Approval) -> str | None:
    hasher = SUBJECT_HASHERS.get(approval.subject_type)
    if hasher is None:
        return None
    return hasher(session, approval.subject_id)


def _rebuild_allowlist(session: Session, campaign: Campaign, brief: Brief) -> int:
    allowlist_from_brief = _lazy("paralax.domain.evidence", "allowlist_from_brief")
    items = list(allowlist_from_brief(brief))
    # Replace previous rows for the campaign. Rows already cited by a message claim are kept (FK) but
    # belong to an older brief_id, so gates must match brief_id == campaign.approved_brief_id.
    cited = select(MessageClaim.allowlist_id).where(MessageClaim.allowlist_id.is_not(None))
    session.execute(
        delete(NumberAllowlist)
        .where(NumberAllowlist.campaign_id == campaign.id, NumberAllowlist.id.not_in(cited))
        .execution_options(synchronize_session=False)
    )
    for item in items:
        session.add(
            NumberAllowlist(
                campaign_id=campaign.id,
                brief_id=brief.id,
                value=float(item.value),
                unit=str(getattr(item, "unit", "") or "")[:32],
                source_field=str(getattr(item, "source_field", "") or "offer")[:32],
                text=str(getattr(item, "text", "") or "")[:200],
            )
        )
    return len(items)


def _on_brief_decided(session: Session, approval: Approval, decision: str, user: User, clock: Clock) -> None:
    brief = session.get(Brief, approval.subject_id)
    if brief is None:
        raise ApprovalError("The brief for this approval no longer exists.")
    campaign = session.get(Campaign, brief.campaign_id)
    if campaign is None:
        raise ApprovalError("The campaign for this brief no longer exists.")
    if decision != "approved":
        campaign.status = "brief_returned"
        return
    if not (brief.validation or {}).get("ok"):
        raise StaleApproval("This brief did not pass validation and cannot be approved.")
    from paralax.domain.send_only import is_send_only

    if is_send_only(campaign):
        # owner, 10 Dec 2026: a send-only campaign never researches; it starts with its own Start button
        raise ApprovalError("This is a send-only campaign: use Start on the campaign page instead.")
    brief.approved_at = clock.now()
    campaign.approved_brief_id = brief.id
    campaign.status = "active"
    count = _rebuild_allowlist(session, campaign, brief)
    enqueue = _lazy("paralax.orchestrator.queue", "enqueue")
    enqueue(
        session,
        kind="research.start",
        payload={"campaign_id": campaign.id, "brief_id": brief.id},
        idempotency_key=f"research.start:{brief.id}",
        campaign_id=campaign.id,
        clock=clock,
    )
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.activated",
        actor_type="user",
        actor_id=user.id,
        campaign_id=campaign.id,
        payload={"brief_id": brief.id, "version": brief.version, "allowlist_items": count},
        clock=clock,
    )


def decide_approval(
    session: Session,
    approval_id: str,
    *,
    user: User,
    decision: str,
    notes: str = "",
    clock: Clock | None = None,
) -> Approval:
    """Record a human decision. Approving re-checks the snapshot hash and refuses if the subject changed.

    Repeating the same decision on an already-decided approval is a no-op (no second side effect).
    """
    clock = clock or SystemClock()
    if decision not in DECISIONS:
        raise ApprovalError(f"Unknown decision '{decision}'.")
    load_approval_modules()
    approval = session.get(Approval, approval_id)
    if approval is None:
        raise ApprovalNotFound("Approval not found.")
    if approval.kind == "message_sample" and approval.campaign_id:
        # Serialize release with workspace edits: an old approval must never release revised text.
        session.get(Campaign, approval.campaign_id, with_for_update=True)
        session.refresh(approval)
    if approval.status != "pending":
        if approval.status == decision:
            return approval
        raise ApprovalAlreadyDecided(f"This approval is already {approval.status.replace('_', ' ')}.")

    if decision == "approved":
        current = _current_subject_hash(session, approval)
        if current is None:
            raise StaleApproval(
                f"Cannot verify the current content of this {approval.subject_type}; refusing to approve."
            )
        if current != approval.snapshot_hash:
            raise StaleApproval(
                "The content changed after this approval was requested. Review the new version instead."
            )

    approval.status = decision
    approval.decided_by = user.id
    approval.decided_at = clock.now()
    approval.notes = (notes or "").strip()

    if approval.kind == "brief":
        _on_brief_decided(session, approval, decision, user, clock)
    elif approval.kind in APPROVAL_EFFECTS:
        APPROVAL_EFFECTS[approval.kind](session, approval, decision, user, clock)

    record_event(
        session,
        entity_type="approval",
        entity_id=approval.id,
        type="approval.decided",
        actor_type="user",
        actor_id=user.id,
        campaign_id=approval.campaign_id,
        payload={
            "kind": approval.kind,
            "decision": decision,
            "notes": approval.notes,
            "subject_type": approval.subject_type,
            "subject_id": approval.subject_id,
            "snapshot_hash": approval.snapshot_hash,
        },
        clock=clock,
    )
    session.flush()
    return approval


# ---------------------------------------------------------------- lead timeline


@dataclass
class TimelineItem:
    at: datetime
    type: str
    entity_type: str
    entity_id: str
    actor_type: str
    actor_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    event_id: str = ""

    @property
    def summary(self) -> str:
        p = self.payload or {}
        if self.type == "lead.state_changed":
            text = f"{p.get('from', '?')} → {p.get('to', '?')}"
            return f"{text} ({p['reason']})" if p.get("reason") else text
        parts = [f"{k}: {v}" for k, v in p.items() if v not in (None, "", [], {})]
        return "; ".join(parts)[:400]


def lead_timeline(session: Session, lead_id: str) -> list[TimelineItem]:
    """Events for the lead, its messages, and its company (campaign_company and company), oldest first."""
    lead = session.get(Lead, lead_id)
    if lead is None:
        return []
    ids: set[str] = {lead.id, lead.campaign_company_id}
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    if cc is not None:
        ids.add(cc.company_id)
    ids.update(session.scalars(select(Message.id).where(Message.lead_id == lead.id)).all())
    events = session.scalars(
        select(Event).where(Event.entity_id.in_(ids)).order_by(Event.occurred_at, Event.id)
    ).all()
    return [
        TimelineItem(
            at=e.occurred_at,
            type=e.type,
            entity_type=e.entity_type,
            entity_id=e.entity_id,
            actor_type=e.actor_type,
            actor_id=e.actor_id,
            payload=dict(e.payload or {}),
            event_id=e.id,
        )
        for e in events
    ]
