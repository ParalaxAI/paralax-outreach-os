"""Agent trail and erasure (PDPL): an erased person leaves nothing in the trail; the company-level steps of
the same jobs stay (owner, 29 Nov 2026; spec section 9.4)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.models import Campaign, CampaignCompany, Company, Lead, Person, TrailOutput, TrailStep
from paralax.services.erasure import erase

pytestmark = pytest.mark.guardrail


def test_erasure_removes_the_persons_trail_and_keeps_the_company_level_steps(session, clock) -> None:
    camp, co = Campaign(name="c"), Company(name="Dune Line Motors")
    session.add_all([camp, co])
    session.flush()
    cc = CampaignCompany(campaign_id=camp.id, company_id=co.id)
    p = Person(company_id=co.id, full_name="Feras Haddad")
    session.add_all([cc, p])
    session.flush()
    lead = Lead(campaign_id=camp.id, person_id=p.id, campaign_company_id=cc.id)
    session.add(lead)
    session.flush()

    def step(**kw):  # type: ignore[no-untyped-def]
        session.add(
            TrailStep(
                job_id="j",
                agent="a",
                campaign_id=camp.id,
                company_id=co.id,
                at=clock.now(),
                kind="read",
                **kw,
            )
        )

    step(target="https://dune.example/", seq=1)  # company level
    step(target="a LinkedIn profile", seq=2, person_id=p.id)
    step(target="Checking an email address at dune.example", seq=3, lead_id=lead.id)
    session.add_all(
        [
            TrailOutput(job_id="j", agent="b", at=clock.now(), output_type="person_card", output_id=p.id),
            TrailOutput(
                job_id="j", agent="c", at=clock.now(), output_type="message", output_id="m", lead_id=lead.id
            ),
            TrailOutput(
                job_id="j", agent="d", at=clock.now(), output_type="report", output_id="r", company_id=co.id
            ),
        ]
    )
    session.flush()
    erase(session, person_id=p.id, requested_by="owner", clock=clock)
    session.flush()
    assert [s.target for s in session.scalars(select(TrailStep))] == ["https://dune.example/"]
    assert [o.output_type for o in session.scalars(select(TrailOutput))] == ["report"]
