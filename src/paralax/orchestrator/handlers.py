"""Job handler registry. ``@handler("kind")`` registers ``fn(ctx, job) -> dict | None``."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from paralax.core.clock import Clock
from paralax.core.config import Settings
from paralax.db.models import Job


@dataclass
class JobContext:
    """What a handler gets. Write ONLY through ``session``: its writes commit together with job completion.

    ``factory`` is for code that must commit on its own (e.g. the send outbox). On SQLite call such code
    before writing through ``session``, or the two transactions will wait on each other.
    """

    session: Session
    clock: Clock
    settings: Settings
    worker_id: str
    factory: sessionmaker[Session] | None = None


HandlerFn = Callable[[JobContext, Job], dict[str, Any] | None]

_HANDLERS: dict[str, HandlerFn] = {}


def _same_fn(a: HandlerFn, b: HandlerFn) -> bool:
    return (getattr(a, "__module__", None), getattr(a, "__qualname__", None)) == (
        getattr(b, "__module__", None),
        getattr(b, "__qualname__", None),
    )


def register(kind: str, fn: HandlerFn) -> HandlerFn:
    current = _HANDLERS.get(kind)
    if current is not None and not _same_fn(current, fn):
        raise ValueError(f"a handler for job kind {kind!r} is already registered: {current!r}")
    _HANDLERS[kind] = fn
    return fn


def handler(kind: str) -> Callable[[HandlerFn], HandlerFn]:
    def deco(fn: HandlerFn) -> HandlerFn:
        return register(kind, fn)

    return deco


def get_handler(kind: str) -> HandlerFn | None:
    return _HANDLERS.get(kind)


def registered_kinds() -> list[str]:
    return sorted(_HANDLERS)


def unregister(kind: str) -> None:
    _HANDLERS.pop(kind, None)


@handler("system.noop")
def _noop(ctx: JobContext, job: Job) -> dict[str, Any]:
    """Smoke-test job: proves the worker loop end to end."""
    return {"ok": True, "echo": job.payload}
