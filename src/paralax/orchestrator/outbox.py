"""Send outbox: intent -> provider call -> result, each step in its own transaction.

If the process dies between intent and result the attempt stays ``intent``; it is later marked ``unknown``
and reconciled against the provider. An attempt that may have reached the provider is NEVER resent.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from paralax.core.clock import Clock
from paralax.core.logging import redact
from paralax.db.events import record_event
from paralax.db.models import HumanTask, Lead, Message, SendAttempt
from paralax.orchestrator.errors import OutcomeUnknown

log = logging.getLogger(__name__)

SendFn = Callable[[str, str], dict[str, Any]]
LookupFn = Callable[[str], dict[str, Any] | None]

# Statuses that mean "may have reached the provider": never call send_fn again for these.
NO_RESEND = ("intent", "sent", "unknown")


def _campaign_id(session: Session, message: Message) -> str | None:
    lead = session.get(Lead, message.lead_id)
    return lead.campaign_id if lead is not None else None


def _mark_sent(
    session: Session, attempt: SendAttempt, response: dict[str, Any], clock: Clock, how: str
) -> None:
    now = clock.now()
    attempt.status = "sent"
    attempt.provider_response = dict(response)
    attempt.resolved_at = now
    msg = session.get_one(Message, attempt.message_id)
    msg.status = "sent"
    msg.sent_at = msg.sent_at or now
    msg.provider_message_id = str(response.get("provider_message_id", "") or msg.provider_message_id)
    record_event(
        session,
        entity_type="message",
        entity_id=msg.id,
        type="message.sent",
        actor_type="system",
        actor_id="outbox",
        campaign_id=_campaign_id(session, msg),
        payload={
            "idempotency_key": attempt.idempotency_key,
            "how": how,
            "provider_message_id": msg.provider_message_id,
        },
        clock=clock,
    )


def _write_intent(
    factory: sessionmaker[Session], message_id: str, key: str, clock: Clock
) -> tuple[SendAttempt, bool]:
    """Returns (attempt, proceed). ``proceed`` is False when an earlier attempt forbids a resend."""
    with factory() as s:
        attempt = s.scalars(select(SendAttempt).where(SendAttempt.idempotency_key == key)).first()
        if attempt is not None and attempt.status in NO_RESEND:
            s.expunge(attempt)
            return attempt, False
        msg = s.get_one(Message, message_id)
        if attempt is None:
            attempt = SendAttempt(
                message_id=message_id, idempotency_key=key, status="intent", attempted_at=clock.now()
            )
            s.add(attempt)
        else:  # a definite earlier failure: the provider rejected it, so trying again is safe
            attempt.status = "intent"
            attempt.attempted_at = clock.now()
            attempt.resolved_at = None
        msg.status = "sending"
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
            existing = s.scalars(select(SendAttempt).where(SendAttempt.idempotency_key == key)).one()
            s.expunge(existing)
            return existing, False
        s.expunge(attempt)
        return attempt, True


def send_via_outbox(
    session_factory: sessionmaker[Session],
    message_id: str,
    send_fn: SendFn,
    *,
    clock: Clock,
    idempotency_key: str | None = None,
) -> SendAttempt:
    """Send ``message_id`` at most once per idempotency key. Returns the (detached) SendAttempt.

    ``send_fn(message_id, idempotency_key) -> dict`` must return the provider response including
    ``provider_message_id``. Raise ``OutcomeUnknown`` if the provider may or may not have accepted it.
    Exceptions are recorded and re-raised (ChannelProblem included).
    """
    key = idempotency_key or f"msg:{message_id}"

    # Step 1: intent, committed before the provider is touched.
    attempt, proceed = _write_intent(session_factory, message_id, key, clock)
    if not proceed:
        log.info("outbox: %s already %s; not calling the provider again", key, attempt.status)
        return attempt

    # Step 2: the provider call.
    try:
        response = send_fn(message_id, key)
    except Exception as exc:
        # Step 3 (failure): record and re-raise.
        with session_factory() as s:
            a = s.get_one(SendAttempt, attempt.id)
            unknown = isinstance(exc, OutcomeUnknown)
            a.status = "unknown" if unknown else "failed"
            a.provider_response = {"error": type(exc).__name__, "detail": redact(str(exc))[:2000]}
            a.resolved_at = None if unknown else clock.now()
            msg = s.get_one(Message, message_id)
            if not unknown:
                msg.status = "failed"
            record_event(
                s,
                entity_type="message",
                entity_id=message_id,
                type="message.send_unknown" if unknown else "message.send_failed",
                actor_type="system",
                actor_id="outbox",
                campaign_id=_campaign_id(s, msg),
                payload={"idempotency_key": key, "error": type(exc).__name__},
                clock=clock,
            )
            s.commit()
        raise

    # Step 3 (success).
    with session_factory() as s:
        a = s.get_one(SendAttempt, attempt.id)
        _mark_sent(s, a, response or {}, clock, how="provider_response")
        s.commit()
        s.expunge(a)
        return a


def mark_stale_intents_unknown(session: Session, clock: Clock, older_than_seconds: int = 120) -> int:
    """Intents older than the threshold had their process die mid-send: their outcome is unknown."""
    cutoff = clock.now() - timedelta(seconds=older_than_seconds)
    n = 0
    for a in session.scalars(
        select(SendAttempt).where(SendAttempt.status == "intent", SendAttempt.attempted_at < cutoff)
    ):
        a.status = "unknown"
        n += 1
    session.flush()
    if n:
        log.warning("outbox: %d stale send intent(s) marked unknown", n)
    return n


def reconcile_unknown(session: Session, lookup_fn: LookupFn, clock: Clock) -> int:
    """Check each ``unknown`` attempt with the provider. Found -> sent. Not found -> stays unknown and a
    ``manual_review`` HumanTask is opened (once). NEVER resends. Returns how many were confirmed sent.
    """
    confirmed = 0
    for a in list(session.scalars(select(SendAttempt).where(SendAttempt.status == "unknown"))):
        try:
            found = lookup_fn(a.idempotency_key)
        except Exception as exc:
            log.warning("outbox: lookup failed for %s: %s", a.idempotency_key, type(exc).__name__)
            continue
        if found:
            _mark_sent(session, a, found, clock, how="reconciled")
            confirmed += 1
            continue
        if a.provider_response.get("manual_review_task_id"):
            continue
        msg = session.get_one(Message, a.message_id)
        task = HumanTask(
            kind="manual_review",
            campaign_id=_campaign_id(session, msg),
            lead_id=msg.lead_id,
            reason=(
                f"[send_attempt:{a.id}] Send outcome unknown for message {msg.id} "
                f"(key {a.idempotency_key}); the provider has no record of it. Check the sending account "
                "manually. The system will NOT resend it."
            ),
        )
        session.add(task)
        session.flush()
        a.provider_response = {**a.provider_response, "manual_review_task_id": task.id}
    session.flush()
    return confirmed
