from __future__ import annotations

from sqlalchemy import select

from paralax.adapters.impl.notifier_fake import FakeNotifier
from paralax.alerts.service import open_alerts, resolve_alert
from paralax.core.config import Settings
from paralax.core.version import code_version
from paralax.db.models import Alert, Heartbeat, Job
from paralax.orchestrator import queue, watchdog
from paralax.orchestrator.heartbeat import beat
from paralax.orchestrator.scheduler import LEADER_PROCESS, Scheduler


def _settings() -> Settings:
    return Settings(_env_file=None, paralax_env="test", heartbeat_stale_seconds=120)


def _alerts(session, kind: str) -> list[Alert]:
    return list(session.scalars(select(Alert).where(Alert.kind == kind)))


def test_stale_heartbeat_alerts_once_then_resolves(session, clock) -> None:
    n = FakeNotifier()
    beat(session, process="worker:h:1", role="worker", clock=clock)
    watchdog.check(session, clock, _settings(), notifier=n)
    assert _alerts(session, "worker_down") == [] and n.sent == []

    clock.advance(seconds=121)
    summary = watchdog.check(session, clock, _settings(), notifier=n)
    assert summary["down"] == ["worker:h:1"]
    clock.advance(seconds=15)
    watchdog.check(session, clock, _settings(), notifier=n)
    [alert] = _alerts(session, "worker_down")
    assert alert.severity == "critical" and alert.occurrences == 2 and alert.emailed_at is not None
    assert alert.dedupe_key == "worker_down:worker:h:1"
    assert len(n.sent) == 1 and "worker:h:1" in n.sent[0][0]

    beat(session, process="worker:h:1", role="worker", clock=clock)
    summary = watchdog.check(session, clock, _settings(), notifier=n)
    assert summary["recovered"] == ["worker:h:1"]
    assert alert.resolved_at == clock.now()
    assert open_alerts(session) == []


def test_manually_resolved_outage_not_re_alerted_until_it_beats(session, clock) -> None:
    n = FakeNotifier()
    beat(session, process="worker:h:2", role="worker", clock=clock)
    clock.advance(seconds=200)
    watchdog.check(session, clock, _settings(), notifier=n)
    resolve_alert(session, _alerts(session, "worker_down")[0], clock=clock)
    clock.advance(seconds=15)
    watchdog.check(session, clock, _settings(), notifier=n)
    assert len(_alerts(session, "worker_down")) == 1 and len(n.sent) == 1
    # It comes back, then dies again: a new outage gets a new alert.
    beat(session, process="worker:h:2", role="worker", clock=clock)
    watchdog.check(session, clock, _settings(), notifier=n)
    clock.advance(seconds=200)
    watchdog.check(session, clock, _settings(), notifier=n)
    assert len(_alerts(session, "worker_down")) == 2 and len(n.sent) == 2


def test_stale_scheduler_also_alerts(session, clock) -> None:
    n = FakeNotifier()
    beat(session, process="scheduler:h:9", role="scheduler", clock=clock)
    clock.advance(seconds=500)
    watchdog.check(session, clock, _settings(), notifier=n)
    assert len(_alerts(session, "worker_down")) == 1


def test_version_mismatch_raises_stale_version(session, clock) -> None:
    n = FakeNotifier()
    beat(session, process="worker:h:3", role="worker", clock=clock, version="0.0.1+oldsha")
    beat(session, process="worker:h:4", role="worker", clock=clock)
    watchdog.check(session, clock, _settings(), notifier=n)
    [alert] = _alerts(session, "stale_version")
    assert alert.severity == "critical" and alert.dedupe_key == "stale_version:worker:h:3"
    assert "0.0.1+oldsha" in alert.message and code_version() in alert.message
    assert len(n.sent) == 1
    # Restarted on current code -> resolved.
    beat(session, process="worker:h:3", role="worker", clock=clock)
    watchdog.check(session, clock, _settings(), notifier=n)
    assert alert.resolved_at is not None


# ---------------------------------------------------------------- scheduler


def test_scheduler_tick_reaps_and_runs_watchdog(factory, clock) -> None:
    n = FakeNotifier()
    with factory() as s:
        queue.enqueue(s, kind="k", idempotency_key="j1", clock=clock)
        beat(s, process="worker:gone:1", role="worker", clock=clock)
        s.commit()
    queue.claim_next(factory, worker_id="worker:gone:1", clock=clock, lease_seconds=60)
    clock.advance(seconds=300)
    sched = Scheduler(factory, clock, settings=_settings(), notifier=n, holder_id="scheduler:a:1")
    summary = sched.tick()
    assert summary["leader"] is True and summary["reaped"] == 1 and summary["planned"] == 0
    assert summary["watchdog"]["down"] == ["worker:gone:1"]
    with factory() as s:
        assert s.scalars(select(Job).where(Job.kind != "inbox.poll")).one().status == "queued"
        assert s.scalars(select(Job).where(Job.kind == "inbox.poll")).one()  # one poll per minute
        assert len(n.sent) == 1
        hb = s.scalars(select(Heartbeat).where(Heartbeat.process == "scheduler:a:1")).one()
        assert hb.role == "scheduler" and hb.last_beat_at == clock.now()


def test_scheduler_single_leader_and_takeover(factory, clock) -> None:
    a = Scheduler(factory, clock, settings=_settings(), notifier=FakeNotifier(), holder_id="scheduler:a:1")
    b = Scheduler(factory, clock, settings=_settings(), notifier=FakeNotifier(), holder_id="scheduler:b:2")
    assert a.tick()["leader"] is True
    assert b.tick()["leader"] is False
    clock.advance(seconds=30)
    assert a.tick()["leader"] is True  # renews
    assert b.tick()["leader"] is False
    clock.advance(seconds=61)  # a stopped ticking
    assert b.tick()["leader"] is True
    assert a.tick()["leader"] is False
    with factory() as s:
        lock = s.scalars(select(Heartbeat).where(Heartbeat.process == LEADER_PROCESS)).one()
        assert lock.host == "scheduler:b:2" and lock.role == "leader_lock"


def test_leader_lock_row_is_not_watched(factory, clock) -> None:
    n = FakeNotifier()
    Scheduler(factory, clock, settings=_settings(), notifier=n, holder_id="scheduler:a:1").tick()
    clock.advance(seconds=1000)
    with factory() as s:
        watchdog.check(s, clock, _settings(), notifier=n)
        keys = {a.dedupe_key for a in s.scalars(select(Alert))}
    assert keys == {"worker_down:scheduler:a:1"}
