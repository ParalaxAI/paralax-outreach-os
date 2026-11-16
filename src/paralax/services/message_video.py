"""A personalised video on a message (owner decision, 16 Nov 2026).

Some first messages carry a short video about the company. Rules the owner set:
- the video is an **MP4 sent as a video**, never a link;
- the **owner decides per message** with a tick in the approval ("Send the video"); nothing is attached unless
  that tick is set;
- the system **chooses which video** from the company's category (dealerships get the dealership video, real
  estate gets the real-estate one). The owner can change the kind in the video maker;
- WhatsApp only for now (the send gates block the other channels).

The video itself is made in the browser (``/video``, the integrated video maker) with the company's name
and logo painted in, then uploaded here (``attach``). The file is stored in the blob store, keyed by its
SHA-256, and
the message keeps only the key, so a re-upload of the same video stores nothing new.

Nothing here sends anything. ``orchestrator.gates`` decides at send time (it sees the video as an attachment
only when it is ticked AND rendered) and ``orchestrator.chat_sends`` makes the provider call.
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


def suggest(session: Session, message: Message) -> str:
    """Set ``video_template`` for a WhatsApp message from its company's category. Never overrides a choice."""
    if message.channel not in VIDEO_CHANNELS or message.video_template:
        return message.video_template
    lead = session.get(Lead, message.lead_id)
    cc = session.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    if cc is None:
        return ""
    industry = session.get(Industry, cc.industry_id) if cc.industry_id else None
    from paralax.db.models import Company

    company = session.get(Company, cc.company_id)
    key = template_for(industry.name if industry is not None else None, company.name if company else None)
    if key:
        message.video_template = key
        session.flush()
    return key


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
    """The owner's tick. Ticking without a rendered video is allowed (the send gate holds the message until
    the video is made); unticking never deletes the file."""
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
    return key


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


def video_status(message: Message) -> dict[str, Any]:
    """What the approval page shows for one message."""
    supported = message.channel in VIDEO_CHANNELS
    return {
        "supported": supported,
        "enabled": bool(message.video_enabled),
        "template": message.video_template,
        "label": label(message.video_template),
        "rendered": bool(message.video_file),
        "locked": message.status in LOCKED_STATUSES,
    }


def messages_missing_video(session: Session, message_ids: list[str]) -> list[str]:
    """Ids of ticked messages that have no rendered video yet (a sample cannot be fully ready until made)."""
    if not message_ids:
        return []
    rows = session.scalars(select(Message).where(Message.id.in_(message_ids)))
    return [m.id for m in rows if m.video_enabled and not m.video_file]
