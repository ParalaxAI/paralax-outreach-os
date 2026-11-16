"""Read-only: how well did the Buyer Mapper cover the approved target companies?

For every company on the approved target list: did it end with a named person, only a company-level contact
(nobody named was found), or nothing yet? Plus how many named people there are per wave. It changes
nothing; it is the picture the owner needs to see how thin the public data is before drafting."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.db.models import CampaignCompany, Company, Lead, Person


def buyer_coverage(session: Session, campaign_id: str) -> dict[str, Any]:
    ccs = list(
        session.scalars(
            select(CampaignCompany).where(
                CampaignCompany.campaign_id == campaign_id, CampaignCompany.in_approved_target_list.is_(True)
            )
        )
    )
    names = {
        c.id: c.name
        for c in session.scalars(select(Company).where(Company.id.in_([cc.company_id for cc in ccs])))
    }
    named: list[str] = []
    contact_only: list[str] = []
    not_mapped: list[str] = []
    waves: dict[int, int] = {}
    people_total = 0
    for cc in ccs:
        rows = session.execute(
            select(Lead, Person)
            .join(Person, Person.id == Lead.person_id)
            .where(Lead.campaign_company_id == cc.id)
        ).all()
        people = [(lead, person) for lead, person in rows if not person.is_company_contact]
        label = names.get(cc.company_id, cc.company_id)
        if people:
            named.append(label)
            people_total += len(people)
            for lead, _ in people:
                waves[int(lead.wave or 0)] = waves.get(int(lead.wave or 0), 0) + 1
        elif rows:
            contact_only.append(label)
        else:
            not_mapped.append(label)
    total = len(ccs)

    def share(n: int) -> float:
        return round(n / total, 3) if total else 0.0

    return {
        "target_companies": total,
        "with_named_person": len(named),
        "company_contact_only": len(contact_only),
        "not_mapped_yet": len(not_mapped),
        "named_share": share(len(named)),
        "named_people": people_total,
        "people_per_company": round(people_total / len(named), 2) if named else 0.0,
        "by_wave": dict(sorted(waves.items())),
        "company_contact_only_names": sorted(contact_only),
        "not_mapped_names": sorted(not_mapped),
    }
