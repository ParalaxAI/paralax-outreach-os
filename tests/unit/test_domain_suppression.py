from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import Company, ContactPoint, Event, Person, Suppression
from paralax.domain.suppression import hash_value, is_suppressed, suppress, suppress_person_everywhere


def test_hash_is_normalised_and_salted():
    assert hash_value("email", " Feras@Acme.AE ") == hash_value("email", "feras@acme.ae")
    assert hash_value("phone", "050 123 4567") == hash_value("whatsapp", "+971501234567")
    assert hash_value("domain", "https://www.acme.ae/") == hash_value("domain", "acme.ae")
    assert hash_value("email", "feras@acme.ae") != hash_value("domain", "feras@acme.ae")
    h = hash_value("email", "feras@acme.ae")
    assert len(h) == 64 and "feras" not in h


def test_unknown_type_raises():
    with pytest.raises(ValueError):
        hash_value("fax", "123")


def test_suppress_is_idempotent_and_writes_one_event(session, clock):
    a = suppress(
        session, type="email", value="Feras@Acme.ae", reason="opt_out", source="inbound", clock=clock
    )
    b = suppress(session, type="email", value="feras@acme.ae ", reason="manual", clock=clock)
    assert a.id == b.id and b.reason == "opt_out"
    assert session.scalars(select(Suppression)).all() == [a]
    events = session.scalars(select(Event).where(Event.type == "suppression.added")).all()
    assert len(events) == 1
    assert events[0].entity_id == a.id
    assert "feras" not in str(events[0].payload)  # never the raw value


def test_suppress_empty_value_raises(session, clock):
    with pytest.raises(ValueError):
        suppress(session, type="email", value="  ", reason="manual", clock=clock)


def test_is_suppressed_matches_each_type(session, clock):
    assert (
        is_suppressed(
            session,
            person_id="p1",
            company_id="c1",
            contact_values=[("email", "x@acme.ae")],
            email_domains=["acme.ae"],
        )
        == []
    )
    suppress(session, type="domain", value="acme.ae", reason="manual", clock=clock)
    assert is_suppressed(session, contact_values=[("email", "anyone@ACME.ae")]) == [
        "suppressed:domain:manual"
    ]
    suppress(session, type="person", value="p1", reason="blocked", clock=clock)
    assert is_suppressed(session, person_id="p1") == ["suppressed:person:blocked"]
    suppress(session, type="company", value="c1", reason="manual", clock=clock)
    assert is_suppressed(session, company_id="c1") == ["suppressed:company:manual"]
    suppress(session, type="phone", value="+971501234567", reason="opt_out", clock=clock)
    assert is_suppressed(session, contact_values=[("whatsapp", "050 123 4567")]) == [
        "suppressed:phone:opt_out"
    ]
    suppress(
        session, type="linkedin", value="https://www.linkedin.com/in/Feras/", reason="reported", clock=clock
    )
    assert is_suppressed(session, contact_values=[("linkedin", "linkedin.com/in/feras")]) == [
        "suppressed:linkedin:reported"
    ]
    assert is_suppressed(session, email_domains=["https://www.acme.ae"]) == ["suppressed:domain:manual"]


def test_suppress_person_everywhere_covers_all_contact_points(session, clock):
    co = Company(name="Acme", country="AE")
    session.add(co)
    session.flush()
    p = Person(company_id=co.id, full_name="Feras", profile_url="https://linkedin.com/in/feras")
    session.add(p)
    session.flush()
    session.add_all(
        [
            ContactPoint(person_id=p.id, channel="email", value_normalized="feras@acme.ae"),
            ContactPoint(person_id=p.id, channel="whatsapp", value_normalized="+971501234567"),
        ]
    )
    session.flush()
    rows = suppress_person_everywhere(session, p.id, "opt_out", source="inbound:STOP", clock=clock)
    assert {r.type for r in rows} == {"person", "email", "phone", "linkedin"}
    assert is_suppressed(session, contact_values=[("whatsapp", "+971 50 123 4567")]) == [
        "suppressed:phone:opt_out"
    ]
    assert is_suppressed(session, contact_values=[("email", "feras@acme.ae")])
    # idempotent
    again = suppress_person_everywhere(session, p.id, "opt_out", clock=clock)
    assert {r.id for r in again} == {r.id for r in rows}
