"""Meta WhatsApp Cloud API webhook events: inbound messages and delivery statuses.

Called by ``POST /webhooks/whatsapp-cloud`` (``web/routes/whatsapp_cloud.py``; the signature is verified
there).
Meta has no chat list to poll, so this is the ONLY way a reply reaches us on a ``provider = "cloud"`` number.

The shape is Meta's: ``{"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages",
"value": {"metadata": {"phone_number_id": ...}, "messages": [...], "statuses": [...]}}]}]}``.

**Inbound** (``messages``): stored through the same path as WAHA (``chat_poll.store_chat_messages``), so the
locked rules hold unchanged: only chats that are ours are kept (``filter_inbound``: we must have started the
chat
from this number), STOP in any language suppresses the person everywhere, any reply marks the lead Replied and
locks the company. A chat we did not start stores NOTHING. Messages are deduplicated by Meta's message id, so
Meta's redeliveries change nothing.

**Statuses** (``statuses``): ``delivered`` / ``read`` mark our outbound message ``delivered``; ``failed`` is
recorded as an event with Meta's error code (the send already returned, so this is the late news).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from paralax.adapters.capabilities.chat import ChatMessage, ChatSummary, filter_inbound
from paralax.adapters.impl.whatsapp_cloud import C_US, parse_timestamp
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Message, SendingAccount

PROVIDER = "cloud"
ACTOR = "whatsapp_cloud"


def find_account(session: Any, phone_number_id: str) -> SendingAccount | None:
    if not phone_number_id:
        return None
    return session.scalars(
        select(SendingAccount).where(
            SendingAccount.provider == PROVIDER,
            SendingAccount.provider_account_ref == phone_number_id,
            SendingAccount.channel == "whatsapp",
        )
    ).first()


def text_of(m: dict[str, Any]) -> str:
    """The words in a Meta message. Media with no caption becomes a short marker so the reply is still
    seen."""
    kind = str(m.get("type") or "")
    if kind == "text":
        return str((m.get("text") or {}).get("body") or "")
    if kind == "button":
        return str((m.get("button") or {}).get("text") or "")
    if kind == "interactive":
        it = m.get("interactive") or {}
        reply = it.get("button_reply") or it.get("list_reply") or {}
        return str(reply.get("title") or "")
    for media in ("image", "video", "document", "audio", "voice", "sticker"):
        if kind == media:
            return str((m.get(media) or {}).get("caption") or "") or f"[{media}]"
    return f"[{kind or 'message'}]"


def _ensure_snapshot(session: Any, account: SendingAccount, clock: Clock) -> None:
    """A Cloud API number has no chats to record, so its first-connect snapshot is trivially empty."""
    if (account.health or {}).get("foreign_snapshot_at"):
        return
    from paralax.adapters.capabilities.chat import snapshot_foreign_threads

    class _Empty:
        def snapshot_chat_ids(self, account_id: str) -> list[str]:
            return []

    snapshot_foreign_threads(session, account, _Empty(), clock=clock)


def handle_message(session: Any, account: SendingAccount, m: dict[str, Any], *, clock: Clock) -> dict:
    from paralax.orchestrator.chat_poll import store_chat_messages

    if account.status in ("banned", "retired", "connecting"):
        return {"ignored": f"account_{account.status}"}
    wa_id = "".join(ch for ch in str(m.get("from") or "") if ch.isdigit())
    mid = str(m.get("id") or "")
    if not wa_id or not mid:
        return {"ignored": "unreadable"}
    _ensure_snapshot(session, account, clock)
    chat_id = wa_id + C_US
    chat = ChatSummary(
        chat_id=chat_id,
        account_id=account.provider_account_ref,
        channel="whatsapp",
        attendee_provider_id=chat_id,
    )
    message = ChatMessage(
        message_id=mid,
        chat_id=chat_id,
        sender_id=chat_id,
        text=text_of(m),
        sent_at=parse_timestamp(m.get("timestamp")),
        is_from_us=False,
    )
    matches = filter_inbound(session, [chat])
    if not matches:
        return {"ignored": "not_ours"}
    return store_chat_messages(
        session, account, matches[0], [message], clock=clock, actor_id="whatsapp_cloud_webhook"
    )


def handle_status(session: Any, account: SendingAccount, s: dict[str, Any], *, clock: Clock) -> dict:
    mid = str(s.get("id") or "")
    status = str(s.get("status") or "").lower()
    if not mid:
        return {"ignored": "no_id"}
    msg = session.scalars(
        select(Message).where(
            Message.provider_message_id == mid,
            Message.sending_account_id == account.id,
            Message.direction == "out",
        )
    ).first()
    if msg is None:
        return {"ignored": "unknown_message"}
    if status in ("delivered", "read"):
        if msg.status == "sent":
            msg.status = "delivered"
            session.flush()
            return {"delivered": 1}
        return {"delivered": 0}
    if status == "failed":
        errs = s.get("errors") if isinstance(s.get("errors"), list) else []
        first = errs[0] if errs and isinstance(errs[0], dict) else {}
        record_event(
            session,
            entity_type="message",
            entity_id=msg.id,
            type="whatsapp_cloud.delivery_failed",
            actor_type="system",
            actor_id=ACTOR,
            payload={"code": first.get("code"), "title": str(first.get("title") or "")[:200]},
            clock=clock,
        )
        return {"failed": 1}
    return {"ignored": f"status {status or 'missing'}"}


def handle_event(session: Any, body: dict[str, Any], *, clock: Clock) -> dict[str, int | str]:
    """One verified Meta delivery (may carry several entries). Idempotent: redeliveries change nothing."""
    totals: dict[str, int | str] = {"stored": 0, "delivered": 0, "failed": 0, "ignored": 0}
    if body.get("object") != "whatsapp_business_account":
        return {"ignored": "object"}
    for entry in body.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            if (change or {}).get("field") != "messages":
                continue
            account = find_account(session, str((value.get("metadata") or {}).get("phone_number_id") or ""))
            if account is None:
                totals["ignored"] = int(totals["ignored"]) + 1
                continue
            results: list[dict] = []
            for m in value.get("messages") or []:
                if isinstance(m, dict):
                    results.append(handle_message(session, account, m, clock=clock))
            for s in value.get("statuses") or []:
                if isinstance(s, dict):
                    results.append(handle_status(session, account, s, clock=clock))
            for r in results:
                for k, v in r.items():
                    key = "ignored" if k == "ignored" else k
                    if isinstance(v, int):
                        totals[key] = int(totals.get(key, 0)) + v
                    elif k == "ignored":
                        totals["ignored"] = int(totals["ignored"]) + 1
    return totals
