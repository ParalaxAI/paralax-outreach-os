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


# ------------------------------------------------- business vs personal contacts (owner decision 10 Nov 2026)


def _company_contact(session, clock, w, company, cc, values):
    """A company-level contact record with ``values`` (channel, value), contacted 7 months ago, no reply."""
    p = Person(company_id=company.id, full_name="", title="", is_company_contact=True)
    session.add(p)
    session.flush()
    lead = Lead(campaign_id=w.campaign.id, person_id=p.id, campaign_company_id=cc.id, state="contacted")
    session.add(lead)
    session.flush()
    cps = []
    for channel, value in values:
        cp = ContactPoint(
            person_id=p.id,
            company_id=company.id,
            channel=channel,
            value_normalized=value,
            source=f"https://{company.normalized_domain}/contact",
            verification="verified",
            publicly_listed=True,
        )
        session.add(cp)
        cps.append(cp)
    session.flush()
    session.add(
        Message(
            lead_id=lead.id,
            channel=cps[0].channel,
            direction="out",
            contact_point_id=cps[0].id,
            body="Hello from Paralax. Reply STOP to opt out.",
            status="sent",
            sent_at=clock.now() - timedelta(days=215),
        )
    )
    session.flush()
    return p, lead, cps


def test_company_line_role_mailbox_and_listed_number_are_kept(session, clock) -> None:
    w = _world(session, clock)
    w.company.phones = ["+971551112233"]
    office, info, listed = "+97142345678", "info@acmemotors.ae", "+971551112233"
    p, lead, cps = _company_contact(
        session, clock, w, w.company, w.cc, [("whatsapp", office), ("email", info), ("whatsapp", listed)]
    )
    run_retention(session, clock=clock)
    session.flush()
    assert [cp.value_normalized for cp in cps] == [office, info, listed]  # untouched
    assert all(cp.erased_at is None for cp in cps)
    assert lead.state == "contacted" and session.get(Person, p.id).erased_at is None
    assert not is_suppressed(session, contact_values=[("whatsapp", office), ("email", info)])
    # (+971551112233 is a UAE mobile on the company record: business, as the only named person is a
    # Sales Manager, not the owner)


def test_named_persons_own_mobile_email_and_card_erased_business_ones_kept(session, clock) -> None:
    w = _world(session, clock)
    w.company.phones = ["+97142345678"]
    w.person.card = {"hooks": [{"text": "ran the Dubai Motor Show stand"}]}
    own_email = ContactPoint(
        person_id=w.person.id, company_id=w.company.id, channel="email", value_normalized="feras.h@gmail.com"
    )
    role = ContactPoint(
        person_id=w.person.id,
        company_id=w.company.id,
        channel="email",
        value_normalized="sales@acmemotors.ae",
    )
    office = ContactPoint(
        person_id=w.person.id, company_id=w.company.id, channel="phone", value_normalized="+97142345678"
    )
    session.add_all([own_email, role, office])
    session.flush()
    res = run_retention(session, clock=clock)
    session.flush()
    assert res.erased == [w.person.id]
    person = session.get(Person, w.person.id)
    assert person.full_name == "" and person.card == {}
    assert w.cp.value_normalized.startswith("erased:") and own_email.value_normalized.startswith("erased:")
    assert is_suppressed(session, contact_values=[("whatsapp", CONTACT_VALUES["whatsapp"])])
    assert is_suppressed(session, contact_values=[("email", "feras.h@gmail.com")])
    # business contacts on his record: kept and NOT suppressed
    assert role.value_normalized == "sales@acmemotors.ae" and role.erased_at is None
    assert office.value_normalized == "+97142345678" and office.erased_at is None
    assert not is_suppressed(session, contact_values=[("phone", "+97142345678")])


def test_sole_owners_personal_mobile_as_company_number_is_erased(session, clock) -> None:
    w = _world(session, clock)
    w.other_person.title = "Owner & Founder"  # the only named person at Zenith Autos
    w.other_company.phones = ["+971509998877", "+97165551234"]
    mobile, landline = "+971509998877", "+97165551234"
    p, lead, (m_cp, l_cp) = _company_contact(
        session, clock, w, w.other_company, w.other_cc, [("whatsapp", mobile), ("phone", landline)]
    )
    dry = run_retention(session, clock=clock, dry_run=True)
    assert [ln.contact_point_id for ln in dry.lines] == [m_cp.id] and m_cp.erased_at is None
    res = run_retention(session, clock=clock)
    session.flush()
    assert res.erased_lines == [m_cp.id]
    assert m_cp.value_normalized.startswith("erased:") and m_cp.erased_at is not None
    assert is_suppressed(session, contact_values=[("whatsapp", mobile)])  # hash kept forever
    assert landline in w.other_company.phones and mobile not in w.other_company.phones
    assert l_cp.value_normalized == landline and l_cp.erased_at is None  # the office line stays
    assert session.get(Person, p.id).erased_at is None and lead.state == "contacted"
    msg = session.scalars(select(Message).where(Message.contact_point_id == m_cp.id)).one()
    assert msg.body == "[erased]"
    assert session.get(Company, w.other_company.id).name == "Zenith Autos"
    # idempotent
    assert run_retention(session, clock=clock).erased_lines == []


def test_contact_finder_personal_flag_on_a_company_record_is_erased(session, clock) -> None:
    w = _world(session, clock)
    _, _, (cp,) = _company_contact(session, clock, w, w.company, w.cc, [("whatsapp", "+971502223344")])
    cp.details = {"personal": True}
    session.flush()
    assert run_retention(session, clock=clock).erased_lines == [cp.id]
