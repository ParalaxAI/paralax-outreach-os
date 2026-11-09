"""Demo seed: runs the Day-1 flow into a SEPARATE demo database (never the real one).

It uses a fixed clock (Monday 10:00 Dubai, inside the UAE allowed hours) so the stub sends aren't held for
office hours, a fake email sender (nothing leaves the machine), and a demo admin who makes the approval
decisions, so the dashboard shows a complete story: brief → approvals → leads through every state →
an opted-out lead whose next send is blocked → events and alerts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from paralax.core.clock import FrozenClock
from paralax.db import models  # noqa: F401
from paralax.db.base import Base
from paralax.db.models import Approval, Heartbeat, Job, User
from paralax.db.session import make_engine

DEMO_DB = "var/demo.db"


def _drain(factory, clock: FrozenClock, worker, rounds: int = 500) -> None:  # type: ignore[no-untyped-def]
    for _ in range(rounds):
        if not worker.run_once():
            clock.advance(seconds=4)
            with factory() as s:
                if not s.scalar(select(func.count()).select_from(Job).where(Job.status == "queued")):
                    return


def seed(
    db_path: str = DEMO_DB,
    admin_email: str = "demo@paralax.local",
    admin_password: str = "demo-password",  # noqa: S107  (demo DB only)
) -> str:
    from paralax.alerts.service import raise_alert
    from paralax.orchestrator.worker import Worker, load_handler_modules
    from paralax.services.campaigns import create_campaign, decide_approval, submit_brief
    from paralax.web.auth import create_user

    path = Path(db_path)
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    engine = make_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    load_handler_modules()
    clock = FrozenClock(datetime(2026, 11, 9, 6, 0, tzinfo=UTC))  # Mon 10:00 Dubai

    with factory() as s:
        admin = create_user(s, "Demo Admin", admin_email, admin_password, "admin")
        s.flush()
        camp = create_campaign(
            s, name="UAE dealers: speed to lead (demo)", owner_user_id=admin.id, clock=clock
        )
        # First an incomplete brief, to show Agent 1 sending it back.
        submit_brief(
            s,
            camp,
            direction="Car dealers",
            offer="WhatsApp agent",
            geography="UAE",
            goal_number=None,
            goal_metric="",
            goal_date=None,
            limits={"channels_allowed": ["email"]},
            user_id=admin.id,
            clock=clock,
        )
        s.commit()
        clock.advance(minutes=5)
        submit_brief(
            s,
            camp,
            direction="Dealers lose buyers because WhatsApp enquiries wait hours for a first reply",
            offer="WhatsApp lead handling: first reply in under 2 minutes, plus a 20-minute walkthrough call",
            geography="UAE",
            goal_number=10,
            goal_metric="meetings",
            goal_date=datetime(2026, 12, 15).date(),
            limits={"channels_allowed": ["email"], "languages": ["en"], "do_not_target": []},
            user_id=admin.id,
            clock=clock,
        )
        s.commit()
        brief_ap = s.scalars(
            select(Approval).where(Approval.kind == "brief", Approval.status == "pending")
        ).one()
        decide_approval(
            s, brief_ap.id, user=admin, decision="approved", notes="Demo: looks good", clock=clock
        )
        s.commit()
        admin_id = admin.id

    from paralax.core.config import get_settings

    settings = get_settings().model_copy(update={"pipeline_mode": "stub"})
    worker = Worker(factory, worker_id="demo-worker", clock=clock, settings=settings)
    for kind in ("target_list", "message_sample"):
        _drain(factory, clock, worker)
        with factory() as s:
            ap = s.scalars(select(Approval).where(Approval.kind == kind, Approval.status == "pending")).one()
            decide_approval(
                s,
                ap.id,
                user=s.get_one(User, admin_id),
                decision="approved",
                notes="Demo approval",
                clock=clock,
            )
            s.commit()
    _drain(factory, clock, worker)

    with factory() as s:
        # A stale heartbeat + an alert so the health strip and the alert centre have something to show.
        s.add(
            Heartbeat(
                process="worker:demo-laptop:1234",
                role="worker",
                host="demo-laptop",
                version="0.1.0+demo",
                started_at=clock.now(),
                last_beat_at=clock.now(),
            )
        )
        raise_alert(
            s,
            severity="critical",
            kind="worker_down",
            dedupe_key="worker_down:demo",
            subject="Demo: a worker stopped sending heartbeats",
            message="This is a demo alert. In production it is also emailed.",
            clock=clock,
        )
        s.commit()
    engine.dispose()
    return str(path)
