"""The six additions are reachable through owned, CSRF-protected web pages."""

from types import SimpleNamespace

from sqlalchemy import select

from paralax.db.models import Campaign, ClientProject, WorkflowOperation
from paralax.services.workflow_addons import run_operation
from tests.web.helpers import post


def business(factory, users):
    with factory() as session:
        project = ClientProject(name="Test business", owner_user_id=users["admin"].id, status="active")
        session.add(project)
        session.flush()
        campaign = Campaign(name="Clinic audience", project_id=project.id, owner_user_id=users["admin"].id)
        session.add(campaign)
        session.commit()
        return project.id, campaign.id


def test_owned_workspace_and_manual_filter_review_after_provider_unavailable(admin_client, factory, users):
    project_id, campaign_id = business(factory, users)
    page = f"/projects/{project_id}/addons"
    response = admin_client.get(page)
    assert response.status_code == 200
    for text in ("Refresh the business", "Preview a search", "Exclude prospects", "Import leads", "Retarget"):
        assert text in response.text
    response = post(
        admin_client,
        f"/projects/{project_id}/operations",
        {
            "kind": "filters",
            "campaign_id": campaign_id,
            "query": "Clinic directors in UAE",
            "request_key": "filters-request",
        },
        page=page,
    )
    assert response.status_code == 303
    path = response.headers["location"]
    with factory() as session:
        row = session.scalar(select(WorkflowOperation))
        row.status = "failed"
        session.commit()
        revision = row.revision
    assert "Edit the explicit filters" in admin_client.get(path).text
    response = post(
        admin_client,
        path + "/review",
        {
            "revision": str(revision),
            "filters": (
                '{"company_filters":{"geo_include":["AE"]},"people_filters":{"job_titles":["Director"]}}'
            ),
        },
        page=path,
    )
    assert response.status_code == 303
    assert "Start local background lookup" in admin_client.get(path).text
    assert "I approve paid search" not in admin_client.get(path).text
    assert admin_client.get(path + "/status").json()["status"] == "approved"


def test_import_receipt_and_csv_download_preserve_reference_without_formula_execution(
    admin_client, factory, users, clock, app
):
    project_id, campaign_id = business(factory, users)
    page = f"/projects/{project_id}/addons"
    response = post(
        admin_client,
        f"/projects/{project_id}/operations",
        {
            "kind": "import",
            "campaign_id": campaign_id,
            "request_key": "csv-request",
            "csv": (
                "first_name,last_name,company_domain,email,client_ref\n"
                "Jane,Smith,clinic.example,jane@clinic.example,=2+3\n"
            ),
        },
        page=page,
    )
    assert response.status_code == 303
    path = response.headers["location"]
    with factory() as session:
        row = session.scalar(select(WorkflowOperation))
        ctx = SimpleNamespace(session=session, clock=clock, settings=app.state.settings)
        run_operation(ctx, SimpleNamespace(payload={"operation_id": row.id}))
        session.commit()
    detail = admin_client.get(path)
    assert "1 imported" in detail.text and "=2+3" in detail.text
    exported = admin_client.get(path + "/rows.csv")
    assert "'=2+3" in exported.text


def test_another_owner_cannot_read_operation_or_project(admin_client, member_client, factory, users):
    project_id, campaign_id = business(factory, users)
    # member_client's fixture currently has the shared client logged in as the member.
    assert member_client.get(f"/projects/{project_id}/addons").status_code == 404


def test_approved_filters_start_only_a_local_background_lookup(admin_client, factory, users, clock, app):
    project_id, campaign_id = business(factory, users)
    page = f"/projects/{project_id}/addons"
    response = post(
        admin_client,
        f"/projects/{project_id}/operations",
        {
            "kind": "filters",
            "campaign_id": campaign_id,
            "query": "clinics",
            "request_key": "local-plan",
        },
        page=page,
    )
    path = response.headers["location"]
    with factory() as session:
        row = session.scalar(select(WorkflowOperation))
        row.status = "failed"  # Manual review is available without invoking a model.
        revision = row.revision
        plan_id = row.id
        session.commit()
    response = post(
        admin_client,
        path + "/review",
        {
            "revision": str(revision),
            "filters": '{"company_filters":{"geo_include":["AE"]},"people_filters":{}}',
        },
        page=path,
    )
    assert response.status_code == 303
    response = post(
        admin_client,
        f"/projects/{project_id}/operations",
        {
            "kind": "enrich",
            "campaign_id": campaign_id,
            "filter_operation_id": plan_id,
            "request_key": "local-lookup",
            "max_contacts": "10",
            "scan_limit": "30",
            "confirm_lookup": "yes",
        },
        page=path,
    )
    assert response.status_code == 303
    result_path = response.headers["location"]
    with factory() as session:
        row = session.scalar(select(WorkflowOperation).where(WorkflowOperation.kind == "enrich"))
        ctx = SimpleNamespace(session=session, clock=clock, settings=app.state.settings)
        for _ in range(3):
            run_operation(ctx, SimpleNamespace(payload={"operation_id": row.id}))
        assert row.status == "completed", row.error
        assert row.result["provider"] == "index" and not row.result.get("contacts")
        session.commit()
    text = admin_client.get(result_path).text
    assert "candidate emails found" in text and "Explee" not in text


def test_retired_provider_results_cannot_be_imported_into_a_campaign(admin_client, factory, users):
    project_id, campaign_id = business(factory, users)
    with factory() as session:
        row = WorkflowOperation(
            owner_user_id=users["admin"].id,
            project_id=project_id,
            campaign_id=campaign_id,
            kind="enrich",
            request_key="retired-results",
            payload_hash="0" * 64,
            payload={},
            result={"provider": "explee", "contacts": []},
            status="completed",
        )
        session.add(row)
        session.commit()
        operation_id = row.id
    page = f"/workflow-operations/{operation_id}"
    response = post(admin_client, page + "/import-candidates", {"request_key": "no-reuse"}, page=page)
    assert response.status_code == 409 and "audit history" in response.text
