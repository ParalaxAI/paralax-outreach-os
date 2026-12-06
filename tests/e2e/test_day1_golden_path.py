"""Day 1 definition of done, end to end with the real worker, gates, outbox and services:

brief submitted → approved → stub research → target list approved → three leads walk their paths through
every state and side exit → the opted-out lead's next send is BLOCKED by the gates → nothing sent twice.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select

from paralax.adapters.impl import email_fake
from paralax.core.clock import FrozenClock
from paralax.core.config import Settings
from paralax.db.models import Approval, Event, Job, Lead, Message, SendAttempt, Suppression, User
from paralax.orchestrator.worker import Worker


def _drain(factory, clock: FrozenClock, worker: Worker, max_rounds: int = 400) -> None:
    for _ in range(max_rounds):
        ran = worker.run_once()
        if not ran:
            clock.advance(seconds=4)  # let delayed steps become due
            with factory() as s:
                pending = s.scalar(select(func.count()).select_from(Job).where(Job.status == "queued"))
            if not pending:
                return


def test_day1_golden_path(factory, monkeypatch) -> None:
    import paralax.orchestrator.inbound  # noqa: F401  (register handlers)
    import paralax.orchestrator.pipeline  # noqa: F401
    import paralax.orchestrator.sends  # noqa: F401
    import paralax.orchestrator.stub_pipeline  # noqa: F401
    from paralax.services.campaigns import create_campaign, decide_approval, submit_brief

    email_fake.SENT.clear()
    # Monday 9 Nov 2026 06:00 UTC = 10:00 Dubai (inside the UAE allowed hours)
    clock = FrozenClock(datetime(2026, 11, 9, 6, 0, tzinfo=UTC))

    with factory() as s:
        admin = User(name="Ronit", email="ronit@example.com", password_hash="unused", role="admin")  # noqa: S106
        s.add(admin)
        s.flush()
        camp = create_campaign(s, name="Day 1 demo", owner_user_id=admin.id, clock=clock)
        submit_brief(
            s,
            camp,
            direction="Dealers lose buyers because WhatsApp enquiries wait hours for a first reply",
            offer="WhatsApp lead handling: first reply in under 2 minutes, 20-minute walkthrough call",
            offer_price_hint="",
            geography="UAE",
            goal_number=10,
            goal_metric="meetings",
            goal_date=datetime(2026, 12, 15, tzinfo=UTC).date(),
            limits={"channels_allowed": ["email"], "languages": ["en"], "do_not_target": []},
            user_id=admin.id,
            clock=clock,
        )
        s.commit()
        brief_approval = s.scalars(select(Approval).where(Approval.kind == "brief")).one()
        decide_approval(s, brief_approval.id, user=admin, decision="approved", clock=clock)
        s.commit()
        admin_id = admin.id

    worker = Worker(factory, worker_id="test-worker", clock=clock, settings=Settings(pipeline_mode="stub"))
    _drain(factory, clock, worker)

    with factory() as s:
        tl = s.scalars(select(Approval).where(Approval.kind == "target_list")).one()
        admin = s.get_one(User, admin_id)
        decide_approval(s, tl.id, user=admin, decision="approved", clock=clock)
        s.commit()

    _drain(factory, clock, worker)

    with factory() as s:
        sample = s.scalars(select(Approval).where(Approval.kind == "message_sample")).one()
        assert sample.snapshot["batch_size"] == 3 and len(sample.snapshot["messages"]) == 3
        # Nothing has been sent before the human approves the sample.
        assert not email_fake.SENT
        decide_approval(s, sample.id, user=s.get_one(User, admin_id), decision="approved", clock=clock)
        s.commit()

    _drain(factory, clock, worker)

    with factory() as s:
        states = {s.get_one(Lead, lead.id).state for lead in s.scalars(select(Lead))}
        if states != {"won", "lost", "do_not_contact"}:
            diag = [
                (m.status, m.gate_results)
                for m in s.scalars(select(Message).where(Message.direction == "out"))
            ]
            raise AssertionError(f"lead states {states}; outbound messages: {diag}")

        visited = {
            e.payload["to"] for e in s.scalars(select(Event).where(Event.type == "lead.state_changed"))
        }
        assert visited >= {
            "contacted",
            "engaged",
            "replied",
            "warm",
            "meeting_booked",
            "proposal_sent",
            "won",
            "lost",
            "cold",
            "do_not_contact",
        }

        # The opted-out lead: suppressed everywhere, and its later send was blocked by the gates.
        assert (
            s.scalar(select(func.count()).select_from(Suppression).where(Suppression.reason == "opt_out"))
            >= 1
        )
        blocked = s.scalars(select(Message).where(Message.status == "blocked")).all()
        assert blocked, "the send after STOP must be blocked"
        reasons = [b["reason"] for m in blocked for b in m.gate_results.get("blocks", [])]
        assert any("suppress" in r or "do_not_contact" in r or "outreach" in r for r in reasons), reasons

        # Nothing sent twice: one outbox attempt per sent message, and the fake provider saw each once.
        sent_attempts = s.scalars(select(SendAttempt).where(SendAttempt.status == "sent")).all()
        assert len(sent_attempts) == len({a.message_id for a in sent_attempts})
        assert len(email_fake.SENT) == len(sent_attempts)
        # Owner, 6 Dec 2026: no message carries an opt-out line (a STOP reply is still honoured).
        for m in s.scalars(select(Message).where(Message.status == "sent")):
            assert "Reply STOP to opt out." not in m.body
