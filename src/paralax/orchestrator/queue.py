"""Durable DB job queue: idempotency keys, leases + reaper, retry with backoff.

Claiming is atomic on both backends:
- Postgres: ``SELECT ... FOR UPDATE SKIP LOCKED`` then update, in one transaction.
- SQLite: one ``UPDATE jobs ... WHERE id = (SELECT id ... LIMIT 1) AND status='queued' RETURNING id`` inside
  ``BEGIN IMMEDIATE`` (SQLite >= 3.35).

Everything takes the injected Clock; all datetimes are timezone-aware UTC.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from paralax.adapters.capabilities.notifier import Notifier
from paralax.core.clock import Clock, SystemClock
from paralax.core.logging import redact
from paralax.db.events import record_event
from paralax.db.models import Job, SendingAccount
from paralax.orchestrator.errors import ChannelProblem, InstructionsChanged, Permanent

log = logging.getLogger(__name__)

BACKOFF_BASE_SECONDS = 30
BACKOFF_CAP_SECONDS = 3600
CHANNEL_PROBLEM_DELAY = timedelta(minutes=5)

ACTIVE_STATUSES = ("queued", "running", "waiting")
TERMINAL_STATUSES = ("succeeded", "failed", "dead", "cancelled")


# --------------------------------------------------------------------------- helpers


def _attach(session: Session, job: Job) -> Job:
    """Return the session-bound instance for ``job`` (claim_next returns a detached Job)."""
    if job in session:
        return job
    return session.get_one(Job, job.id)


def _err_text(error: BaseException) -> str:
    return redact(f"{type(error).__name__}: {error}")[:4000]


def backoff_seconds(attempts: int, *, rng: random.Random | None = None) -> float:
    """Exponential backoff with jitter: base 30s doubling per attempt, capped at 1h; jitter in [50%, 100%]."""
    rng = rng or random.Random()  # noqa: S311 - jitter, not crypto
    raw = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** max(0, attempts - 1))
    return raw / 2 + rng.uniform(0, raw / 2)


# --------------------------------------------------------------------------- enqueue / claim


def enqueue(
    session: Session,
    *,
    kind: str,
    payload: dict[str, Any] | None = None,
    idempotency_key: str,
    run_after: datetime | None = None,
    priority: int = 100,
    max_attempts: int = 5,
    campaign_id: str | None = None,
    lead_id: str | None = None,
    company_id: str | None = None,
    parent_job_id: str | None = None,
    clock: Clock | None = None,
) -> Job:
    """Add a job. Idempotent: an existing job with the same key is returned unchanged.

    The job is added to ``session`` (flushed, not committed) so it commits with the caller's state change.
    """
    existing = session.scalars(select(Job).where(Job.idempotency_key == idempotency_key)).first()
    if existing is not None:
        return existing
    now = (clock or SystemClock()).now()
    job = Job(
        kind=kind,
        payload=payload or {},
        idempotency_key=idempotency_key,
        status="queued",
        priority=priority,
        run_after=run_after or now,
        attempts=0,
        max_attempts=max_attempts,
        campaign_id=campaign_id,
        lead_id=lead_id,
        company_id=company_id,
        parent_job_id=parent_job_id,
    )
    if session.get_bind().dialect.name == "sqlite":
        # No savepoint on SQLite: pysqlite's SAVEPOINT handling could commit the job on its own,
        # breaking "state change and next job commit together". Writers are serialised there anyway.
        session.add(job)
        session.flush()
        return job
    # A savepoint keeps the caller's transaction usable if another process inserted the same key first.
    try:
        with session.begin_nested():
            session.add(job)
            session.flush()
    except IntegrityError:
        existing = session.scalars(select(Job).where(Job.idempotency_key == idempotency_key)).first()
        if existing is None:
            raise
        return existing
    return job


def _claim_filters(now: datetime, kinds: Iterable[str] | None) -> list[Any]:
    conds: list[Any] = [Job.status == "queued", Job.run_after <= now]
    if kinds is not None:
        conds.append(Job.kind.in_(list(kinds)))
    return conds


_CLAIM_ORDER = (Job.priority.asc(), Job.run_after.asc(), Job.created_at.asc(), Job.id.asc())


def claim_next(
    factory: sessionmaker[Session],
    *,
    worker_id: str,
    clock: Clock,
    lease_seconds: int = 300,
    kinds: Iterable[str] | None = None,
) -> Job | None:
    """Atomically claim the best runnable job (priority, then run_after). Returns a detached Job or None."""
    now = clock.now()
    lease_until = now + timedelta(seconds=lease_seconds)
    kinds = list(kinds) if kinds is not None else None
    with factory() as session:
        dialect = session.get_bind().dialect.name
        if dialect == "sqlite":
            job_id = _claim_sqlite(session, worker_id, now, lease_until, kinds)
        else:
            job_id = _claim_locking(session, worker_id, now, lease_until, kinds)
        if job_id is None:
            return None
        job = session.get_one(Job, job_id)
        session.expunge(job)
        return job


def _claim_sqlite(
    session: Session, worker_id: str, now: datetime, lease_until: datetime, kinds: list[str] | None
) -> str | None:
    conn = session.connection()
    conn.exec_driver_sql("BEGIN IMMEDIATE")
    try:
        pick = select(Job.id).where(*_claim_filters(now, kinds)).order_by(*_CLAIM_ORDER).limit(1)
        stmt = (
            update(Job.__table__)
            .where(Job.__table__.c.id == pick.scalar_subquery(), Job.__table__.c.status == "queued")
            .values(
                status="running",
                lease_owner=worker_id,
                lease_expires_at=lease_until,
                attempts=Job.__table__.c.attempts + 1,
            )
            .returning(Job.__table__.c.id)
        )
        job_id = conn.execute(stmt).scalar_one_or_none()
        session.commit()
        return job_id
    except BaseException:
        session.rollback()
        raise


def _claim_locking(
    session: Session, worker_id: str, now: datetime, lease_until: datetime, kinds: list[str] | None
) -> str | None:
    try:
        job = session.scalars(
            select(Job)
            .where(*_claim_filters(now, kinds))
            .order_by(*_CLAIM_ORDER)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).first()
        if job is None:
            session.rollback()
            return None
        job.status = "running"
        job.lease_owner = worker_id
        job.lease_expires_at = lease_until
        job.attempts += 1
        job_id = job.id
        session.commit()
        return job_id
    except BaseException:
        session.rollback()
        raise


# --------------------------------------------------------------------------- outcomes


def complete(
    session: Session, job: Job, result: dict[str, Any] | None = None, clock: Clock | None = None
) -> Job:
    clock = clock or SystemClock()
    j = _attach(session, job)
    j.status = "succeeded"
    j.result = result or {}
    j.finished_at = clock.now()
    j.lease_owner = None
    j.lease_expires_at = None
    j.last_error = ""
    session.flush()
    return j


def fail(
    session: Session,
    job: Job,
    error: BaseException,
    clock: Clock | None = None,
    *,
    notifier: Notifier | None = None,
) -> Job:
    """Record a failed run.

    - ChannelProblem: back to queued, attempt not consumed, run_after +5 min, account paused + critical alert.
    - Permanent: failed.
    - Retryable / anything else: queued with exponential backoff, or dead once max_attempts is reached.
    """
    clock = clock or SystemClock()
    j = _attach(session, job)
    now = clock.now()
    j.last_error = _err_text(error)
    j.lease_owner = None
    j.lease_expires_at = None

    if isinstance(error, InstructionsChanged):  # chat steering: restart now under the new instruction
        j.status = "queued"
        j.attempts = max(0, j.attempts - 1)
        j.run_after = now
    elif isinstance(error, ChannelProblem):
        j.status = "queued"
        j.attempts = max(0, j.attempts - 1)
        j.run_after = now + CHANNEL_PROBLEM_DELAY
        _pause_account(session, error, job=j, clock=clock, notifier=notifier)
    elif isinstance(error, Permanent):
        j.status = "failed"
        j.finished_at = now
    elif j.attempts >= j.max_attempts:
        j.status = "dead"
        j.finished_at = now
    else:
        j.status = "queued"
        j.run_after = now + timedelta(seconds=backoff_seconds(j.attempts))
    session.flush()
    log.info("job %s (%s) failed -> %s: %s", j.id, j.kind, j.status, j.last_error)
    return j


def _pause_account(
    session: Session, error: ChannelProblem, *, job: Job, clock: Clock, notifier: Notifier | None
) -> None:
    from paralax.alerts.service import raise_alert

    account = session.get(SendingAccount, error.account_id) if error.account_id else None
    if account is None and error.account_id:
        # adapters raise with the PROVIDER's account id (Unipile acc_..., a WAHA session): find ours by it
        account = session.scalars(
            select(SendingAccount).where(SendingAccount.provider_account_ref == error.account_id)
        ).first()
    if account is not None and account.status not in ("paused", "banned", "suspended", "retired"):
        previous = account.status
        account.status = "paused"
        record_event(
            session,
            entity_type="sending_account",
            entity_id=account.id,
            type="sending_account.paused",
            actor_type="system",
            actor_id="queue",
            campaign_id=job.campaign_id,
            payload={"from": previous, "reason": error.reason, "job_kind": job.kind},
            job_id=job.id,
            clock=clock,
        )
    label = account.address if account is not None else (error.account_id or "unknown account")
    raise_alert(
        session,
        severity="critical",
        kind="sending_paused",
        dedupe_key=f"sending_paused:{error.account_id or 'unknown'}",
        subject=f"Sending paused: {label}",
        message=f"Channel problem while running job {job.kind} ({job.id}): {error.reason}",
        clock=clock,
        notifier=notifier,
    )


# --------------------------------------------------------------------------- waiting / cancel / leases


def set_waiting(session: Session, job: Job, waiting_for: str) -> Job:
    """Park a job until ``resume_waiting(waiting_for)``. Parking itself does not use up an attempt."""
    j = _attach(session, job)
    if j.status == "running":
        j.attempts = max(0, j.attempts - 1)
    j.status = "waiting"
    j.waiting_for = waiting_for
    j.lease_expires_at = None
    session.flush()
    return j


def resume_waiting(session: Session, waiting_for: str, clock: Clock) -> int:
    jobs = session.scalars(select(Job).where(Job.status == "waiting", Job.waiting_for == waiting_for))
    n = 0
    for j in jobs:
        j.status = "queued"
        j.waiting_for = None
        j.lease_owner = None
        j.run_after = clock.now()
        n += 1
    session.flush()
    return n


def cancel_jobs(
    session: Session,
    *,
    company_id: str | None = None,
    lead_id: str | None = None,
    kinds: Iterable[str] | None = None,
) -> int:
    """Cancel queued/waiting jobs matching ALL given filters. At least one filter is required."""
    conds: list[Any] = [Job.status.in_(("queued", "waiting"))]
    if company_id is not None:
        conds.append(Job.company_id == company_id)
    if lead_id is not None:
        conds.append(Job.lead_id == lead_id)
    if kinds is not None:
        conds.append(Job.kind.in_(list(kinds)))
    if len(conds) == 1:
        raise ValueError("cancel_jobs needs company_id, lead_id or kinds")
    n = 0
    for j in session.scalars(select(Job).where(*conds)):
        j.status = "cancelled"
        j.waiting_for = None
        n += 1
    session.flush()
    return n


def extend_lease(session: Session, job: Job, clock: Clock, lease_seconds: int = 300) -> Job:
    j = _attach(session, job)
    if j.status != "running":
        raise ValueError(f"job {j.id} is {j.status}, not running; cannot extend its lease")
    j.lease_expires_at = clock.now() + timedelta(seconds=lease_seconds)
    session.flush()
    return j


def reap_expired_leases(session: Session, clock: Clock) -> int:
    """Running jobs whose lease expired (worker died) go back to queued, or dead if out of attempts."""
    now = clock.now()
    n = 0
    for j in session.scalars(select(Job).where(Job.status == "running", Job.lease_expires_at < now)):
        j.last_error = f"lease expired (owner {j.lease_owner})"
        j.lease_owner = None
        j.lease_expires_at = None
        if j.attempts >= j.max_attempts:
            j.status = "dead"
            j.finished_at = now
        else:
            j.status = "queued"
            j.run_after = now
        n += 1
    session.flush()
    if n:
        log.warning("reaped %d job(s) with expired leases", n)
    return n
