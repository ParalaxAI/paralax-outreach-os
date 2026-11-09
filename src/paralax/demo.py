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


# --------------------------------------------------------------------------------------------- Day 2

DAY2_ACCOUNT = "ali@demo.seed.paralax.local"  # its own seed address, so a re-seed only clears demo mail


def _clear_demo_mail(root: Path, worlds: list) -> None:  # type: ignore[type-arg]
    """Remove only the demo's own seed-mail folders (the demo account's inbox and the fake dealers' sent
    folders), so a re-seed starts clean and a reply from an earlier run can't match a new message."""
    import shutil

    from paralax.adapters.impl.email_seed import _SAFE

    targets = [root / "inbox" / _SAFE.sub("_", DAY2_ACCOUNT)]
    targets += [root / "sent" / _SAFE.sub("_", d.email) for w in worlds for d in w.dealers if d.email]
    for t in targets:
        if t.is_dir():
            shutil.rmtree(t)


def seed_day2(
    db_path: str = DEMO_DB,
    admin_email: str = "demo@paralax.local",
    admin_password: str = "demo-password",  # noqa: S107  (demo DB only)
) -> dict[str, object]:
    """The Day-2 story on fakes, through the REAL pipeline (agents, gates, outbox, seed mailbox):

    - "UAE dealers" (Dubai + Sharjah): researched, target list and sample approved, six emails sent to the
      seed mailbox (var/seed_mail/sent), one normal reply and one STOP read back by the inbox poll;
    - "Ajman dealers": target list approved, drafts written, the message SAMPLE left pending;
    - "Ras Al Khaimah dealers": researched and reported, the TARGET LIST left pending;
    - each campaign's Market Mapper proposal for adjacent industries is a pending Gate 4 decision.
    """
    from paralax import demo_day2 as d2
    from paralax.adapters.impl import email_seed
    from paralax.agents.conversation_manager import fakes as cm_fakes
    from paralax.core.config import get_settings
    from paralax.db.models import Campaign, Lead, Message
    from paralax.orchestrator.queue import enqueue
    from paralax.orchestrator.sends import register_sender
    from paralax.orchestrator.worker import Worker, load_handler_modules
    from paralax.services.campaigns import decide_approval
    from paralax.web.auth import create_user

    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    engine = make_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    load_handler_modules()
    clock = FrozenClock(d2.START)  # Mon 10:00 Dubai
    root = Path(email_seed.DEFAULT_ROOT)
    plans = [
        ("UAE dealers: speed to lead (Day 2 demo)", "Dubai and Sharjah", d2.World(d2.DUBAI_SHARJAH)),
        ("Ajman dealers: speed to lead (demo)", "Ajman", d2.World(d2.AJMAN)),
        ("Ras Al Khaimah dealers: speed to lead (demo)", "Ras Al Khaimah", d2.World(d2.RAK)),
    ]
    _clear_demo_mail(root, [w for _, _, w in plans])

    worlds: dict[str, d2.World] = {}
    with factory() as s:
        admin = create_user(s, "Demo Admin", admin_email, admin_password, "admin")
        s.flush()
        d2.qualify_agents(s, clock)  # TEST QUALIFICATION for the FakeLLM (demo DB only)
        cm_fakes.qualify_fake(s, clock, d2.LLM_LABEL)  # the Conversation Manager's fake, same label
        account = d2.seed_account(s, address=DAY2_ACCOUNT)
        camp_ids = []
        for name, geography, world in plans:
            camp = d2.submit_and_approve_brief(s, name=name, geography=geography, admin=admin, clock=clock)
            worlds[camp.id] = world
            camp_ids.append(camp.id)
            clock.advance(minutes=1)
        s.commit()
        admin_id, account_addr = admin.id, account.address
    uae, ajman, _rak = camp_ids

    d2.install_fakes(lambda job: worlds[job.campaign_id])
    cm_fakes.install_fake(d2.LLM_LABEL)
    register_sender("seed", email_seed.SeedEmailSender(root, clock))
    settings = get_settings().model_copy(update={"pipeline_mode": "real"})
    worker = Worker(factory, worker_id="demo-worker", clock=clock, settings=settings)

    def approve(kind: str, campaign_id: str) -> None:
        with factory() as s:
            ap = s.scalars(
                select(Approval).where(
                    Approval.kind == kind, Approval.campaign_id == campaign_id, Approval.status == "pending"
                )
            ).one()
            decide_approval(
                s, ap.id, user=s.get_one(User, admin_id), decision="approved", notes="Demo", clock=clock
            )
            s.commit()

    try:
        _drain(factory, clock, worker, rounds=3000)
        approve("target_list", uae)
        approve("target_list", ajman)
        _drain(factory, clock, worker, rounds=3000)
        approve("message_sample", uae)
        _drain(factory, clock, worker, rounds=3000)

        # Replies land in the seed inbox: one normal reply, one STOP, and a stranger's email (ignored).
        clock.advance(minutes=25)
        with factory() as s:
            sent = s.scalars(
                select(Message)
                .join(Lead, Lead.id == Message.lead_id)
                .where(Lead.campaign_id == uae, Message.direction == "out", Message.status == "sent")
                .order_by(Message.sent_at, Message.id)
            ).all()
            replies = []
            for m, text in zip(sent[:2], ("Sounds interesting. Send it over, please.", "STOP"), strict=False):
                from paralax.db.models import ContactPoint

                cp = s.get_one(ContactPoint, m.contact_point_id)
                replies.append((cp.value_normalized, m.provider_message_id, m.subject, text))
        email_seed.write_reply(
            to_account=account_addr,
            from_address="buyer@stranger.example",
            in_reply_to="<not-ours@stranger.example>",
            subject="Is the Patrol still available?",
            text="Hi, is the car still available?",
            root=root,
            now=clock.now(),
        )
        for frm, mid, subject, text in replies:
            clock.advance(minutes=3)
            email_seed.write_reply(
                to_account=account_addr,
                from_address=frm,
                in_reply_to=mid,
                subject=subject,
                text=text,
                root=root,
                now=clock.now(),
            )
        with factory() as s:
            enqueue(s, kind="inbox.poll", idempotency_key="demo-day2-poll", clock=clock)
            s.commit()
        _drain(factory, clock, worker)

        with factory() as s:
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
            s.commit()
            pending = [
                f"{a.kind} ({s.get_one(Campaign, a.campaign_id).name})"
                for a in s.scalars(select(Approval).where(Approval.status == "pending"))
            ]
            sent_n = s.scalar(
                select(func.count(Message.id)).where(Message.direction == "out", Message.status == "sent")
            )
            failed = [(j.kind, j.last_error) for j in s.scalars(select(Job).where(Job.status == "failed"))]
    finally:
        d2.restore_handlers()
        cm_fakes.restore()
        register_sender("seed", email_seed.SeedEmailSender())
        engine.dispose()
    return {
        "path": str(path),
        "seed_mail": str(root),
        "sent": int(sent_n or 0),
        "pending_approvals": pending,
        "failed_jobs": failed,
    }
