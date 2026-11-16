"""Attachments on an outgoing message, as the send gates see them.

Owner decision (16 Nov 2026): a first message may carry ONE personalised video (an MP4 sent as a video,
never a
link) when the owner ticked it in the approval. Every other attachment stays blocked in a first message, as
before.
An attachment is a dict: ``{"kind": "video", "owner_approved": True, "rendered": bool}``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def is_owner_video(att: Any) -> bool:
    return isinstance(att, dict) and att.get("kind") == "video" and att.get("owner_approved") is True


def owner_videos_only(attachments: Sequence[Any]) -> bool:
    """True when there is exactly one attachment and it is an owner-approved video."""
    return len(attachments) == 1 and is_owner_video(attachments[0])


def video_of(attachments: Sequence[Any]) -> dict[str, Any] | None:
    for a in attachments:
        if is_owner_video(a):
            return a
    return None
