"""Worker: claims one job at a time, runs its handler, records the outcome. ``run_pool`` runs several workers
(``WORKER_CONCURRENCY``, default 4) in one process, so different agents' jobs run at the same time.

The handler's DB writes and the job's completion commit in ONE transaction. If the handler raises, its
writes are rolled back and the failure is recorded in a fresh transaction.
"""

from __future__ import annotations

import importlib
import logging
import signal
import threading
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from paralax.core.clock import Clock, SystemClock
from paralax.core.config import Settings, get_settings
from paralax.db.models import Job
from paralax.orchestrator import queue
from paralax.orchestrator.errors import InstructionsChanged, Permanent
from paralax.orchestrator.handlers import JobContext, get_handler
from paralax.orchestrator.heartbeat import beat, process_name

log = logging.getLogger(__name__)

HEARTBEAT_INTERVAL = timedelta(seconds=15)

# Modules that register job handlers on import. Later days append here (agents, sends, ...).
HANDLER_MODULES: tuple[str, ...] = (
    "paralax.services.market_strategy",
    "paralax.services.workflow_addons",
    "paralax.services.campaign_creator",
    "paralax.orchestrator.handlers",
    "paralax.orchestrator.sends",
    "paralax.orchestrator.inbound",
    "paralax.orchestrator.stub_pipeline",
    "paralax.orchestrator.pipeline",
    "paralax.orchestrator.inbox_poll",
    "paralax.orchestrator.chat_poll",
    "paralax.orchestrator.linkedin_acceptance",
    "paralax.orchestrator.account_health",
    "paralax.orchestrator.retention",
    "paralax.orchestrator.email_auth",
    "paralax.agents.analyst.review",
    "paralax.orchestrator.talking_points",
    "paralax.orchestrator.agent_chat",
    "paralax.orchestrator.company_summaries",
)


def _write_failed_trail(session: object, error: BaseException) -> None:
    """A failed agent attempt still shows what it did (agent trail): the job handler hung its buffered steps
    on the exception; they are written here, after the job's own transaction was rolled back."""
    rec = getattr(error, "paralax_trail", None)
    if rec is None:
        return
    try:
        from paralax.services.trail import write_failed

        write_failed(session, rec, error)
    except Exception:  # noqa: BLE001 - the trail never stops the job from being marked failed
        log.warning("failed attempt's trail not written", exc_info=True)


def load_handler_modules() -> None:
    for name in HANDLER_MODULES:
        importlib.import_module(name)


class Worker:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        worker_id: str | None = None,
        clock: Clock | None = None,
        settings: Settings | None = None,
        kinds: list[str] | None = None,
    ) -> None:
        self.factory = factory
        self.worker_id = worker_id or process_name("worker")
        self.clock = clock or SystemClock()
        self.settings = settings or get_settings()
        self.kinds = kinds
        self._last_beat: datetime | None = None

    # ------------------------------------------------------------------ heartbeat

    def heartbeat(self) -> None:
        with self.factory() as s:
            beat(s, process=self.worker_id, role="worker", clock=self.clock)
            s.commit()
        self._last_beat = self.clock.now()

    def _beat_if_due(self) -> None:
        if self._last_beat is None or self.clock.now() - self._last_beat >= HEARTBEAT_INTERVAL:
            self.heartbeat()

    # ------------------------------------------------------------------ one job

    def _still_owned(self, s: Session, job_id: str, statuses: tuple[str, ...] = ("running",)) -> bool:
        """True while our claim stands (not reaped / re-claimed). set_waiting() keeps lease_owner."""
        with s.no_autoflush:
            row = s.execute(select(Job.lease_owner, Job.status).where(Job.id == job_id)).one_or_none()
        return row is not None and row[0] == self.worker_id and row[1] in statuses

    def run_once(self) -> bool:
        """Claim and run one job. Returns False when there was nothing to do."""
        job = queue.claim_next(
            self.factory,
            worker_id=self.worker_id,
            clock=self.clock,
            lease_seconds=self.settings.job_lease_seconds,
            kinds=self.kinds,
        )
        if job is None:
            return False

        error: Exception | None = None
        with self.factory() as s:
            try:
                j = s.get_one(Job, job.id)
                fn = get_handler(j.kind)
                if fn is None:
                    raise Permanent(f"no handler registered for job kind {j.kind!r}")
                ctx = JobContext(
                    session=s,
                    clock=self.clock,
                    settings=self.settings,
                    worker_id=self.worker_id,
                    factory=self.factory,
                )
                result = fn(ctx, j)
                if not self._still_owned(s, j.id, ("running", "waiting")):
                    # Our lease was reaped and the job moved on: drop this run's writes.
                    s.rollback()
                    log.warning("job %s lease lost before commit; discarding this run", job.id)
                    return True
                if j.status == "running":  # a handler may have parked it with set_waiting()
                    queue.complete(s, j, result, clock=self.clock)
                s.commit()
                log.info("job %s (%s) -> %s", j.id, j.kind, j.status)
            except (Exception, InstructionsChanged) as exc:
                s.rollback()
                error = exc

        if error is not None:
            if not isinstance(error, Permanent):
                log.warning("job %s (%s) raised %s", job.id, job.kind, type(error).__name__, exc_info=error)
            with self.factory() as s:
                if self._still_owned(s, job.id):
                    _write_failed_trail(s, error)
                    queue.fail(s, s.get_one(Job, job.id), error, clock=self.clock)
                    s.commit()
        return True

    # ------------------------------------------------------------------ loop

    def run_forever(self, stop_event: threading.Event) -> None:
        log.info("worker %s started", self.worker_id)
        while not stop_event.is_set():
            worked = False
            try:
                self._beat_if_due()
                worked = self.run_once()
            except Exception:
                log.exception("worker loop error; backing off")
            if not worked:
                stop_event.wait(self.settings.worker_poll_seconds)
        log.info("worker %s stopped", self.worker_id)


def install_stop_signals(stop: threading.Event) -> None:
    """Ctrl+C / SIGTERM set ``stop`` so the loop exits after the current job."""

    def _stop(signum: int, _frame: object) -> None:
        log.info("signal %s received; stopping after the current job", signum)
        stop.set()

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, _stop)
        except (ValueError, OSError):  # not the main thread, or unsupported on this platform
            continue


def run_pool(
    factory: sessionmaker[Session],
    stop: threading.Event,
    *,
    concurrency: int,
    settings: Settings | None = None,
    clock: Clock | None = None,
) -> None:
    """Run ``concurrency`` workers side by side, so agents work in parallel, not one after another.

    Each thread has its own worker id (lease owner + heartbeat) and claims its own job; the queue's claim is
    atomic, so no job runs twice. Returns once ``stop`` is set and every thread has finished its current job.
    """
    base = process_name("worker")[:56]
    n = max(1, concurrency)
    workers = [
        Worker(factory, worker_id=f"{base}#{i + 1}" if n > 1 else base, clock=clock, settings=settings)
        for i in range(n)
    ]
    threads = [
        threading.Thread(target=w.run_forever, args=(stop,), name=w.worker_id, daemon=True) for w in workers
    ]
    for t in threads:
        t.start()
    try:
        while any(t.is_alive() for t in threads):
            for t in threads:
                t.join(timeout=0.5)
    finally:
        stop.set()
        for t in threads:
            t.join()


def run_worker() -> None:
    from paralax.core.logging import setup_logging
    from paralax.db.session import session_factory

    setup_logging()
    load_handler_modules()
    settings = get_settings()
    stop = threading.Event()
    install_stop_signals(stop)
    try:
        run_pool(session_factory(), stop, concurrency=settings.worker_concurrency, settings=settings)
    except KeyboardInterrupt:
        stop.set()
        log.info("worker interrupted; stopped")


if __name__ == "__main__":
    run_worker()
