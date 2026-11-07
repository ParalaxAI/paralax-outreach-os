from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.events import transition_lead
from paralax.db.models import Campaign, CampaignCompany, Company, Event, Lead, Person
from paralax.domain.lead_states import IllegalTransition


def _lead(session) -> Lead:
    camp = Campaign(name="t")
    comp = Company(name="Acme", country="AE")
    session.add_all([camp, comp])
    session.flush()
    cc = CampaignCompany(campaign_id=camp.id, company_id=comp.id)
    person = Person(company_id=comp.id, full_name="Feras")
    session.add_all([cc, person])
    session.flush()
    lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id)
    session.add(lead)
    session.flush()
    return lead


def test_transition_writes_event_with_actor(session, clock) -> None:
    lead = _lead(session)
    transition_lead(session, lead, "contacted", actor_type="agent", actor_id="channel_operator", clock=clock)
    session.flush()
    assert lead.state == "contacted"
    assert lead.state_changed_at == clock.now()
    ev = session.scalars(select(Event).where(Event.entity_id == lead.id)).one()
    assert ev.type == "lead.state_changed"
    assert ev.payload == {"from": "new", "to": "contacted", "reason": ""}
    assert ev.actor_id == "channel_operator"
    assert ev.occurred_at.tzinfo is not None


def test_illegal_transition_changes_nothing(session) -> None:
    lead = _lead(session)
    with pytest.raises(IllegalTransition):
        transition_lead(session, lead, "won", actor_type="system")
    assert lead.state == "new"


def test_naive_datetimes_are_rejected(session) -> None:
    from datetime import datetime

    from paralax.db.models import Event as Ev

    session.add(
        Ev(occurred_at=datetime(2026, 1, 1), entity_type="x", entity_id="y", type="t", actor_type="system")
    )  # noqa: DTZ001
    with pytest.raises(Exception, match="naive"):
        session.flush()
