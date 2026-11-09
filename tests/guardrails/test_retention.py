"""6-month retention job (Day 5, PDPL storage limitation).

Locked: only people who NEVER replied are erased, and only after RETENTION_MONTHS since the last contact;
the salted suppression hashes stay (never re-added) and are never deleted; companies and company findings
stay; the run is idempotent; a dry run changes nothing.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from paralax.db.models import (
    Company,
    ContactPoint,
    Event,
    Finding,
    LawfulBasisRecord,
    Lead,
    Message,
    Person,
    Suppression,
)
from paralax.domain.lead_states import LeadState
from paralax.domain.suppression import is_suppressed
from paralax.orchestrator.handlers import JobContext, get_handler
from paralax.services.retention import run_retention
from tests.guardrails.builders import CONTACT_VALUES, build_world

pytestmark = pytest.mark.guardrail


def _world(session, clock):
    """Feras: contacted 7 months ago, never replied (eligible). Omar: never contacted, lead created now."""
    w = build_world(session, clock, channel="whatsapp")
    w.message.status = "sent"
    w.message.sent_at = clock.now() - timedelta(days=215)
    w.lead.state = LeadState.CONTACTED.value
    w.other_lead.created_at = clock.now() - timedelta(days=3)
    session.flush()
    return w


def _count(session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_erases_only_eligible_people_and_keeps_suppression(session, clock) -> None:
    w = _world(session, clock)
    company_findings = _count(session, Finding)
    res = run_retention(session, clock=clock)
    session.flush()
    assert res.erased == [w.person.id]

    person = session.get(Person, w.person.id)
    assert person.erased_at is not None and person.full_name == "" and person.title == ""
    cp = session.get(ContactPoint, w.cp.id)
    assert cp.value_normalized.startswith("erased:")
    assert session.get(Message, w.message.id).body == "[erased]"
    assert w.lead.state == LeadState.DO_NOT_CONTACT.value
    # the hash stays: the number can never be re-added or messaged
    assert is_suppressed(session, contact_values=[("whatsapp", CONTACT_VALUES["whatsapp"])])
    assert is_suppressed(session, person_id=w.person.id)
    rows = session.scalars(select(Suppression).where(Suppression.reason == "retention")).all()
    assert rows and all(r.value_display == "" for r in rows)
    # untouched: the other person, the companies, the company-level findings
    assert session.get(Person, w.other_person.id).full_name == "Omar Saleh"
    assert session.get(Company, w.company.id).name == "Acme Motors LLC"
    assert _count(session, Finding) == company_findings
    assert all(f.text != "[erased]" for f in session.scalars(select(Finding)) if f.person_id is None)
    # logged, and the PDPL record is kept without its sources
    types = [e.type for e in session.scalars(select(Event))]
    assert "retention.erased" in types and "retention.run" in types
    rec = session.scalars(select(LawfulBasisRecord).where(LawfulBasisRecord.lead_id == w.lead.id)).one()
    assert rec.erased_at is not None and all(s["source"] == "[erased]" for s in rec.contact_sources)


def test_never_touches_people_who_replied(session, clock) -> None:
    w = _world(session, clock)
    session.add(
        Message(
            lead_id=w.lead.id,
            channel="whatsapp",
            direction="in",
            body="Thanks, not now",
            status="delivered",
            received_at=clock.now() - timedelta(days=200),
        )
    )
    session.flush()
    assert run_retention(session, clock=clock).erased == []
    assert session.get(Person, w.person.id).full_name == "Feras Haddad"


@pytest.mark.parametrize("state", ["replied", "warm", "meeting_booked", "lost"])
def test_never_touches_leads_in_a_reply_state(session, clock, state) -> None:
    w = _world(session, clock)
    w.lead.state = state
    session.flush()
    assert run_retention(session, clock=clock).erased == []


def test_recent_contact_is_kept_and_months_are_configurable(session, clock) -> None:
    w = _world(session, clock)
    w.message.sent_at = clock.now() - timedelta(days=100)
    session.flush()
    assert run_retention(session, clock=clock).erased == []  # 6 months by default
    assert run_retention(session, clock=clock, months=3).erased == [w.person.id]


def test_idempotent(session, clock) -> None:
    w = _world(session, clock)
    first = run_retention(session, clock=clock)
    session.flush()
    sups = _count(session, Suppression)
    second = run_retention(session, clock=clock)
    session.flush()
    assert first.erased == [w.person.id] and second.erased == [] and second.candidates == []
    assert _count(session, Suppression) == sups


def test_dry_run_changes_nothing(session, clock) -> None:
    w = _world(session, clock)
    session.flush()
    before = {m.__tablename__: _count(session, m) for m in (Event, Suppression, Lead, LawfulBasisRecord)}
    res = run_retention(session, clock=clock, dry_run=True)
    session.flush()
    assert [c.person_id for c in res.candidates] == [w.person.id] and res.erased == []
    assert {
        m.__tablename__: _count(session, m) for m in (Event, Suppression, Lead, LawfulBasisRecord)
    } == before
    assert session.get(Person, w.person.id).full_name == "Feras Haddad"
    assert w.lead.state == LeadState.CONTACTED.value
    assert not is_suppressed(session, person_id=w.person.id)


def test_daily_job_runs_the_same_path(session, clock) -> None:
    import paralax.orchestrator.retention  # noqa: F401  (registers the handler)
    from paralax.core.config import Settings
    from paralax.db.models import Job

    w = _world(session, clock)
    fn = get_handler("retention.run")
    ctx = JobContext(
        session=session, clock=clock, settings=Settings(_env_file=None, paralax_env="test"), worker_id="t"
    )
    out = fn(ctx, Job(kind="retention.run", payload={"dry_run": True}, idempotency_key="x"))
    assert out["eligible"] == 1 and out["erased"] == 0
    out = fn(ctx, Job(kind="retention.run", payload={}, idempotency_key="y"))
    assert out["erased"] == 1 and session.get(Person, w.person.id).erased_at is not None


def test_scheduler_queues_it_once_a_day(factory, clock) -> None:
    from paralax.db.models import Job
    from paralax.orchestrator.scheduler import Scheduler

    sched = Scheduler(factory, clock)
    with factory() as s:
        assert sched.schedule_retention(s) is True
        s.commit()
    with factory() as s:
        sched.schedule_retention(s)
        s.commit()
        assert len(s.scalars(select(Job).where(Job.kind == "retention.run")).all()) == 1
