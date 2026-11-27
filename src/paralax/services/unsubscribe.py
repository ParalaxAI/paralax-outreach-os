"""One-click unsubscribe for email (RFC 8058; playbook rule CO-023).

Gmail and Yahoo expect every marketing or cold email to carry a ``List-Unsubscribe`` header with an HTTPS
address plus ``List-Unsubscribe-Post: List-Unsubscribe=One-Click``, so the mail app can show its own
"Unsubscribe" button and POST to it. A sender without it is more likely to be marked as spam, because the
only way left for an unwilling reader to stop the mail is the spam button.

The address is ``<PUBLIC_BASE_URL>/u/<message id>.<token>``; the token is an HMAC of the message id under the
app's secret key, so it cannot be guessed and needs no new column. With no HTTPS ``PUBLIC_BASE_URL`` there is
no URL and the email keeps the ``mailto:`` form only.

Unsubscribing does exactly what a STOP reply does (``orchestrator.inbound``): the person is suppressed on
every channel at once, the lead moves to do-not-contact, and its pending work is cancelled.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import ContactPoint, Lead, Message
from paralax.domain.lead_states import LeadState, can_transition
from paralax.domain.suppression import suppress_person_everywhere
from paralax.orchestrator.queue import cancel_jobs

TOKEN_LENGTH = 32
PATH_PREFIX = "/u/"


def _sig(secret: str, message_id: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), f"unsubscribe:{message_id}".encode(), hashlib.sha256)
    return digest.hexdigest()[:TOKEN_LENGTH]


def make_token(secret: str, message_id: str) -> str:
    return f"{message_id}.{_sig(secret, message_id)}"


def read_token(secret: str, token: str) -> str | None:
    """The message id inside a valid token, else None."""
    message_id, _, sig = (token or "").rpartition(".")
    if not message_id or not hmac.compare_digest(_sig(secret, message_id), sig):
        return None
    return message_id


def unsubscribe_url(settings: Any, message_id: str) -> str | None:
    """The HTTPS one-click address for this message, or None without an HTTPS public address."""
    base = str(getattr(settings, "public_base_url", "") or "").strip().rstrip("/")
    if not base.startswith("https://"):
        return None
    return f"{base}{PATH_PREFIX}{make_token(settings.secret_key.get_secret_value(), message_id)}"


@dataclass
class Target:
    message: Message
    lead: Lead
    address: str


def target(session: Session, message_id: str) -> Target | None:
    msg = session.get(Message, message_id)
    if msg is None or msg.channel != "email" or msg.direction != "out" or not msg.lead_id:
        return None
    lead = session.get(Lead, msg.lead_id)
    if lead is None:
        return None
    cp = session.get(ContactPoint, msg.contact_point_id) if msg.contact_point_id else None
    return Target(msg, lead, (cp.value_normalized if cp else "") or "")


def mask(address: str) -> str:
    """ali@example.com -> a***@example.com: enough to recognise, not enough to harvest."""
    local, _, domain = address.partition("@")
    return f"{local[:1]}***@{domain}" if local and domain else ""


def unsubscribe(session: Session, message_id: str, *, clock: Clock, via: str) -> bool:
    """Stop all contact with the person this email went to. Idempotent. True when the message was ours."""
    t = target(session, message_id)
    if t is None:
        return False
    lead = t.lead
    suppress_person_everywhere(
        session,
        lead.person_id,
        reason="opt_out",
        source=f"unsubscribe:{message_id}",
        created_by="system",
        clock=clock,
        campaign_id=lead.campaign_id,
    )
    if can_transition(lead.state, LeadState.DO_NOT_CONTACT):
        transition_lead(
            session,
            lead,
            LeadState.DO_NOT_CONTACT,
            actor_type="system",
            actor_id="unsubscribe",
            reason="unsubscribed from email",
            clock=clock,
        )
    cancel_jobs(session, lead_id=lead.id)
    record_event(
        session,
        entity_type="lead",
        entity_id=lead.id,
        type="lead.unsubscribed",
        actor_type="system",
        actor_id="unsubscribe",
        campaign_id=lead.campaign_id,
        payload={"message_id": message_id, "via": via},
        clock=clock,
    )
    return True
