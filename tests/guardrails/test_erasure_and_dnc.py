"""Guardrail 7 / decisions D2-D3: erasure is immediate and total; imported do-not-call numbers are
never contacted."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import ContactPoint, ErasureRequest, Lead, Message, Person, Suppression
from paralax.domain.suppression import is_suppressed
from paralax.services.dnc_import import import_dnc
from paralax.services.erasure import ERASED, erase
from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail


def test_erasure_by_email_scrubs_and_blocks_every_channel(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    email = w.cp.value_normalized
    session.flush()
    res = erase(session, email=email.upper(), requested_by="ronit", clock=clock)
    session.flush()

    person = session.get(Person, w.person.id)
    assert person.erased_at is not None and person.full_name == "" and person.card == {}
    for cp in session.scalars(select(ContactPoint).where(ContactPoint.person_id == w.person.id)):
        assert cp.value_normalized.startswith("erased:") and cp.erased_at is not None
    for m in session.scalars(select(Message).where(Message.lead_id == w.lead.id)):
        assert m.body == ERASED and m.subject == ERASED
    assert session.get(Lead, w.lead.id).state == "do_not_contact"
    # suppressed by hash on every channel; no readable copy kept
    assert is_suppressed(session, person_id=w.person.id)
    assert is_suppressed(session, contact_values=[("email", email)])
    assert all(
        s.value_display == ""
        for s in session.scalars(select(Suppression).where(Suppression.reason == "erasure"))
    )
    req = session.get(ErasureRequest, res.request_id)
    assert req.completed_at is not None and email not in req.subject  # no personal data in the record
    # and the gates block any further send
    w.message.status = "approved"
    assert not w.run().allowed


def test_erasure_of_an_identifier_we_never_stored_still_suppresses(session, clock) -> None:
    erase(session, phone="+971 50 999 8877", requested_by="ronit", clock=clock)
    session.flush()
    assert is_suppressed(session, contact_values=[("phone", "+971509998877")])


def test_dnc_import_suppresses_numbers_on_all_channels(session, clock) -> None:
    text = "name,number\nA,+971 4 345 6789\nB,050 111 2222\nbad,12\n"
    res = import_dnc(session, text, source="TDRA DNCR extract (test)", clock=clock)
    session.flush()
    assert (res.suppressed, res.invalid) == (2, 0)
    assert is_suppressed(session, contact_values=[("phone", "+97143456789")])
    assert is_suppressed(session, contact_values=[("whatsapp", "+971501112222")])
    reasons = {s.reason for s in session.scalars(select(Suppression))}
    assert reasons == {"dnc_list"}
