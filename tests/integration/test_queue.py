from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.adapters.impl.notifier_fake import FakeNotifier
from paralax.db.models import AccountPool, Alert, Event, Job, SendingAccount
from paralax.orchestrator import queue
from paralax.orchestrator.errors import ChannelProblem, Permanent, Retryable


def _enqueue(factory, clock, key, **kw) -> Job:
    with factory() as s:
        job = queue.enqueue(s, kind=kw.pop("kind", "t.job"), idempotency_key=key, clock=clock, **kw)
        s.commit()
        return job


def _get(factory, job_id) -> Job:
    with factory() as s:
        return s.get_one(Job, job_id)


def test_enqueue_is_idempotent(session, clock) -> None:
    a = queue.enqueue(session, kind="k", payload={"x": 1}, idempotency_key="same", clock=clock)
    b = queue.enqueue(session, kind="other", payload={"x": 2}, idempotency_key="same", clock=clock)
    assert a.id == b.id
    assert b.kind == "k" and b.payload == {"x": 1}
    assert session.scalars(select(Job)).all() == [a]
    assert a.run_after == clock.now() and a.status == "queued" and a.attempts == 0


def test_claim_order_priority_then_run_after(factory, clock) -> None:
    now = clock.now()
    late_hi = _enqueue(factory, clock, "late-hi", priority=10, run_after=now - timedelta(minutes=1))
    early_hi = _enqueue(factory, clock, "early-hi", priority=10, run_after=now - timedelta(minutes=5))
    low = _enqueue(factory, clock, "low", priority=200, run_after=now - timedelta(hours=1))
    order = [queue.claim_next(factory, worker_id="w", clock=clock).id for _ in range(3)]
    assert order == [early_hi.id, late_hi.id, low.id]
    assert queue.claim_next(factory, worker_id="w", clock=clock) is None


def test_claim_sets_lease_and_attempts(factory, clock) -> None:
    j = _enqueue(factory, clock, "a")
    got = queue.claim_next(factory, worker_id="w1", clock=clock, lease_seconds=60)
    assert got.id == j.id
    assert got.status == "running" and got.lease_owner == "w1" and got.attempts == 1
    assert got.lease_expires_at == clock.now() + timedelta(seconds=60)


def test_future_run_after_not_claimed(factory, clock) -> None:
    _enqueue(factory, clock, "future", run_after=clock.now() + timedelta(seconds=30))
    assert queue.claim_next(factory, worker_id="w", clock=clock) is None
    clock.advance(seconds=31)
    assert queue.claim_next(factory, worker_id="w", clock=clock) is not None


def test_claim_filters_by_kind(factory, clock) -> None:
    _enqueue(factory, clock, "a", kind="alpha")
    b = _enqueue(factory, clock, "b", kind="beta")
    assert queue.claim_next(factory, worker_id="w", clock=clock, kinds=["beta"]).id == b.id
    assert queue.claim_next(factory, worker_id="w", clock=clock, kinds=["beta"]) is None


def test_concurrent_claims_each_job_once(factory, clock) -> None:
    ids = {_enqueue(factory, clock, f"c{i}").id for i in range(50)}
    claimed: dict[str, list[str]] = {"w1": [], "w2": []}
    errors: list[BaseException] = []
    start = threading.Barrier(2)

    def run(wid: str) -> None:
        try:
            start.wait()
            while (job := queue.claim_next(factory, worker_id=wid, clock=clock)) is not None:
                claimed[wid].append(job.id)
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(w,)) for w in claimed]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    all_claimed = claimed["w1"] + claimed["w2"]
    assert len(all_claimed) == 50
    assert set(all_claimed) == ids
    with factory() as s:
        rows = s.scalars(select(Job)).all()
        assert all(j.status == "running" and j.attempts == 1 for j in rows)
        assert {j.lease_owner for j in rows} <= {"w1", "w2"}


def test_lease_expiry_reaped_and_reclaimed(factory, clock) -> None:
    j = _enqueue(factory, clock, "lease")
    queue.claim_next(factory, worker_id="dead-worker", clock=clock, lease_seconds=60)
    with factory() as s:
        assert queue.reap_expired_leases(s, clock) == 0
        s.commit()
    clock.advance(seconds=61)
    with factory() as s:
        assert queue.reap_expired_leases(s, clock) == 1
        s.commit()
    reaped = _get(factory, j.id)
    assert reaped.status == "queued" and reaped.lease_owner is None and "lease expired" in reaped.last_error
    again = queue.claim_next(factory, worker_id="w2", clock=clock)
    assert again.id == j.id and again.lease_owner == "w2" and again.attempts == 2


def test_reaped_with_no_attempts_left_is_dead(factory, clock) -> None:
    j = _enqueue(factory, clock, "lease-dead", max_attempts=1)
    queue.claim_next(factory, worker_id="w", clock=clock, lease_seconds=10)
    clock.advance(seconds=11)
    with factory() as s:
        assert queue.reap_expired_leases(s, clock) == 1
        s.commit()
    assert _get(factory, j.id).status == "dead"


def test_retryable_backs_off_then_dead(factory, clock) -> None:
    j = _enqueue(factory, clock, "retry", max_attempts=2)
    claimed = queue.claim_next(factory, worker_id="w", clock=clock)
    with factory() as s:
        queue.fail(s, claimed, Retryable("timeout"), clock=clock)
        s.commit()
    after = _get(factory, j.id)
    assert after.status == "queued" and after.attempts == 1
    assert after.run_after > clock.now()
    assert after.run_after <= clock.now() + timedelta(seconds=30)
    assert "Retryable: timeout" in after.last_error
    assert queue.claim_next(factory, worker_id="w", clock=clock) is None  # backing off

    clock.set(after.run_after)
    claimed = queue.claim_next(factory, worker_id="w", clock=clock)
    with factory() as s:
        queue.fail(s, claimed, RuntimeError("boom"), clock=clock)  # unknown errors are retryable
        s.commit()
    assert _get(factory, j.id).status == "dead"


def test_backoff_grows_and_is_capped() -> None:
    import random

    rng = random.Random(1)  # noqa: S311
    assert 15 <= queue.backoff_seconds(1, rng=rng) <= 30
    assert 30 <= queue.backoff_seconds(2, rng=rng) <= 60
    assert 1800 <= queue.backoff_seconds(30, rng=rng) <= 3600


def test_permanent_fails(factory, clock) -> None:
    j = _enqueue(factory, clock, "perm")
    claimed = queue.claim_next(factory, worker_id="w", clock=clock)
    with factory() as s:
        queue.fail(s, claimed, Permanent("400 bad request"), clock=clock)
        s.commit()
    after = _get(factory, j.id)
    assert after.status == "failed" and after.finished_at == clock.now()


def _account(session) -> SendingAccount:
    pool = AccountPool(channel="email", name="p")
    session.add(pool)
    session.flush()
    acct = SendingAccount(pool_id=pool.id, channel="email", provider="fake", address="a@x.test")
    session.add(acct)
    session.flush()
    return acct


def test_channel_problem_requeues_without_attempt_and_pauses_account(factory, clock) -> None:
    with factory() as s:
        acct_id = _account(s).id
        s.commit()
    j = _enqueue(factory, clock, "chan")
    claimed = queue.claim_next(factory, worker_id="w", clock=clock)
    assert claimed.attempts == 1
    notifier = FakeNotifier()
    with factory() as s:
        queue.fail(
            s, claimed, ChannelProblem("smtp auth failed", account_id=acct_id), clock=clock, notifier=notifier
        )
        s.commit()
    with factory() as s:
        after = s.get_one(Job, j.id)
        assert after.status == "queued"
        assert after.attempts == 0
        assert after.run_after == clock.now() + timedelta(minutes=5)
        assert s.get_one(SendingAccount, acct_id).status == "paused"
        alert = s.scalars(select(Alert)).one()
        assert alert.kind == "sending_paused" and alert.severity == "critical"
        assert alert.dedupe_key == f"sending_paused:{acct_id}"
        assert alert.emailed_at == clock.now()
        ev = s.scalars(select(Event).where(Event.type == "sending_account.paused")).one()
        assert ev.entity_id == acct_id
    assert len(notifier.sent) == 1


def test_set_waiting_and_resume(factory, clock) -> None:
    j = _enqueue(factory, clock, "wait")
    claimed = queue.claim_next(factory, worker_id="w", clock=clock)
    with factory() as s:
        queue.set_waiting(s, claimed, "decision:123")
        s.commit()
    w = _get(factory, j.id)
    assert w.status == "waiting" and w.waiting_for == "decision:123" and w.attempts == 0
    assert queue.claim_next(factory, worker_id="w", clock=clock) is None
    with factory() as s:
        assert queue.resume_waiting(s, "decision:other", clock) == 0
        assert queue.resume_waiting(s, "decision:123", clock) == 1
        s.commit()
    assert queue.claim_next(factory, worker_id="w", clock=clock).id == j.id


def test_cancel_jobs(factory, clock) -> None:
    a = _enqueue(factory, clock, "a", company_id="co1", kind="send")
    b = _enqueue(factory, clock, "b", company_id="co1", kind="research")
    c = _enqueue(factory, clock, "c", company_id="co2", kind="send")
    with factory() as s:
        with pytest.raises(ValueError):
            queue.cancel_jobs(s)
        assert queue.cancel_jobs(s, company_id="co1", kinds=["send"]) == 1
        s.commit()
    assert [_get(factory, x.id).status for x in (a, b, c)] == ["cancelled", "queued", "queued"]


def test_extend_lease(factory, clock) -> None:
    _enqueue(factory, clock, "ext")
    claimed = queue.claim_next(factory, worker_id="w", clock=clock, lease_seconds=60)
    clock.advance(seconds=50)
    with factory() as s:
        j = queue.extend_lease(s, claimed, clock, 120)
        s.commit()
        assert j.lease_expires_at == clock.now() + timedelta(seconds=120)
    clock.advance(seconds=100)
    with factory() as s:
        assert queue.reap_expired_leases(s, clock) == 0
