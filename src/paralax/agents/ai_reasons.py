"""Where each AI task states its own reason (agent trail, owner 29 Nov 2026).

The trail shows "<Agent>'s own reason" only as a verbatim quote of the AI's reply, taken from the fields named
here (at any depth: a per-item ``how_judged`` counts). A task not listed has no stated reason, and the step
shows none. Tasks whose writing is already recorded in full (the Copywriter's and Conversation Manager's
drafts: claims, rules, angle) were left out on 29 Nov for cost; the Copywriter's own reason for its shape was
added with its retraining on 30 Nov (it is re-tested then anyway).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

REASON_FIELDS: dict[str, tuple[str, ...]] = {
    "market_mapper.industries": ("reason",),
    "qualifier.classify_offer": ("how_judged",),
    "qualifier.judge_signals": ("how_judged",),
    "qualifier.draft_criteria": ("how_judged",),
    "qualifier.judge_fit": ("why",),
    "qualifier.extract_signals": ("why",),
    "proxy_researcher.research_plan": ("reason", "why"),
    "proxy_researcher.review_aspects": ("why",),
    "buyer_mapper.extract_people": ("why",),
    "conversation_manager.classify": ("reasoning",),
    # project 4 (owner, 30 Nov 2026): the Copywriter says why it chose a message's shape for this reader
    "copywriter.write": ("why",),
    "copywriter.rewrite": ("why",),
}
MAX_REASONS = 5


def _plain(reply: Any) -> Any:
    dump = getattr(reply, "model_dump", None)
    return dump() if callable(dump) else reply


def _walk(obj: Any, fields: tuple[str, ...]) -> Iterator[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in fields and isinstance(v, str) and v.strip():
                yield v.strip()
            else:
                yield from _walk(v, fields)
    elif isinstance(obj, list | tuple):
        for v in obj:
            yield from _walk(v, fields)


def reasons_for(task: str, reply: Any) -> list[str]:
    """The AI's own stated reasons in its reply, verbatim, distinct, at most ``MAX_REASONS``."""
    fields = REASON_FIELDS.get(task)
    if not fields or reply is None:
        return []
    return list(dict.fromkeys(_walk(_plain(reply), fields)))[:MAX_REASONS]


def _strings(obj: Any) -> Iterator[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list | tuple):
        for v in obj:
            yield from _strings(v)


def reply_text(reply: Any) -> str:
    """Every string in the reply, one per line: what a stored quote is checked against."""
    return "\n".join(s.strip() for s in _strings(_plain(reply)))
