"""Scheduler: a single active instance (leader lease) that reaps leases, runs the watchdog and plans work.

The leader lease is the ``heartbeats`` row with ``process="scheduler:leader"`` (role ``leader_lock``); its
``host`` column holds the current holder's id. Another instance takes over only if the lease is stale
(> 60 s). Each tick also plans paced sends for released batches (``Scheduler.plan_sends`` →
``orchestrator.send_planner``) and reviews new WhatsApp numbers' warm-up (``orchestrator.warmup``).
"""

from __future__ import annotations

import logging
import random
import threading
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from paralax.adapters.capabilities.notifier import Notifier
from paralax.core.clock import Clock, SystemClock
from paralax.core.config import Settings, get_settings
from paralax.core.version import code_version
from paralax.db.models import Heartbeat
from paralax.orchestrator import outbox, queue, watchdog
from paralax.orchestrator.heartbeat import beat, process_name

log = logging.getLogger(__name__)

LEADER_PROCESS = "scheduler:leader"
LEADER_ROLE = "leader_lock"
LEADER_STALE = timedelta(seconds=60)
TICK_SECONDS = 15.0


class Scheduler:
    def __init__(
        self,
        factory: sessionmaker[Session],
        clock: Clock | None = None,
        *,
        settings: Settings | None = None,
        notifier: Notifier | None = None,
        holder_id: str | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.factory = factory
        self.rng = rng or random.Random()  # noqa: S311 - send pacing jitter; inject a seeded one in tests
        self.clock = clock or SystemClock()
        self.settings = settings or get_settings()
        self.notifier = notifier
        self.holder_id = (holder_id or process_name("scheduler"))[:64]

    # ------------------------------------------------------------------ leadership

    def try_acquire_leadership(self) -> bool:
        """Renew our lease, or take it over if it is stale. Atomic conditional UPDATE; INSERT if missing."""
        now = self.clock.now()
        t = Heartbeat.__table__
        with self.factory() as s:
            res = s.execute(
                update(t)
                .where(
                    t.c.process == LEADER_PROCESS,
                    or_(t.c.host == self.holder_id, t.c.last_beat_at < now - LEADER_STALE),
                )
                .values(host=self.holder_id, last_beat_at=now, version=code_version())
            )
            if res.rowcount == 1:  # type: ignore[attr-defined]
                s.commit()
                return True
            s.rollback()
        try:
            with self.factory() as s:
                s.add(
                    Heartbeat(
                        process=LEADER_PROCESS,
                        role=LEADER_ROLE,
                        host=self.holder_id,
                        version=code_version(),
                        started_at=now,
                        last_beat_at=now,
                    )
                )
                s.commit()
            return True
        except IntegrityError:
            return False  # someone else holds a fresh lease

    # ------------------------------------------------------------------ hooks

    def plan_sends(self, session: Session) -> int:
        """Plan paced sends per channel and account (``orchestrator.send_planner``): count = min(headroom,
        warm-up new-chat cap, released messages); slots inside the recipient's allowed hours ∩ the send
        window, random gaps, jittered start, never a catch-up burst. Every planned job still runs
        ``message.send`` (all gates + outbox). Also proposes (Gate 4, never applies) the post-week-1 raise
        for new WhatsApp numbers. Returns the number of jobs planned. Idempotent.
        """
        from paralax.orchestrator.send_planner import plan_sends
        from paralax.orchestrator.warmup import review_warmups

        review_warmups(session, self.clock)
        return plan_sends(session, self.clock, rng=self.rng).planned

    # ------------------------------------------------------------------ tick

    def schedule_inbox_poll(self, session: Session) -> bool:
        """Queue one inbox poll per minute (idempotent per minute; reply speed is capability-bound)."""
        now = self.clock.now()
        key = f"inbox.poll:{now.strftime('%Y%m%dT%H%M')}"
        job = queue.enqueue(session, kind="inbox.poll", idempotency_key=key, priority=10, clock=self.clock)
        return job.idempotency_key == key

    def schedule_chat_poll(self, session: Session) -> bool:
        """Queue one WhatsApp/LinkedIn inbound poll per minute (``orchestrator/chat_poll.py``)."""
        now = self.clock.now()
        key = f"chat.poll:{now.strftime('%Y%m%dT%H%M')}"
        job = queue.enqueue(session, kind="chat.poll", idempotency_key=key, priority=10, clock=self.clock)
        return job.idempotency_key == key

    def schedule_linkedin_acceptance(self, session: Session) -> bool:
        """Queue one accepted-request check per 15 minutes; each LinkedIn account is checked only when due
        (every 2-3 hours, jittered: ``orchestrator/linkedin_acceptance.py``, owner 12 Dec 2026)."""
        now = self.clock.now()
        key = f"linkedin.acceptance_poll:{now.strftime('%Y%m%dT%H')}{now.minute // 15}"
        job = queue.enqueue(
            session, kind="linkedin.acceptance_poll", idempotency_key=key, priority=30, clock=self.clock
        )
        return job.idempotency_key == key

    def schedule_account_health(self, session: Session) -> bool:
        """Queue one account health check per 15 minutes (``orchestrator/account_health.py``)."""
        now = self.clock.now()
        key = f"accounts.health:{now.strftime('%Y%m%dT%H')}{now.minute // 15}"
        job = queue.enqueue(
            session, kind="accounts.health", idempotency_key=key, priority=20, clock=self.clock
        )
        return job.idempotency_key == key

    def schedule_retention(self, session: Session) -> bool:
        """Queue the retention job once a day (``orchestrator/retention.py``; PDPL storage limitation)."""
        key = f"retention.run:{self.clock.now().strftime('%Y%m%d')}"
        job = queue.enqueue(session, kind="retention.run", idempotency_key=key, priority=50, clock=self.clock)
        return job.idempotency_key == key

    def schedule_email_auth_check(self, session: Session) -> bool:
        """Queue the SPF/DKIM/DMARC check of every sending domain once a day (``orchestrator/email_auth``)."""
        key = f"email.auth_check:{self.clock.now().strftime('%Y%m%d')}"
        job = queue.enqueue(
            session, kind="email.auth_check", idempotency_key=key, priority=50, clock=self.clock
        )
        return job.idempotency_key == key

    def schedule_analyst_review(self, session: Session) -> bool:
        """Queue the Analyst's hourly look at results (``agents/analyst/review.py``). It reviews only when a
        result trigger fired (AN-037/AN-038); the hour is when it looks, never a reason to review."""
        from paralax.agents.analyst.review import schedule_review

        return schedule_review(session, self.clock)

    def tick(self) -> dict[str, Any]:
        with self.factory() as s:
            beat(s, process=self.holder_id, role="scheduler", clock=self.clock)
            s.commit()

        summary: dict[str, Any] = {"leader": self.try_acquire_leadership()}
        if not summary["leader"]:
            return summary

        with self.factory() as s:
            summary["reaped"] = queue.reap_expired_leases(s, self.clock)
            s.commit()
        with self.factory() as s:
            summary["stale_intents"] = outbox.mark_stale_intents_unknown(s, self.clock)
            s.commit()
        with self.factory() as s:
            summary["watchdog"] = watchdog.check(s, self.clock, self.settings, notifier=self.notifier)
            s.commit()
        with self.factory() as s:
            summary["planned"] = self.plan_sends(s)
            s.commit()
        with self.factory() as s:
            summary["inbox_poll"] = self.schedule_inbox_poll(s)
            s.commit()
        with self.factory() as s:
            summary["chat_poll"] = self.schedule_chat_poll(s)
            summary["account_health"] = self.schedule_account_health(s)
            summary["linkedin_acceptance"] = self.schedule_linkedin_acceptance(s)
            summary["retention"] = self.schedule_retention(s)
            summary["email_auth_check"] = self.schedule_email_auth_check(s)
            summary["analyst_review"] = self.schedule_analyst_review(s)
            s.commit()
        with self.factory() as s:
            from paralax.orchestrator.linkedin_budget import review_all_blocked_reads

            # profile reads waiting > 24 h on the read cap -> one Gate 4 proposal for the Apify fallback
            summary["linkedin_read_proposals"] = review_all_blocked_reads(s, self.clock)
            s.commit()
        return summary

    def run_forever(self, stop_event: threading.Event, interval: float = TICK_SECONDS) -> None:
        log.info("scheduler %s started", self.holder_id)
        while not stop_event.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("scheduler tick failed")
            stop_event.wait(interval)
        log.info("scheduler %s stopped", self.holder_id)


def run_scheduler() -> None:
    from paralax.core.logging import setup_logging
    from paralax.db.session import session_factory
    from paralax.orchestrator.worker import install_stop_signals

    setup_logging()
    sched = Scheduler(session_factory(), SystemClock(), settings=get_settings())
    stop = threading.Event()
    install_stop_signals(stop)
    try:
        sched.run_forever(stop)
    except KeyboardInterrupt:
        stop.set()
        log.info("scheduler interrupted; stopped")


if __name__ == "__main__":
    run_scheduler()
