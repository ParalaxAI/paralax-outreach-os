"""Inspiration-only runtime: no vendor registration, credential, HTTP call or cross-project reads."""

import importlib
from types import SimpleNamespace

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

from paralax.adapters import registry
from paralax.adapters.impl._common import AdapterNotConfigured, AdapterSettings
from paralax.adapters.impl.workflow_native import LocalPeopleLookup, NativeFilterParser
from paralax.db.models import (
    AdapterBinding,
    Campaign,
    CampaignCompany,
    ClientProject,
    Company,
    ContactPoint,
    Lead,
    Person,
    User,
    WorkflowOperation,
)
from paralax.services.workflow_filters import WorkflowFilters


def workspace(session, label):
    user = User(name=label, email=f"{label}@example.test", password_hash="not-a-real-password", role="admin")  # noqa: S106
    session.add(user)
    session.flush()
    project = ClientProject(name=label, owner_user_id=user.id)
    session.add(project)
    session.flush()
    campaign = Campaign(name=label, project_id=project.id, owner_user_id=user.id, target_countries=["AE"])
    session.add(campaign)
    session.flush()
    return user, project, campaign


def person(session, campaign, domain, email):
    company = Company(name="Clinic", normalized_domain=domain, country="AE")
    session.add(company)
    session.flush()
    row = Person(company_id=company.id, full_name="Jane Smith", title="Director")
    cc = CampaignCompany(campaign_id=campaign.id, company_id=company.id)
    session.add_all([row, cc])
    session.flush()
    session.add(Lead(campaign_id=campaign.id, person_id=row.id, campaign_company_id=cc.id))
    session.add(
        ContactPoint(
            person_id=row.id,
            company_id=company.id,
            channel="email",
            value_normalized=email,
            verification="unverified",
        )
    )
    session.flush()


def test_retired_provider_cannot_be_selected_and_key_is_not_a_runtime_setting(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("No provider HTTP request is permitted")

    monkeypatch.setattr(httpx.Client, "request", forbidden)
    for capability in ("company_search", "contact_vendor", "search_parser", "people_enrichment"):
        assert "explee" not in registry.implementations(capability)
        with pytest.raises(AdapterNotConfigured):
            registry.get_adapter(capability, "explee")
    assert "explee_api_key" not in AdapterSettings.model_fields


def test_native_parser_uses_our_model_contract_without_search_or_provider_calls():
    class Model:
        def complete_json(self, task, **kwargs):
            assert task == "workflow_filter_preview"
            assert kwargs["schema"] is WorkflowFilters
            return WorkflowFilters(
                company_filters={"definition": "clinics", "geo_include": ["AE"]},
                people_filters={"job_titles": ["Director"]},
            )

    value = NativeFilterParser(Model()).parse_filters("Clinic directors in UAE")
    assert value["company_filters"]["geo_include"] == ["AE"]
    assert value["people_filters"]["job_titles"] == ["Director"]


def test_local_lookup_and_receipt_are_business_scoped_and_zero_cost(session, clock, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Local lookup must not call HTTP")

    monkeypatch.setattr(httpx.Client, "request", forbidden)
    user, project, campaign = workspace(session, "ours")
    _, _, other = workspace(session, "other")
    person(session, campaign, "ours.example", "jane@ours.example")
    person(session, other, "other.example", "jane@other.example")
    adapter = LocalPeopleLookup(
        SimpleNamespace(
            session=session,
            campaign_id=campaign.id,
            clock=clock,
            job_id=None,
            capability="people_enrichment",
            implementation="index",
        )
    )
    filters = {
        "company_filters": {"definition": "Clinic", "geo_include": ["AE"]},
        "people_filters": {"job_titles": ["Director"]},
    }
    response = adapter.search_people(filters, page=1, limit=10, intent_key="search")
    assert [p["company_domain"] for p in response["people"]] == ["ours.example"]
    contacts = [{k: response["people"][0][k] for k in ("first_name", "last_name", "company_domain")}]
    task = adapter.submit_batch(contacts, preset="basic", intent_key="batch")
    session.add(
        WorkflowOperation(
            owner_user_id=user.id,
            project_id=project.id,
            campaign_id=campaign.id,
            kind="enrich",
            request_key="local",
            payload_hash="0" * 64,
            payload={},
            status="polling",
            result={"pending": {"task_id": task, "intent_key": "batch", "contacts": contacts}},
        )
    )
    session.flush()
    result = adapter.poll_batch(task, intent_key="batch")
    assert result["meta"] == {"status": "completed", "cost_usd": 0}
    assert [r["email"] for r in result["contacts"]] == ["jane@ours.example"]
    with pytest.raises(ValueError, match="receipt"):
        adapter.poll_batch(task, intent_key="different")


def test_upgrade_deactivates_old_bindings_and_preserves_unresolved_receipts(session):
    user, project, campaign = workspace(session, "migration")
    old = AdapterBinding(capability="company_search", implementation="explee", active=True)
    current = AdapterBinding(capability="places", implementation="osm", active=True)
    session.add_all([old, current])
    rows = []
    for index, result in enumerate([{}, {"provider": "explee", "pending": {"task_id": "old-receipt"}}]):
        row = WorkflowOperation(
            owner_user_id=user.id,
            project_id=project.id,
            campaign_id=campaign.id,
            kind="enrich",
            request_key=f"old:{index}",
            payload_hash="0" * 64,
            payload={},
            result=result,
            status="queued",
            revision=1,
        )
        session.add(row)
        rows.append(row)
    session.flush()
    migration = importlib.import_module(
        "paralax.db.migrations.versions.20261219_a2b194c63d90_retire_external_inspiration_provider"
    )
    with Operations.context(MigrationContext.configure(session.connection())):
        migration.upgrade()
    session.expire_all()
    assert not old.active and current.active
    assert rows[0].status == "cancelled" and rows[1].status == "reconciliation"
    assert rows[1].result["pending"]["task_id"] == "old-receipt"
    assert rows[0].revision == rows[1].revision == 2
    assert len(list(session.scalars(select(AdapterBinding)))) == 2
