"""Process heartbeats (``heartbeats`` table). The watchdog alerts when one goes stale."""

from __future__ import annotations

import os
import socket

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.core.version import code_version
from paralax.db.models import Heartbeat


def hostname() -> str:
    return socket.gethostname()[:120]


def process_name(role: str) -> str:
    return f"{role}:{hostname()}:{os.getpid()}"[:64]


def beat(session: Session, *, process: str, role: str, clock: Clock, version: str | None = None) -> Heartbeat:
    """Upsert this process's heartbeat row (flushed, not committed)."""
    now = clock.now()
    hb = session.scalars(select(Heartbeat).where(Heartbeat.process == process)).first()
    if hb is None:
        hb = Heartbeat(
            process=process,
            role=role,
            host=hostname(),
            version=version or code_version(),
            started_at=now,
            last_beat_at=now,
        )
        session.add(hb)
    else:
        hb.role = role
        hb.version = version or code_version()
        hb.last_beat_at = now
    session.flush()
    return hb
