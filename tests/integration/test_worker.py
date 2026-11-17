from __future__ import annotations

import threading

from sqlalchemy import select

from paralax.core.config import Settings
from paralax.core.version import code_version
from paralax.db.events import record_event
from paralax.db.models import Event, Heartbeat, Job
from paralax.orchestrator import queue
from paralax.orchestrator.errors import Permanent
from paralax.orchestrator.handlers import JobContext, get_handler, handler
from paralax.orchestrator.worker import Worker


@handler("test.worker.write")
def _write(ctx: JobContext, job: Job) -> dict:
    record_event(
        ctx.session,
        entity_type="job",
        entity_id=job.id,
        type="test.wrote",
        actor_type="system",
        clock=ctx.clock,
    )
    queue.enqueue(ctx.session, kind="test.worker.next", idempotency_key=f"next:{job.id}", clock=ctx.clock)
    return {"wrote": 1}


@handler("test.worker.boom")
def _boom(ctx: JobContext, job: Job) -> None:
    record_event(
        ctx.session,
        entity_type="job",
        entity_id=job.id,
        type="test.partial",
        actor_type="system",
        clock=ctx.clock,
    )
    queue.enqueue(ctx.session, kind="test.worker.next", idempotency_key=f"partial:{job.id}", clock=ctx.clock)
    ctx.session.flush()
    raise RuntimeError("handler exploded")


@handler("test.worker.permanent")
def _perm(ctx: JobContext, job: Job) -> None:
    raise Permanent("bad input")


@handler("test.worker.park")
def _park(ctx: JobContext, job: Job) -> None:
    queue.set_waiting(ctx.session, job, "decision:abc")


def _settings() -> Settings:
    return Settings(_env_file=None, paralax_env="test", worker_poll_seconds=0.01)


def _worker(factory, clock) -> Worker:
    return Worker(factory, worker_id="w-test", clock=clock, settings=_settings())


def _enqueue(factory, clock, kind, key, **kw) -> str:
    with factory() as s:
        j = queue.enqueue(s, kind=kind, idempotency_key=key, clock=clock, **kw)
        s.commit()
        return j.id


def test_run_once_empty_queue(factory, clock) -> None:
    assert _worker(factory, clock).run_once() is False


def test_handler_writes_and_completion_commit_together(factory, clock) -> None:
    jid = _enqueue(factory, clock, "test.worker.write", "w1")
    assert _worker(factory, clock).run_once() is True
    with factory() as s:
        job = s.get_one(Job, jid)
        assert job.status == "succeeded" and job.result == {"wrote": 1} and job.finished_at == clock.now()
        assert job.lease_owner is None
        assert s.scalars(select(Event).where(Event.type == "test.wrote")).one().entity_id == jid
        assert s.scalars(select(Job).where(Job.idempotency_key == f"next:{jid}")).one().status == "queued"


def test_raising_handler_leaves_no_partial_writes_and_retries(factory, clock) -> None:
    jid = _enqueue(factory, clock, "test.worker.boom", "b1", max_attempts=2)
    w = _worker(factory, clock)
    assert w.run_once() is True
    with factory() as s:
        job = s.get_one(Job, jid)
        assert job.status == "queued" and job.attempts == 1 and job.run_after > clock.now()
        assert "handler exploded" in job.last_error
        assert s.scalars(select(Event).where(Event.type == "test.partial")).all() == []
        assert s.scalars(select(Job).where(Job.idempotency_key == f"partial:{jid}")).first() is None
    clock.set(job.run_after)
    assert w.run_once() is True
    with factory() as s:
        assert s.get_one(Job, jid).status == "dead"
        assert s.scalars(select(Event).where(Event.type == "test.partial")).all() == []


def test_permanent_error_fails_job(factory, clock) -> None:
    jid = _enqueue(factory, clock, "test.worker.permanent", "p1")
    _worker(factory, clock).run_once()
    with factory() as s:
        assert s.get_one(Job, jid).status == "failed"


def test_unknown_kind_is_permanent_failure(factory, clock) -> None:
    assert get_handler("no.such.kind") is None
    jid = _enqueue(factory, clock, "no.such.kind", "u1")
    _worker(factory, clock).run_once()
    with factory() as s:
        job = s.get_one(Job, jid)
        assert job.status == "failed" and "no handler registered" in job.last_error


def test_handler_can_park_job(factory, clock) -> None:
    jid = _enqueue(factory, clock, "test.worker.park", "park1")
    _worker(factory, clock).run_once()
    with factory() as s:
        job = s.get_one(Job, jid)
        assert job.status == "waiting" and job.waiting_for == "decision:abc"


def test_lost_lease_discards_run(factory, clock) -> None:
    jid = _enqueue(factory, clock, "test.worker.write", "lost1")
    w = _worker(factory, clock)

    original = get_handler("test.worker.write")

    def steal(ctx: JobContext, job: Job) -> dict:
        # Another process reaps and re-claims the job while this handler runs.
        with factory() as other:
            other.get_one(Job, job.id).lease_owner = "someone-else"
            other.commit()
        return original(ctx, job)

    import paralax.orchestrator.handlers as h

    h._HANDLERS["test.worker.write"] = steal
    try:
        w.run_once()
    finally:
        h._HANDLERS["test.worker.write"] = original
    with factory() as s:
        assert s.get_one(Job, jid).status == "running"  # untouched by the stale worker
        assert s.scalars(select(Event).where(Event.type == "test.wrote")).all() == []


def test_heartbeat_upsert(factory, clock) -> None:
    w = _worker(factory, clock)
    w.heartbeat()
    clock.advance(seconds=20)
    w.heartbeat()
    with factory() as s:
        hb = s.scalars(select(Heartbeat)).one()
        assert hb.process == "w-test" and hb.role == "worker" and hb.version == code_version()
        assert hb.last_beat_at == clock.now() and hb.started_at < hb.last_beat_at


_BARRIER = threading.Barrier(2, timeout=10)


@handler("test.worker.rendezvous")
def _rendezvous(ctx: JobContext, job: Job) -> dict:
    # Returns only if the OTHER job is running at the same moment (else BrokenBarrierError).
    _BARRIER.wait()
    return {"met": True}


def test_worker_pool_runs_jobs_in_parallel(factory, clock) -> None:
    from paralax.orchestrator.worker import run_pool

    ids = [_enqueue(factory, clock, "test.worker.rendezvous", f"par{i}") for i in range(2)]
    stop = threading.Event()
    kwargs = {"concurrency": 2, "settings": _settings(), "clock": clock}
    t = threading.Thread(target=run_pool, args=(factory, stop), kwargs=kwargs)
    t.start()
    try:
        for _ in range(1000):
            with factory() as s:
                if all(s.get_one(Job, i).status == "succeeded" for i in ids):
                    break
            stop.wait(0.01)
    finally:
        stop.set()
        t.join(timeout=15)
    assert not t.is_alive()
    with factory() as s:
        assert [s.get_one(Job, i).status for i in ids] == ["succeeded", "succeeded"]
        owners = {s.get_one(Job, i).lease_owner for i in ids}
        assert len(s.scalars(select(Heartbeat).where(Heartbeat.role == "worker")).all()) == 2
        assert owners == {None}


def test_run_forever_processes_and_stops(factory, clock) -> None:
    jid = _enqueue(factory, clock, "system.noop", "noop1", payload={"a": 1})
    w = _worker(factory, clock)
    stop = threading.Event()
    t = threading.Thread(target=w.run_forever, args=(stop,))
    t.start()
    try:
        for _ in range(500):
            with factory() as s:
                if s.get_one(Job, jid).status == "succeeded":
                    break
            stop.wait(0.01)
    finally:
        stop.set()
        t.join(timeout=10)
    assert not t.is_alive()
    with factory() as s:
        assert s.get_one(Job, jid).result == {"ok": True, "echo": {"a": 1}}
        assert s.scalars(select(Heartbeat).where(Heartbeat.process == "w-test")).one()
