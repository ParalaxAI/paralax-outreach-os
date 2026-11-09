"""PDPL lawful-basis record per lead (UAE compliance pack, Day 5).

Locked: every new lead gets a record (whatever creates it); a FIRST message to a lead without a valid record
is blocked by Gate 8 (fail closed); the record holds sources and dates, never contact values.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.compliance.lawful_basis import LAWFUL_BASIS, add_months, get_record
from paralax.db.events import transition_lead
from paralax.db.models import LawfulBasisRecord
from paralax.domain.lead_states import LeadState
from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail


def test_every_new_lead_gets_a_record_with_sources_and_dates(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    session.flush()
    rec = get_record(session, w.lead.id)
    assert rec is not None and rec.lawful_basis == LAWFUL_BASIS
    assert rec.purpose and rec.created_at is not None and rec.retention_until is not None
    assert any("business contact details" in c for c in rec.data_categories)
    assert w.cp.value_normalized not in str(rec.contact_sources)  # no contact values in the record


def test_record_is_refreshed_when_the_lead_is_contacted(session, clock) -> None:
    w = build_world(session, clock, channel="whatsapp")
    transition_lead(session, w.lead, LeadState.CONTACTED, actor_type="system", clock=clock)
    session.flush()
    rec = get_record(session, w.lead.id)
    assert rec.last_contact_at == clock.now()
    assert rec.retention_until == add_months(clock.now(), 6)
    (src,) = [s for s in rec.contact_sources if s["contact_point_id"] == w.cp.id]
    assert src["channel"] == "whatsapp" and src["source"] and src["collected_at"]


@pytest.mark.parametrize("channel", ["email", "whatsapp", "linkedin"])
def test_first_message_without_a_record_is_blocked(session, clock, channel) -> None:
    w = build_world(session, clock, channel=channel)
    assert w.run().allowed  # baseline: the record exists
    session.execute(LawfulBasisRecord.__table__.delete().where(LawfulBasisRecord.lead_id == w.lead.id))
    session.expire_all()
    report = w.run()
    assert not report.allowed
    assert "compliance:no_lawful_basis_record" in report.reasons("compliance")


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("lawful_basis", "", "compliance:lawful_basis_invalid"),
        ("lawful_basis", "consent_maybe", "compliance:lawful_basis_invalid"),
        ("purpose", " ", "compliance:lawful_basis_no_purpose"),
    ],
)
def test_first_message_with_an_invalid_record_is_blocked(session, clock, field, value, reason) -> None:
    w = build_world(session, clock, channel="email")
    session.flush()
    rec = session.scalars(select(LawfulBasisRecord).where(LawfulBasisRecord.lead_id == w.lead.id)).one()
    setattr(rec, field, value)
    session.flush()
    report = w.run()
    assert not report.allowed and reason in report.reasons("compliance")


def test_erased_record_blocks_a_first_message(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    session.flush()
    get_record(session, w.lead.id).erased_at = clock.now()
    session.flush()
    assert "compliance:lawful_basis_erased" in w.run().reasons("compliance")
