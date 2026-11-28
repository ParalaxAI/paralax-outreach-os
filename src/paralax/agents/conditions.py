"""Code-checked conditions an agent can name as the cause of a step (agent trail, owner 29 Nov 2026).

A condition is a fixed sentence registered here under an id, e.g. ``pr.no_place_id``: "the company has no
Google listing". It is a true cause because the code checked it at that moment. Only registered ids pass the
trail's validation; parameters fill the sentence's ``{placeholders}``.
"""

from __future__ import annotations

from typing import Any

_CONDITIONS: dict[str, str] = {}


def register(cid: str, sentence: str) -> str:
    """Register (or re-register the same) sentence; returns the id so modules can keep it as a constant."""
    if cid in _CONDITIONS and _CONDITIONS[cid] != sentence:
        raise ValueError(f"condition {cid!r} already registered with a different sentence")
    _CONDITIONS[cid] = sentence
    return cid


def known(cid: str) -> bool:
    return cid in _CONDITIONS


def text(cid: str, params: dict[str, Any] | None = None) -> str:
    sentence = _CONDITIONS.get(cid, "")
    try:
        return sentence.format(**(params or {}))
    except (KeyError, IndexError, ValueError):
        return sentence


# Shared conditions (agents register their own next to their code).
JOB_INPUT = register("job.input", "this job was asked to work on it ({what})")
ALREADY_DONE = register("job.already_done", "this was already done earlier in this campaign")
