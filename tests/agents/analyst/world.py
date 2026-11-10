"""A small, matured campaign for Analyst tests (test data only, fictional .example values).

``build(session, clock, people=60, replies=1)``: one wave-1 lead per company, every first touch on WhatsApp 30
days ago (matured), proxy findings and reports recorded before the first touch, ``replies`` of them replied
(positive). Every number the Analyst shows comes from the events written here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from paralax.core.clock import FrozenClock
from paralax.db.events import record_event
from paralax.db.models import Campaign, CampaignCompany, Company, Event, Lead, Message, Person


@dataclass
class W:
    campaign: Campaign
    leads: list[Lead] = field(default_factory=list)
    ccs: list[CampaignCompany] = field(default_factory=list)


def ev(s: Session, clock: FrozenClock, at: datetime, **kw) -> Event:  # type: ignore[no-untyped-def]
    e = record_event(s, clock=clock, actor_type="system", **kw)
    e.occurred_at = at
    return e


def build(
    session: Session, clock: FrozenClock, *, people: int = 60, replies: int = 1, days_ago: int = 30
) -> W:
    s, now = session, clock.now()
    camp = Campaign(name="Fixture dealers", status="active")
    s.add(camp)
    s.flush()
    w = W(campaign=camp)
    sent_at = now - timedelta(days=days_ago)
    for i in range(people):
        company = Company(
            name=f"Fixture Motors {i:02d}", normalized_domain=f"fixture{i:02d}.example", country="AE"
        )
        s.add(company)
        s.flush()
        cc = CampaignCompany(
            campaign_id=camp.id,
            company_id=company.id,
            priority=1 if i % 2 == 0 else 2,
            in_approved_target_list=True,
            status="qualified",
        )
        s.add(cc)
        s.flush()
        person = Person(company_id=company.id, full_name=f"Fixture Person {i:02d}", title="Owner")
        s.add(person)
        s.flush()
        lead = Lead(
            campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id, state="contacted", wave=1
        )
        s.add(lead)
        s.flush()
        w.leads.append(lead)
        w.ccs.append(cc)
        before = sent_at - timedelta(days=1)
        mapped = [person]
        if cc.priority == 1:  # the Buyer Mapper's 3 decision makers per P1 company
            for j in range(2):
                colleague = Person(
                    company_id=company.id, full_name=f"Fixture Colleague {i:02d}-{j}", title="GM"
                )
                s.add(colleague)
                mapped.append(colleague)
            s.flush()
        for m in mapped:
            ev(
                s,
                clock,
                before,
                entity_type="person",
                entity_id=m.id,
                type="buyer_mapper.person_mapped",
                campaign_id=camp.id,
                payload={"created": True},
            )
        ev(
            s,
            clock,
            before,
            entity_type="campaign_company",
            entity_id=cc.id,
            type="proxy_research.persisted",
            campaign_id=camp.id,
            payload={"created": 1},
        )
        ev(
            s,
            clock,
            before,
            entity_type="report",
            entity_id=f"rep-{i:02d}",
            type="report.version_created",
            campaign_id=camp.id,
            payload={"campaign_company_id": cc.id, "version": 1},
        )
        msg = Message(
            lead_id=lead.id,
            channel="whatsapp",
            direction="out",
            body="Hello",
            is_first_touch=True,
            status="sent",
            sent_at=sent_at,
        )
        s.add(msg)
        s.flush()
        ev(
            s,
            clock,
            sent_at,
            entity_type="lead",
            entity_id=lead.id,
            type="message.sent",
            campaign_id=camp.id,
            payload={"message_id": msg.id, "channel": "whatsapp"},
        )
        if i < replies:
            ev(
                s,
                clock,
                sent_at + timedelta(days=1),
                entity_type="lead",
                entity_id=lead.id,
                type="conversation.classified",
                campaign_id=camp.id,
                payload={"label": "positive", "counts_as_reply": True, "response_working_minutes": 9},
            )
    s.flush()
    return w
