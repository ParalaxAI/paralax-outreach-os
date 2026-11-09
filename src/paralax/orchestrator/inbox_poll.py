"""Poll our email sending accounts for replies. Only mail that matches OUR threads is stored.

For each email account: read new messages since the stored UID (IMAP for real inboxes, the seed mailbox
for `provider="seed"`), match each one to our own sent messages (`match_inbound`; anything else is ignored
and never stored), then:
- bounce → the contact point is marked failed, the message bounced, the account's bounce count updated
- auto-reply (out of office) → stored for the timeline, not treated as a reply
- a real reply → stored, then `process_inbound` (STOP → suppressed everywhere + Do-not-contact; any other
  reply → Replied + company lock)
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from paralax.db.events import record_event
from paralax.db.models import ContactPoint, Lead, Message, SendingAccount, Thread
from paralax.orchestrator.handlers import JobContext, handler

log = logging.getLogger(__name__)

IMAP_PROVIDERS = ("own_smtp", "smtp", "mailforge", "zapmail", "maildoso", "google_workspace", "microsoft365")


def _reader_for(account: SendingAccount, session: Any, clock: Any) -> Any | None:
    from paralax.adapters.registry import get_adapter

    if account.provider == "seed":
        return get_adapter("inbox", "seed", session=session, clock=clock)
    if account.provider in IMAP_PROVIDERS:
        return get_adapter("inbox", "imap", session=session, clock=clock)
    return None  # fake / chat providers have no inbox to poll


def _store_inbound(session: Any, inbound: Any, lead_id: str, thread_id: str | None) -> Message:
    msg = Message(
        lead_id=lead_id,
        channel="email",
        direction="in",
        thread_id=thread_id,
        subject=inbound.subject[:300],
        body=inbound.text_body or inbound.raw_text,
        provider_message_id=inbound.message_id or "",
        status="delivered",
        received_at=inbound.received_at,
    )
    session.add(msg)
    session.flush()
    if thread_id:
        t = session.get(Thread, thread_id)
        if t is not None:
            t.last_inbound_at = inbound.received_at
    return msg


@handler("inbox.poll")
def poll_inboxes(ctx: JobContext, job: Any) -> dict[str, Any]:
    from paralax.adapters.capabilities.inbox import match_inbound
    from paralax.orchestrator.inbound import process_inbound

    s, clock = ctx.session, ctx.clock
    totals = {"fetched": 0, "ours": 0, "ignored": 0, "bounces": 0, "auto_replies": 0, "replies": 0}
    for account in s.scalars(select(SendingAccount).where(SendingAccount.channel == "email")):
        reader = _reader_for(account, s, clock)
        if reader is None:
            continue
        last_uid = int((account.config or {}).get("inbox_last_uid", 0))
        try:
            items = reader.fetch_since(account, last_uid)
        except Exception as exc:  # noqa: BLE001 - one bad inbox must not stop the others
            log.warning("inbox poll failed for %s: %s", account.address, type(exc).__name__)
            continue
        for inbound in items:
            totals["fetched"] += 1
            last_uid = max(last_uid, inbound.uid)
            match = match_inbound(s, inbound)
            if match is None:
                totals["ignored"] += 1  # not ours: never stored
                continue
            lead_id, thread_id = match
            totals["ours"] += 1
            lead = s.get_one(Lead, lead_id)
            if inbound.bounce:
                totals["bounces"] += 1
                sent = s.scalars(
                    select(Message).where(Message.provider_message_id == (inbound.original_message_id or ""))
                ).first()
                if sent is not None:
                    sent.status = "bounced"
                    if sent.contact_point_id:
                        cp = s.get(ContactPoint, sent.contact_point_id)
                        if cp is not None:
                            from paralax.agents.contact_finder.persist import record_hard_bounce

                            # CF-018 (locked): failed at once, counted against its source, re-find queued
                            record_hard_bounce(s, cp, clock=clock, smtp=str(inbound.bounce_status or ""))
                health = dict(account.health or {})
                health["bounces"] = int(health.get("bounces", 0)) + 1
                account.health = health
                record_event(
                    s,
                    entity_type="lead",
                    entity_id=lead.id,
                    type="message.bounced",
                    actor_type="system",
                    actor_id="inbox",
                    campaign_id=lead.campaign_id,
                    payload={"status": inbound.bounce_status},
                    clock=clock,
                )
                continue
            msg = _store_inbound(s, inbound, lead_id, thread_id)
            if inbound.auto_submitted:
                totals["auto_replies"] += 1
                record_event(
                    s,
                    entity_type="lead",
                    entity_id=lead.id,
                    type="message.auto_reply",
                    actor_type="system",
                    actor_id="inbox",
                    campaign_id=lead.campaign_id,
                    payload={"message_id": msg.id},
                    clock=clock,
                )
                continue
            totals["replies"] += 1
            record_event(
                s,
                entity_type="lead",
                entity_id=lead.id,
                type="message.received",
                actor_type="system",
                actor_id="inbox",
                campaign_id=lead.campaign_id,
                payload={"message_id": msg.id, "channel": "email"},
                clock=clock,
            )
            process_inbound(s, lead=lead, message=msg, clock=clock, job_id=job.id)
        cfg = dict(account.config or {})
        cfg["inbox_last_uid"] = last_uid
        account.config = cfg
    return totals
