"""Official endpoint shapes and paid-intent durability, without real API credentials."""

from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from paralax.adapters.impl._common import Meter
from paralax.adapters.impl.explee_workflow import ExpleeWorkflow
from paralax.db.models import BudgetReservation, WorkflowBudget
from paralax.orchestrator.errors import Permanent

CONTACT = {"first_name": "Jane", "last_name": "Smith", "company_domain": "clinic.example"}


def test_natural_language_parser_does_not_run_a_search_or_enrichment():
    calls = []

    def handle(request):
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "success": True,
                "focus": "people",
                "companies_filters": {"geo_include": ["AE"]},
                "people_filters": {"job_titles": ["Director"]},
            },
        )

    adapter = ExpleeWorkflow("fixture-key", transport=httpx.MockTransport(handle))
    try:
        result = adapter.parse_filters("Clinic directors in UAE")
        assert result["people_filters"]["job_titles"] == ["Director"]
        assert calls == ["/public/api/v1/search/nl-to-filters"]
        with pytest.raises(Permanent, match="Only documented"):
            adapter._request("POST", "/autogtm/campaigns/start", {})
        assert len(calls) == 1
    finally:
        adapter.close()


def test_async_batch_contract_and_read_only_poll():
    calls = []

    def handle(request):
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": "task_123"})
        return httpx.Response(
            200,
            json={
                "contacts": [{**CONTACT, "email": "jane@clinic.example"}],
                "meta": {"status": "completed", "credits_charged": 1.5},
            },
        )

    adapter = ExpleeWorkflow("fixture-key", transport=httpx.MockTransport(handle))
    try:
        task = adapter.submit_batch([CONTACT], preset="basic", intent_key="fixture")
        result = adapter.poll_batch(task, intent_key="fixture")
        assert result["contacts"][0]["email"] == "jane@clinic.example"
        assert calls == [
            ("POST", "/public/api/v1/enrich/email/batch"),
            ("GET", "/public/api/v1/enrich/email/batch/task_123"),
        ]
    finally:
        adapter.close()


def test_paid_async_reference_survives_rollback_and_changed_payload_cannot_reuse_it(factory, engine, clock):
    if engine.dialect.name != "postgresql":
        pytest.skip("Independent paid transactions require Postgres")
    with factory() as session:
        session.add(WorkflowBudget(scope="batch-cap", limit_usd=Decimal("1")))
        session.commit()
    calls = []

    def handle(request):
        calls.append(request.method)
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": "saved_task"})
        return httpx.Response(
            200, json={"contacts": [], "meta": {"status": "completed", "credits_charged": 0}}
        )

    with factory() as session:
        adapter = ExpleeWorkflow(
            "fixture-key",
            transport=httpx.MockTransport(handle),
            meter=Meter(session=session, clock=clock),
            budget_scopes=["batch-cap"],
        )
        try:
            task = adapter.submit_batch([CONTACT], preset="basic", intent_key="stable-intent")
            session.rollback()
            assert adapter.submit_batch([CONTACT], preset="basic", intent_key="stable-intent") == task
            assert calls == ["POST"]
            with pytest.raises(Permanent, match="different payload"):
                adapter.submit_batch(
                    [{**CONTACT, "last_name": "Other"}], preset="basic", intent_key="stable-intent"
                )
            adapter.poll_batch(task, intent_key="stable-intent")
        finally:
            adapter.close()
    with factory() as session:
        assert session.scalar(select(BudgetReservation)).status == "settled"
        assert session.get(WorkflowBudget, "batch-cap").committed_usd == 0


def test_ambiguous_paid_post_is_not_retried(factory, engine, clock):
    if engine.dialect.name != "postgresql":
        pytest.skip("Independent paid transactions require Postgres")
    with factory() as session:
        session.add(WorkflowBudget(scope="uncertain-cap", limit_usd=Decimal("1")))
        session.commit()
    calls = []

    def handle(request):
        calls.append(request)
        raise httpx.ReadTimeout("fixture transport interrupted")

    with factory() as session:
        adapter = ExpleeWorkflow(
            "fixture-key",
            transport=httpx.MockTransport(handle),
            meter=Meter(session=session, clock=clock),
            budget_scopes=["uncertain-cap"],
        )
        try:
            with pytest.raises(Permanent, match="uncertain"):
                adapter.submit_batch([CONTACT], preset="basic", intent_key="unknown")
            session.rollback()
            with pytest.raises(Permanent, match="unknown"):
                adapter.submit_batch([CONTACT], preset="basic", intent_key="unknown")
        finally:
            adapter.close()
    assert len(calls) == 1


def test_explicit_fake_requires_fixtures_and_is_never_an_implicit_binding():
    from paralax.adapters import registry
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.impl.workflow_fake import FakeWorkflow

    for capability in ("search_parser", "people_enrichment"):
        assert registry.candidates(capability) == []
    with pytest.raises(AdapterNotConfigured, match="fixture missing"):
        FakeWorkflow({}).parse_filters("clinics")
    fake = FakeWorkflow({"people": [{"id": i} for i in range(4)]})
    assert fake.search_people({}, page=2, limit=2, intent_key="test") == {"people": [{"id": 2}, {"id": 3}]}
