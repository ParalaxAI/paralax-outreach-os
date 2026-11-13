from __future__ import annotations

from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Finding, Lead, Person


def test_lead_review_explains_company_and_person_fit(member_client, factory, clock) -> None:
    with factory() as session:
        campaign = Campaign(name="UAE dealers")
        company = Company(name="Acme Motors", country="AE")
        session.add_all([campaign, company])
        session.flush()
        finding = Finding(
            campaign_id=campaign.id,
            company_id=company.id,
            kind="public_fact",
            method="website_check",
            text="Hiring a lead-response manager for WhatsApp enquiries.",
            source_url="https://acme.example/careers",
            observed_at=clock.now(),
            captured_by="qualifier",
        )
        session.add(finding)
        session.flush()
        company_in_campaign = CampaignCompany(
            campaign_id=campaign.id,
            company_id=company.id,
            status="qualified",
            priority=1,
            scores={
                "hard_intent": {
                    "value": 4,
                    "how_judged": "The vacancy names the problem this campaign solves.",
                    "finding_ids": [finding.id],
                }
            },
        )
        person = Person(
            company_id=company.id,
            full_name="Feras Haddad",
            title="Sales Director",
            profile_url="https://www.linkedin.com/in/feras-fixture",
            card={
                "buyer_map": {"relevance": "Owns the team that responds to enquiries."},
                "their_angle": "Their role oversees the response process we measured.",
            },
        )
        session.add_all([company_in_campaign, person])
        session.flush()
        session.add(
            Lead(
                campaign_id=campaign.id,
                person_id=person.id,
                campaign_company_id=company_in_campaign.id,
                buying_role="runs_function",
                relevance=0.9,
            )
        )
        session.add(
            ContactPoint(
                person_id=person.id,
                company_id=company.id,
                channel="linkedin",
                value_normalized=person.profile_url,
                verification="verified",
            )
        )
        session.commit()

    page = member_client.get("/lead-review")
    assert page.status_code == 200
    assert "Feras Haddad" in page.text
    assert "Why this company is a potential lead" in page.text
    assert "Why this person matters" in page.text
    assert "Hiring a lead-response manager" in page.text
    assert 'href="https://www.linkedin.com/in/feras-fixture"' in page.text


def test_lead_review_defaults_to_p1_and_p2(member_client, factory) -> None:
    with factory() as session:
        campaign = Campaign(name="Priority filter")
        session.add(campaign)
        for priority in (1, 3):
            company = Company(name=f"Company P{priority}", country="AE")
            session.add(company)
            session.flush()
            cc = CampaignCompany(
                campaign_id=campaign.id, company_id=company.id, status="qualified", priority=priority
            )
            person = Person(company_id=company.id, full_name=f"Person P{priority}")
            session.add_all([cc, person])
            session.flush()
            session.add(Lead(campaign_id=campaign.id, person_id=person.id, campaign_company_id=cc.id))
        session.commit()

    default_page = member_client.get("/lead-review").text
    all_page = member_client.get("/lead-review?priority=all").text
    assert "Person P1" in default_page and "Person P3" not in default_page
    assert "Person P1" in all_page and "Person P3" in all_page
