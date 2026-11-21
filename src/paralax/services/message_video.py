"""A personalised video on a message (owner decisions, 16 and 21 Nov 2026).

WhatsApp first messages carry a short video about the company. Rules the owner set:
- the video is an **MP4 sent as a video**, never a link;
- a WhatsApp first message **always** gets the video (21 Nov): the tick is set when the Copywriter's draft is
  saved (``auto_tick``); the owner sees it in the sample approval and can still untick one there;
  nothing is attached unless that tick is set;
- a ticked video that is **not made** by send time does not hold the message (21 Nov): the text goes out on
  its own and ``message.sent_without_video`` is recorded;
- the approval shows "N of M videos made" and a **Make all videos** flow (``/video?batch=<id>``) that walks
  the owner's browser through each missing video in turn (the maker runs in the browser, so it cannot be
  made on the server);
- the system **chooses which video** from the company's category (dealerships get the dealership video, real
  estate gets the real-estate one). The owner can change the kind in the video maker;
- WhatsApp only for now (the send gates block the other channels).

The video itself is made in the browser (``/video``, the integrated video maker) with the company's name
and logo painted in, then uploaded here (``attach``). The file is stored in the blob store, keyed by its
SHA-256, and
the message keeps only the key, so a re-upload of the same video stores nothing new.

Nothing here sends anything. ``orchestrator.gates`` decides at send time (it sees the video as an attachment
only when it is ticked AND made) and ``orchestrator.chat_sends`` makes the provider call.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import CampaignCompany, Industry, Lead, Message
from paralax.storage.blobs import BlobStore

MAX_BYTES = 16 * 1024 * 1024  # WhatsApp's own limit for a video
VIDEO_CHANNELS = frozenset({"whatsapp"})
LOCKED_STATUSES = frozenset({"sending", "sent", "delivered", "bounced"})
CAR, REAL_ESTATE = "car", "re"
# the 3D worlds are chosen by hand in the video maker; these are all the kinds that exist
_WORLD = re.compile(r"^w_(local|ksa|wa|ea)_(glass|warehouse|lot|none)$|^w_re_(ready|offplan|villa|rent)$")
TEMPLATES = frozenset({CAR, REAL_ESTATE})
# the kind used when the company's category matches neither (the maker's own default; the approval says so)
DEFAULT_TEMPLATE = CAR

_CAR = re.compile(
    r"\b(car|cars|auto|automotive|motor|motors|vehicle|vehicles|dealer|dealers|dealership|showroom)\b", re.I
)
_RE = re.compile(
    r"\b(real\s*estate|property|properties|realty|realtor|realtors|broker|brokers|brokerage|developer|developers|agency|estate)\b",
    re.I,
)


def valid_template(key: str) -> bool:
    return key in TEMPLATES or bool(_WORLD.match(key or ""))


def template_for(*names: str | None) -> str:
    """The video kind for a category (and company name as a hint): ``car``, ``re`` or ``""`` when unclear.

    Real estate is checked first so "Auto Property Brokers" is not read as a car dealer on one word; a
    category that matches neither gets no video suggestion rather than the wrong one."""
    text = " ".join(n for n in names if n)
    if _RE.search(text) and not re.search(r"\b(car|cars|auto|automotive|vehicle|vehicles)\b", text, re.I):
        return REAL_ESTATE
    if _CAR.search(text):
        return CAR
    if _RE.search(text):
        return REAL_ESTATE
    return ""


def label(key: str) -> str:
    if key == CAR:
        return "the car-dealership video"
    if key == REAL_ESTATE:
        return "the real-estate video"
    if key.startswith("w_re_"):
        return "the real-estate 3D world video"
    if key.startswith("w_"):
        return "the car-dealership 3D world video"
    return ""


def category_template(session: Session, message: Message) -> str:
    """The video kind the message's company category points to (``car``, ``re``, or ``""`` when unclear)."""
    lead = session.get(Lead, message.lead_id)
    cc = session.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    if cc is None:
        return ""
    industry = session.get(Industry, cc.industry_id) if cc.industry_id else None
    from paralax.db.models import Company

    company = session.get(Company, cc.company_id)
    return template_for(industry.name if industry is not None else None, company.name if company else None)


def suggest(session: Session, message: Message) -> str:
    """Set ``video_template`` for a WhatsApp message from its company's category. Never overrides a choice."""
    if message.channel not in VIDEO_CHANNELS or message.video_template:
        return message.video_template
    key = category_template(session, message)
    if key:
        message.video_template = key
        session.flush()
    return key


def auto_tick(session: Session, message: Message, *, clock: Clock) -> bool:
    """Owner decision (21 Nov 2026): a WhatsApp first message ALWAYS carries the video. Tick it when the draft
    is saved, with the kind for the company's category, or the default kind (``DEFAULT_TEMPLATE``) when the
    category matches neither (the approval says so). Returns True when it ticked.

    Only once per message: after the owner (or this) ticked or unticked, a re-draft leaves the choice alone.
    If the MP4 is not made by send time, the text goes out on its own."""
    if message.channel not in VIDEO_CHANNELS or not message.is_first_touch:
        return False
    if message.status in LOCKED_STATUSES or message.video_enabled:
        return False
    from paralax.db.models import Event

    if message.id is not None:
        seen = session.scalars(
            select(Event.id).where(
                Event.entity_type == "message",
                Event.entity_id == message.id,
                Event.type == "message.video_ticked",
            )
        ).first()
        if seen is not None:
            return False
    matched = suggest(session, message)
    default_kind = not message.video_template
    if default_kind:
        message.video_template = DEFAULT_TEMPLATE
    message.video_enabled = True
    session.flush()
    record_event(
        session,
        entity_type="message",
        entity_id=message.id,
        type="message.video_ticked",
        actor_type="system",
        actor_id="copywriter",
        payload={
            "enabled": True,
            "auto": True,
            "template": message.video_template,
            "default_kind": default_kind,
            "category_matched": bool(matched),
            "rendered": bool(message.video_file),
        },
        clock=clock,
    )
    return True


class VideoError(ValueError):
    """A request that cannot be done; the message is safe to show the owner."""


def _editable(message: Message) -> None:
    if message.status in LOCKED_STATUSES:
        raise VideoError("This message has already been sent, so its video cannot change.")
    if message.channel not in VIDEO_CHANNELS:
        raise VideoError("Video can only be sent on WhatsApp for now.")


def set_enabled(
    session: Session,
    message: Message,
    enabled: bool,
    *,
    user_id: str | None,
    clock: Clock,
    template: str | None = None,
) -> Message:
    """The owner's tick. Ticking without a made video is allowed (if it is still not made at send time, the
    text goes out on its own); unticking never deletes the file."""
    _editable(message)
    if template is not None and template != "":
        if not valid_template(template):
            raise VideoError("Unknown video kind.")
        message.video_template = template
    if enabled and not message.video_template:
        suggest(session, message)
    if message.video_enabled != enabled:
        message.video_enabled = enabled
        record_event(
            session,
            entity_type="message",
            entity_id=message.id,
            type="message.video_ticked",
            actor_type="user",
            actor_id=user_id or "",
            payload={
                "enabled": enabled,
                "template": message.video_template,
                "rendered": bool(message.video_file),
            },
            clock=clock,
        )
    session.flush()
    return message


def looks_like_mp4(data: bytes) -> bool:
    return len(data) > 12 and data[4:8] == b"ftyp"


def attach(
    session: Session,
    message: Message,
    data: bytes,
    *,
    blobs: BlobStore,
    template: str,
    user_id: str | None,
    clock: Clock,
    company: str = "",
) -> str:
    """Store the rendered MP4 for this message. Returns the blob key."""
    _editable(message)
    if not looks_like_mp4(data):
        raise VideoError("That file is not an MP4 video.")
    if len(data) > MAX_BYTES:
        raise VideoError(f"The video is {len(data) / 1048576:.1f} MB; WhatsApp allows at most 16 MB.")
    if template and not valid_template(template):
        raise VideoError("Unknown video kind.")
    key, sha = blobs.put(data, "video")
    message.video_file, message.video_sha256 = key, sha
    if template:
        message.video_template = template
    record_event(
        session,
        entity_type="message",
        entity_id=message.id,
        type="message.video_attached",
        actor_type="user",
        actor_id=user_id or "",
        payload={
            "bytes": len(data),
            "sha256": sha,
            "template": message.video_template,
            "company": company[:120],
        },
        clock=clock,
    )
    session.flush()
    release_held_send(session, message, clock=clock)
    return key


VIDEO_HOLD = "content:video_not_rendered"


def held_for_video(message: Message) -> bool:
    """The send gates stopped this message ONLY because its ticked video was not made yet."""
    if message.status != "blocked":
        return False
    blocks = (message.gate_results or {}).get("blocks") or []
    reasons = {str(b.get("reason")) for b in blocks if isinstance(b, dict)}
    return reasons == {VIDEO_HOLD}


def release_held_send(session: Session, message: Message, *, clock: Clock) -> bool:
    """A message held at send for its missing video goes out once the video is made: it is approved again and
    a new ``message.send`` job runs every send gate again (nothing is sent from here). Only when its batch
    was released by the owner's sample approval. Returns True when a send was queued."""
    if not held_for_video(message) or not message.video_file:
        return False
    from paralax.db.models import MessageBatch
    from paralax.orchestrator.queue import enqueue

    batch = session.get(MessageBatch, message.batch_id) if message.batch_id else None
    if batch is None or batch.status != "released":
        return False
    lead = session.get(Lead, message.lead_id)
    cc = session.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    message.status = "approved"
    enqueue(
        session,
        kind="message.send",
        payload={"message_id": message.id},
        idempotency_key=f"message.send:{message.id}:video:{message.video_sha256[:16]}",
        lead_id=message.lead_id,
        campaign_id=lead.campaign_id if lead is not None else None,
        company_id=cc.company_id if cc is not None else None,
        clock=clock,
    )
    record_event(
        session,
        entity_type="message",
        entity_id=message.id,
        type="message.video_hold_released",
        actor_type="system",
        actor_id="channel_operator",
        campaign_id=lead.campaign_id if lead is not None else None,
        payload={"sha256": message.video_sha256},
        clock=clock,
    )
    session.flush()
    return True


def video_bytes(message: Message, blobs: BlobStore) -> bytes:
    """The stored MP4, checked against its hash. Raises ``VideoError`` when missing or altered."""
    if not message.video_file:
        raise VideoError("No video has been made for this message.")
    try:
        data = blobs.get(message.video_file)
    except (OSError, ValueError) as exc:
        raise VideoError("The stored video file is missing.") from exc
    from paralax.storage.blobs import sha256_hex

    if message.video_sha256 and sha256_hex(data) != message.video_sha256:
        raise VideoError("The stored video file does not match its checksum.")
    return data


def video_status(message: Message, session: Session | None = None) -> dict[str, Any]:
    """What the approval page shows for one message. With a session it also says whether the kind is only the
    default (the company's category matched no video)."""
    supported = message.channel in VIDEO_CHANNELS
    default_kind = (
        supported
        and session is not None
        and message.video_template == DEFAULT_TEMPLATE
        and not category_template(session, message)
    )
    return {
        "supported": supported,
        "enabled": bool(message.video_enabled),
        "template": message.video_template,
        "label": label(message.video_template),
        "default_kind": bool(default_kind),
        "rendered": bool(message.video_file),
        "locked": message.status in LOCKED_STATUSES,
    }


# ------------------------------------------------------------------ a whole batch ("Make all videos")


def _batch_ticked(session: Session, batch_id: str) -> list[Message]:
    """The batch's WhatsApp messages that will carry a video, in a stable order (a message blocked at send
    only for its missing video still counts: making the video releases it)."""
    rows = session.scalars(
        select(Message)
        .where(
            Message.batch_id == batch_id,
            Message.direction == "out",
            Message.channel.in_(VIDEO_CHANNELS),
            Message.video_enabled.is_(True),
            Message.status != "failed",
        )
        .order_by(Message.created_at, Message.id)
    )
    return [m for m in rows if m.status != "blocked" or held_for_video(m)]


def batch_videos(session: Session, batch_id: str | None) -> dict[str, Any]:
    """``{batch_id, total, made, missing: [message ids]}`` for the approval page and the batch maker."""
    if not batch_id:
        return {"batch_id": None, "total": 0, "made": 0, "missing": []}
    rows = _batch_ticked(session, batch_id)
    missing = [m.id for m in rows if not m.video_file and m.status not in LOCKED_STATUSES]
    return {
        "batch_id": batch_id,
        "total": len(rows),
        "made": sum(1 for m in rows if m.video_file),
        "missing": missing,
    }


def next_missing(
    session: Session, batch_id: str, skip: set[str] | frozenset[str] = frozenset()
) -> Message | None:
    """The next ticked message in the batch with no MP4 yet (``skip``: the ones the owner passed over)."""
    for m in _batch_ticked(session, batch_id):
        if not m.video_file and m.status not in LOCKED_STATUSES and m.id not in skip:
            return m
    return None


def missing_videos_note(made: int, total: int, planned_for: str = "") -> str:
    left = total - made
    batch = f" in the WhatsApp batch for {planned_for}" if planned_for else ""
    return (
        f"{left} of {total} WhatsApp video{'' if total == 1 else 's'}{batch} still need making: open the "
        "sample to make them all (Approvals, Make all videos). A message whose video is not made goes as "
        "text only."
    )


def nudge_missing(session: Session, batch_id: str, *, campaign_id: str | None, clock: Clock) -> bool:
    """Tell the owner in the Copywriter's chat how many of the batch's videos are still to make. Call inside
    the job's transaction; the same text is posted once."""
    info = batch_videos(session, batch_id)
    if not info["missing"]:
        return False
    from paralax.db.models import MessageBatch
    from paralax.services.agent_chat import post_update

    batch = session.get(MessageBatch, batch_id)
    return (
        post_update(
            session,
            agent="copywriter",
            campaign_id=campaign_id,
            body=missing_videos_note(info["made"], info["total"], batch.planned_for if batch else ""),
            clock=clock,
        )
        is not None
    )


def messages_missing_video(session: Session, message_ids: list[str]) -> list[str]:
    """Ids of ticked messages that have no rendered video yet (a sample cannot be fully ready until made)."""
    if not message_ids:
        return []
    rows = session.scalars(select(Message).where(Message.id.in_(message_ids)))
    return [m.id for m in rows if m.video_enabled and not m.video_file]
