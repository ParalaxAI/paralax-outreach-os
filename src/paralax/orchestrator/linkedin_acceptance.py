"""Which send-only connection requests were accepted (owner, 12 Dec 2026). Read-only on LinkedIn.

Accepting a request doesn't always start a chat, and reading each person's profile to check would cost a
profile read each. Instead, for every LinkedIn account with requests from an active or paused send-only
campaign, about every 2-3 hours (jittered, any time of day) we list two things with cheap list calls:

* the account's connection requests **still waiting** (Unipile v2 ``GET /{acc}/users/me/relation-requests
  ?type=sent``, every page; at most 150 can wait), and
* its **connections**, most recent first (``GET /{acc}/users/me/relations``), back to the oldest request we
  are still checking.

A person whose request is no longer waiting AND who is among the connections accepted: the contact point is
marked connected (``chat_sends.mark_linkedin_connected``: the same marker the chat poll sets when a new chat
shows an acceptance), the accept time is the connection's ``created_at`` (else when we noticed), and the rest
of the company is held at once. A person who is neither waiting nor connected for ``GONE_GRACE`` is recorded
as "withdrawn or declined" (never as accepted). Matching is by LinkedIn member id (``ACoAA...``, stored by the
profile check before a request) or by profile slug (requests imported as already sent have only the link).

Nothing runs while the go-live hold is on (as with profile reads), nor on a paused, banned or retired account.
A LinkedIn refusal (401/403, a platform limit) pauses the account and alerts the owner, as on every other
LinkedIn call. No message is ever sent from here.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Campaign, ContactPoint, Lead, Message, SendingAccount
from paralax.domain import send_only as so
from paralax.orchestrator.errors import ChannelProblem, Permanent, Retryable
from paralax.orchestrator.handlers import JobContext, handler

log = logging.getLogger(__name__)

JOB_KIND = "linkedin.acceptance_poll"
NEXT_KEY = "acceptance_next_at"  # SendingAccount.health: when this account is checked next
LAST_KEY = "acceptance_checked_at"
EVERY_MINUTES = (120, 180)  # jittered gap between two checks of one account
GONE_GRACE = timedelta(hours=48)  # neither waiting nor connected this long -> withdrawn or declined
PAGE = (
    50  # UNVERIFIED maximum page size for LinkedIn on these routes (the reference leaves it to the provider)
)
PENDING_PAGES_MAX = 10  # 500 waiting requests; the owner's cap is 150
RELATION_PAGES_MAX = 20  # 1,000 most recent connections
SENT = ("sent", "delivered")
SKIP_ACCOUNT = ("paused", "banned", "suspended", "retired", "connecting")
CAMPAIGN_STATUSES = ("active", "paused")
MSG_KEY = "send_only"


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _parse(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        return _aware(datetime.fromisoformat(str(v)))
    except ValueError:
        return None


def slug_of(cp: ContactPoint) -> str:
    """The profile slug of a LinkedIn contact point (``linkedin.com/in/<slug>``), lower-case."""
    v = (cp.value_normalized or "").strip().rstrip("/")
    return v.split("/in/", 1)[1].lower() if "/in/" in v else ""


def _meta(msg: Message) -> dict[str, Any]:
    m = (msg.gate_results or {}).get(MSG_KEY)
    return dict(m) if isinstance(m, dict) else {}


def _set_meta(msg: Message, **values: Any) -> None:
    gr = dict(msg.gate_results or {})
    cur = gr.get(MSG_KEY) if isinstance(gr.get(MSG_KEY), dict) else {}
    new = {**cur, **values}
    gr[MSG_KEY] = {k: v for k, v in new.items() if v is not None}
    msg.gate_results = gr


@dataclass
class Candidate:
    note: Message
    lead: Lead
    cp: ContactPoint
    sent_at: datetime

    @property
    def keys(self) -> set[str]:
        out = {k for k in (self.cp.provider_ref or "", slug_of(self.cp)) if k}
        return {k.lower() for k in out}


@dataclass
class Result:
    checked: int = 0
    accepted: int = 0
    waiting: int = 0
    gone: int = 0
    missing: int = 0
    held: int = 0
    accepted_leads: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, int]:
        return {
            "checked": self.checked,
            "accepted": self.accepted,
            "waiting": self.waiting,
            "gone": self.gone,
            "missing": self.missing,
            "held": self.held,
        }


def send_only_campaign_ids(session: Session) -> list[str]:
    return [
        c.id
        for c in session.scalars(select(Campaign).where(Campaign.status.in_(CAMPAIGN_STATUSES)))
        if so.is_send_only(c)
    ]


def candidates(session: Session, account_id: str, campaign_ids: list[str]) -> list[Candidate]:
    """Requests from ``account_id`` in these campaigns that are sent, not yet known accepted and not given up
    on (withdrawn or declined)."""
    if not campaign_ids:
        return []
    rows = session.execute(
        select(Message, Lead, ContactPoint)
        .join(Lead, Lead.id == Message.lead_id)
        .join(ContactPoint, ContactPoint.id == Message.contact_point_id)
        .where(
            Lead.campaign_id.in_(campaign_ids),
            Message.sending_account_id == account_id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
            Message.status.in_(SENT),
            ContactPoint.linkedin_connected_at.is_(None),
            ContactPoint.erased_at.is_(None),
        )
    ).all()
    out = []
    for msg, lead, cp in rows:
        if _meta(msg).get("invite") == "gone" or msg.sent_at is None:
            continue
        out.append(Candidate(msg, lead, cp, _aware(msg.sent_at)))  # type: ignore[arg-type]
    return out


def accounts_to_check(session: Session, now: datetime) -> list[tuple[SendingAccount, list[str]]]:
    """LinkedIn accounts with requests from an active or paused send-only campaign, due for a check."""
    camp_ids = send_only_campaign_ids(session)
    if not camp_ids:
        return []
    acc_ids = set(
        session.scalars(
            select(Message.sending_account_id)
            .join(Lead, Lead.id == Message.lead_id)
            .where(
                Lead.campaign_id.in_(camp_ids),
                Message.linkedin_kind == "connection_note",
                Message.status.in_(SENT),
                Message.sending_account_id.is_not(None),
            )
            .distinct()
        )
    )
    out = []
    for acc in session.scalars(select(SendingAccount).where(SendingAccount.id.in_(acc_ids))):
        if acc.channel != "linkedin" or acc.status in SKIP_ACCOUNT or not acc.provider_account_ref:
            continue
        due = _parse((acc.health or {}).get(NEXT_KEY))
        if due is not None and due > now:
            continue
        out.append((acc, camp_ids))
    return out


def _pending(sender: Any, ref: str) -> set[str]:
    keys: set[str] = set()
    cursor: str | None = None
    for _ in range(PENDING_PAGES_MAX):
        page = sender.sent_invitations(ref, limit=PAGE, cursor=cursor)
        for inv in page.items:
            keys.update(k.lower() for k in (inv.provider_id, inv.public_identifier) if k)
        cursor = page.cursor
        if not cursor or not page.items:
            return keys
    raise Retryable(f"more than {PENDING_PAGES_MAX * PAGE} waiting requests listed; check stopped")


def _connections(sender: Any, ref: str, since: datetime) -> dict[str, datetime | None]:
    """Connections made since ``since`` (most recent first, stopping at the first older page); key -> when."""
    found: dict[str, datetime | None] = {}
    cursor: str | None = None
    for _ in range(RELATION_PAGES_MAX):
        page = sender.relations(ref, limit=PAGE, cursor=cursor)
        older = False
        for rel in page.items:
            for k in (rel.provider_id, rel.public_identifier):
                if k:
                    found.setdefault(k.lower(), rel.created_at)
            if rel.created_at is not None and rel.created_at < since:
                older = True
        cursor = page.cursor
        if older or not cursor or not page.items:
            break
    return found


def check_account(
    session: Session, account: SendingAccount, sender: Any, cands: list[Candidate], clock: Clock
) -> Result:
    """One account: compare our sent requests with LinkedIn's waiting list and connections."""
    from paralax.orchestrator.chat_sends import mark_linkedin_connected
    from paralax.orchestrator.send_only import hold_company_now

    now = clock.now()
    res = Result(checked=len(cands))
    ref = account.provider_account_ref or ""
    pending = _pending(sender, ref)
    oldest = min(c.sent_at for c in cands) - timedelta(days=1)
    connected = _connections(sender, ref, oldest)
    for c in cands:
        keys = c.keys
        if keys & pending:
            res.waiting += 1
            if _meta(c.note).get("missing_since"):
                _set_meta(c.note, missing_since=None)
            continue
        hit = next((k for k in keys if k in connected), None)
        if hit is not None:
            made = connected[hit]
            at = max(made, c.sent_at) if made is not None else now
            c.cp.linkedin_connected_at = at
            mark_linkedin_connected(session, c.cp, account, clock=clock, queue_followup=False)
            _set_meta(
                c.note,
                accepted_at=at.astimezone(UTC).isoformat(),
                accepted_source="relations",
                accepted_time_estimated=made is None,
                missing_since=None,
            )
            record_event(
                session,
                entity_type="lead",
                entity_id=c.lead.id,
                type="send_only.accepted",
                actor_type="system",
                actor_id="linkedin_acceptance",
                campaign_id=c.lead.campaign_id,
                payload={
                    "message_id": c.note.id,
                    "accepted_at": at.astimezone(UTC).isoformat(),
                    "estimated": made is None,
                    "sending_account_id": account.id,
                },
                clock=clock,
            )
            res.accepted += 1
            res.accepted_leads.append(c.lead.id)
            res.held += hold_company_now(session, c.lead, clock)
            continue
        if now - c.sent_at < GONE_GRACE:
            res.waiting += 1  # just sent: LinkedIn's lists may not show it yet
            continue
        since = _parse(_meta(c.note).get("missing_since"))
        if since is None:
            _set_meta(c.note, missing_since=now.astimezone(UTC).isoformat())
            res.missing += 1
            continue
        if now - since < GONE_GRACE:
            res.missing += 1
            continue
        _set_meta(c.note, invite="gone", gone_at=now.astimezone(UTC).isoformat())
        record_event(
            session,
            entity_type="lead",
            entity_id=c.lead.id,
            type="send_only.invite_gone",
            actor_type="system",
            actor_id="linkedin_acceptance",
            campaign_id=c.lead.campaign_id,
            payload={
                "message_id": c.note.id,
                "why": "withdrawn or declined",
                "missing_since": since.isoformat(),
            },
            clock=clock,
        )
        res.gone += 1
    session.flush()
    return res


def _next_check(now: datetime, rng: random.Random) -> str:
    return (now + timedelta(minutes=rng.uniform(*EVERY_MINUTES))).astimezone(UTC).isoformat()


def poll_acceptances(
    session: Session,
    clock: Clock,
    *,
    sender_for: Any = None,
    rng: random.Random | None = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Check every due account. Writes only through ``session``."""
    from paralax.services.ops import is_held

    if is_held(session):
        return {"skipped": "testing mode is on"}  # no LinkedIn reads before GO LIVE (as profile reads)
    if sender_for is None:
        from paralax.orchestrator.chat_sends import chat_sender_for

        sender_for = chat_sender_for
    rng = rng or random.Random()  # noqa: S311 - scheduling jitter, not security
    now = clock.now()
    totals: dict[str, Any] = {"accounts": 0, "failed": 0, "paused": 0}
    for account, camp_ids in accounts_to_check(session, now):
        cands = candidates(session, account.id, camp_ids)
        health = dict(account.health or {})
        health[NEXT_KEY] = _next_check(now, rng)
        if not cands:
            account.health = health
            continue
        try:
            with session.begin_nested():
                sender = sender_for(account)
                if not callable(getattr(sender, "sent_invitations", None)):
                    raise Permanent(f"no connection-request listing for provider {account.provider!r}")
                res = check_account(session, account, sender, cands, clock)
        except ChannelProblem as exc:
            from paralax.services.account_controls import pause_for_platform_problem

            pause_for_platform_problem(
                session,
                account,
                reason=f"while checking accepted requests: {exc}",
                clock=clock,
                actor_id="linkedin_acceptance",
            )
            totals["paused"] += 1
            continue
        except Exception as exc:  # noqa: BLE001 - one account never stops the others
            log.warning(
                "acceptance check failed for %s: %s: %s", account.id, type(exc).__name__, str(exc)[:200]
            )
            totals["failed"] += 1
            account.health = health
            continue
        health[LAST_KEY] = now.astimezone(UTC).isoformat()
        account.health = health
        record_event(
            session,
            entity_type="sending_account",
            entity_id=account.id,
            type="linkedin.acceptance_checked",
            actor_type="system",
            actor_id="linkedin_acceptance",
            payload=res.as_dict(),
            job_id=job_id,
            clock=clock,
        )
        totals["accounts"] += 1
        for k, v in res.as_dict().items():
            totals[k] = totals.get(k, 0) + v
    session.flush()
    return totals


@handler(JOB_KIND)
def handle_acceptance_poll(ctx: JobContext, job: Any) -> dict[str, Any]:
    return poll_acceptances(ctx.session, ctx.clock, job_id=job.id)
