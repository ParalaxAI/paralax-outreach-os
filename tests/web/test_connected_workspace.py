"""Actual owned pages, CSRF mutations and empty/foreign workspace states."""

from sqlalchemy import select

from paralax.db.models import Campaign, CreationSession, User, WorkflowOperation
from paralax.services.campaign_creator import generate_creation, submit_creation
from tests.web.helpers import ADMIN_PW, MEMBER_PW, login, post


def agency_flow(client):
    page = "/agency/new"
    assert client.get(page).status_code == 200
    response = post(
        client,
        page,
        {
            "name": "Test agency",
            "offer": "Enquiry automation for local businesses",
            "description": "Owner-provided agency context",
            "request_key": "agency-request",
        },
        page=page,
    )
    assert response.status_code == 303
    return response.headers["location"]


def test_agency_strategy_manual_opportunity_to_target_brief_and_workspace(admin_client, factory, clock, app):
    page = agency_flow(admin_client)
    project_id = page.split("/")[2]
    assert "Strategy and opportunities" in admin_client.get(page).text
    response = post(
        admin_client,
        page,
        {
            "category": "Automation",
            "geography": "Dubai",
            "countries": "AE",
            "request_key": "strategy-request",
        },
        page=page,
    )
    assert response.status_code == 303
    path = response.headers["location"]
    with factory() as session:
        row = session.scalar(select(WorkflowOperation).where(WorkflowOperation.kind == "strategy"))
        row.status, row.result = (
            "ready",
            {
                "cards": [],
                "competitors": [],
                "positioning": "Owner positioning",
                "search_terms": ["enquiry automation"],
                "sources": [{"id": "owner_input", "url": ""}],
                "warnings": [],
            },
        )
        session.commit()
        operation_id, revision = row.id, row.revision
    text = admin_client.get(path).text
    assert "Market coverage" not in text and "Start with your own hypothesis" in text
    action = f"/projects/{project_id}/strategy/{operation_id}"
    response = post(
        admin_client,
        action,
        {
            "action": "add",
            "revision": str(revision),
            "name": "Clinics",
            "buyer_role": "Owner",
            "problem": "Clinics lose leads when manual follow-up is delayed",
            "rationale": "Owner hypothesis",
            "inclusion": "Independent businesses",
        },
        page=path,
    )
    assert response.status_code == 303
    with factory() as session:
        row = session.get_one(WorkflowOperation, operation_id)
        revision = row.revision
    assert "Market coverage not measured" in admin_client.get(path).text
    response = post(
        admin_client,
        action,
        {"action": "choose", "revision": str(revision), "index": "0", "request_key": "card-choice"},
        page=path,
    )
    assert response.status_code == 303 and "/creator/" in response.headers["location"]
    with factory() as session:
        creation = session.scalar(select(CreationSession))
        generate_creation(session, creation, clock=clock)
        user = session.get_one(User, creation.owner_user_id)
        campaign_id = submit_creation(
            session,
            creation,
            user=user,
            revision=creation.revision,
            selected=[0],
            goal_number="10",
            goal_metric="meetings booked",
            goal_date="2027-01-01",
            channel="email",
            budget="20",
            sender_name="Agency owner",
            clock=clock,
        )[0]
        session.commit()
    for tab, expected in [
        ("strategy", "Your campaign strategy"),
        ("companies", "No companies in this view"),
        ("people", "No decision-makers"),
        ("messages", "Choose a message"),
    ]:
        response = admin_client.get(f"/campaigns/{campaign_id}/workspace?tab={tab}")
        assert response.status_code == 200, response.text
        assert expected in response.text
    assert "Nothing sends from this workspace" in response.text


def test_foreign_agency_strategy_and_campaign_are_not_exposed(admin_client, member_client, factory, clock):
    login(admin_client, "admin@paralax.test", ADMIN_PW)
    page = agency_flow(admin_client)
    project_id = page.split("/")[2]
    with factory() as session:
        from paralax.db.models import ClientProject

        project = session.get_one(ClientProject, project_id)
        campaign = Campaign(
            name="Private audience", project_id=project_id, owner_user_id=project.owner_user_id
        )
        session.add(campaign)
        session.commit()
        campaign_id = campaign.id
    login(member_client, "member@paralax.test", MEMBER_PW)
    assert member_client.get(page).status_code == 404
    assert member_client.get(f"/campaigns/{campaign_id}/workspace").status_code == 404
    assert post(member_client, f"/projects/{project_id}/strategy", {"category": "x"}).status_code == 403
    login(admin_client, "admin@paralax.test", ADMIN_PW)
    assert admin_client.get(f"/campaigns/{campaign_id}/workspace?company_id=foreign").status_code == 404
    assert admin_client.get(f"/campaigns/{campaign_id}/workspace?message_id=foreign").status_code == 404
    assert admin_client.get(f"/campaigns/{campaign_id}/workspace?tab=unknown").status_code == 400


def test_failed_research_is_visible_in_owned_status_instead_of_fake_progress(admin_client, factory):
    from paralax.db.models import Job

    page = agency_flow(admin_client)
    project_id = page.split("/")[2]
    response = post(
        admin_client,
        page,
        {"category": "Automation", "geography": "Dubai", "countries": "AE", "request_key": "failed-job"},
        page=page,
    )
    with factory() as session:
        row = session.scalar(select(WorkflowOperation).where(WorkflowOperation.kind == "strategy"))
        job = session.scalar(select(Job).where(Job.idempotency_key == f"strategy:{row.id}"))
        job.status = "dead"
        session.commit()
        operation_id = row.id
    response = admin_client.get(response.headers["location"])
    assert "Research needs attention" in response.text
    status = admin_client.get(f"/projects/{project_id}/strategy/{operation_id}/status")
    assert status.json() == {"status": "queued", "job_status": "dead"}
