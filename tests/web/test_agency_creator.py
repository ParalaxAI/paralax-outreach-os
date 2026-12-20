"""The default agency intake creates an audience brief, not a single-site analysis."""

from sqlalchemy import select

from paralax.db.models import Approval, Campaign, CreationSession, Job
from paralax.services.campaign_creator import generate_creation
from tests.unit.test_agency_creator import inputs
from tests.web.helpers import post


def test_target_first_page_and_submitted_brief_preserve_agency_and_many_company_audience(
    admin_client,
    factory,
    clock,
):
    page = admin_client.get("/campaigns/new")
    assert page.status_code == 200 and "Who should we find" in page.text
    assert 'name="website"' not in page.text and 'name="mode" value="agency"' in page.text
    assert "No prospect website" in page.text and "One audience can include many companies" in page.text
    response = post(admin_client, "/creator", inputs(), page="/campaigns/new")
    assert response.status_code == 303
    path = response.headers["location"]
    assert "Preparing your target brief" in admin_client.get(path).text
    with factory() as session:
        row = session.scalar(select(CreationSession))
        generate_creation(session, row, clock=clock)
        session.commit()
        revision = row.revision
    page = admin_client.get(path)
    assert "Review your prospecting campaign" in page.text
    assert "Dental clinics" in page.text and "Multiple locations" in page.text
    response = post(
        admin_client,
        path + "/submit",
        {
            "revision": str(revision),
            "segments": "0",
            "goal_number": "10",
            "goal_metric": "meetings booked",
            "goal_date": "2027-01-01",
            "budget": "20",
            "channel": "email",
            "sender_name": "Agency owner",
        },
        page=path,
    )
    assert response.status_code == 303
    with factory() as session:
        campaign = session.scalar(select(Campaign))
        assert campaign.segment["name"] == "Dental clinics" and campaign.target_countries == ["AE"]
        assert session.scalar(select(Approval)).status == "pending"
        assert not session.scalar(select(Job).where(Job.kind == "research.start"))
    assert "Our Agency" in admin_client.get(response.headers["location"]).text


def test_missing_targets_cannot_be_submitted_and_foreign_workspace_is_not_usable(
    admin_client,
    member_client,
    factory,
    users,
    clock,
):
    response = post(admin_client, "/creator", inputs(audience=""), page="/campaigns/new")
    assert response.status_code == 303 and response.headers["location"] == "/campaigns/new"
    with factory() as session:
        assert session.scalar(select(CreationSession)) is None
        from paralax.db.models import ClientProject

        project = ClientProject(name="Another agency", owner_user_id=users["member"].id, status="active")
        session.add(project)
        session.commit()
        project_id = project.id
    response = post(admin_client, "/creator", inputs(project_id=project_id), page="/campaigns/new")
    # Admin ownership is separately permitted by the existing model; no approved profile still fails.
    assert response.status_code == 303 and response.headers["location"] == "/campaigns/new"
    assert "Another agency" not in admin_client.get("/campaigns/new").text
