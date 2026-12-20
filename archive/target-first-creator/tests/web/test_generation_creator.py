from sqlalchemy import select

from paralax.db.models import CreationSession
from paralax.services.campaign_creator import generate_creation
from tests.web.helpers import post


def test_new_creator_manual_validation_review_and_workspace(admin_client, factory, clock):
    page = admin_client.get("/campaigns/new")
    assert page.status_code == 200
    assert "I don't have a website" in page.text
    assert "Generate my campaigns" in page.text
    response = post(
        admin_client,
        "/creator",
        {
            "mode": "manual",
            "business": "Inquiry assistant",
            "customer": "Clinic managers",
            "geography": "UAE",
        },
        page="/campaigns/new",
    )
    assert response.status_code == 303
    path = response.headers["location"]
    queued = admin_client.get(path)
    assert "Analysis is queued" in queued.text
    with factory() as session:
        row = session.scalar(select(CreationSession))
        generate_creation(session, row, clock=clock)
        row.draft = {
            **row.draft,
            "segments": [
                {
                    **row.draft["segments"][0],
                    "problem": "Clinic managers lose leads when manual follow-up is delayed",
                }
            ],
        }
        session.commit()
        revision = row.revision
    review = admin_client.get(path)
    assert review.status_code == 200
    assert "Audience hypotheses" in review.text
    response = post(
        admin_client,
        path + "/submit",
        {
            "revision": str(revision),
            "segments": "0",
            "goal_number": "10",
            "goal_metric": "meetings booked",
            "goal_date": "2027-01-01",
            "budget": "10",
            "channel": "email",
            "sender_name": "Ada",
        },
        page=path,
    )
    assert response.status_code == 303
    workspace = admin_client.get(response.headers["location"])
    assert workspace.status_code == 200
    assert "brief_pending" not in workspace.text
    assert "brief pending" in workspace.text
    assert "Cost per interested reply" in workspace.text


def test_other_user_cannot_read_or_mutate_saved_draft(admin_client, member_client, factory, users, clock):
    from paralax.services.campaign_creator import start_creation

    with factory() as session:
        row = start_creation(
            session,
            user=users["admin"],
            inputs={
                "mode": "manual",
                "business": "Assistant",
                "customer": "Clinics",
                "geography": "UAE",
            },
            clock=clock,
        )
        session.commit()
        draft_id = row.id
    assert member_client.get(f"/creator/{draft_id}").status_code == 404
    assert member_client.get(f"/creator/{draft_id}/status").status_code == 404
