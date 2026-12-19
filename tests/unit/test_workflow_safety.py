"""Behavioral checks for cross-campaign reuse, erased sources and durable paid intent."""

from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.web_fetch import Page
from paralax.adapters.impl._common import Meter
from paralax.adapters.impl.company_search_explee import ExpleeCompanySearch
from paralax.db.models import BudgetReservation, Campaign, CampaignCompany, SiteResource, WorkflowBudget
from paralax.orchestrator.errors import Permanent
from paralax.services.site_snapshots import canonical_url, erase_company_snapshots, snapshot_site
from paralax.services.snapshot_buffer import SnapshotBuffer
from tests.guardrails.builders import build_world


def test_other_campaign_reply_lock_blocks_first_touch(session, clock):
    w = build_world(session, clock, channel="email")
    second = Campaign(name="Another audience")
    session.add(second)
    session.flush()
    session.add(
        CampaignCompany(
            campaign_id=second.id,
            company_id=w.company.id,
            company_lock_at=clock.now(),
        )
    )
    report = w.run()
    assert not report.allowed
    assert "dnc:company_locked" in str(report)


def test_cached_source_read_does_not_fetch_and_erasure_prevents_reingestion(factory, clock):
    class Fetcher:
        calls = 0

        def fetch(self, url):
            self.calls += 1
            return Page(
                url=url, final_url=url, status=200, text="Public business info", fetched_at=clock.now()
            )

    fetcher = Fetcher()
    with factory() as session:
        snapshot_site(session, "example.com", clock=clock, fetcher=fetcher)
        session.commit()
    reader = SnapshotBuffer(factory, clock).wrap(fetcher)
    assert reader.fetch("example.com").text == "Public business info"
    assert fetcher.calls == 1
    with factory() as session:
        resource = session.get(SiteResource, "https://example.com/")
        resource.erased_at = clock.now()
        session.commit()
    with pytest.raises(Permanent, match="erased"):
        reader.fetch("example.com")
    assert fetcher.calls == 1


def test_erasure_clears_snapshot_contents(session, clock):
    w = build_world(session, clock, channel="email")

    class Fetcher:
        def fetch(self, url):
            return Page(url=url, final_url=url, status=200, text="Contact Jane", fetched_at=clock.now())

    rows = snapshot_site(session, "example.com", clock=clock, fetcher=Fetcher(), company_id=w.company.id)
    erase_company_snapshots(session, w.company.id, clock=clock)
    assert rows[0].text == "" and rows[0].html == ""
    assert snapshot_site(session, "example.com", clock=clock, fetcher=Fetcher()) == []


def test_query_variants_do_not_alias_in_evidence_cache():
    assert canonical_url("example.com/?page=1") != canonical_url("example.com/?page=2")


def test_paid_call_intent_survives_agent_rollback_and_cannot_repeat(factory, engine, clock):
    if engine.dialect.name != "postgresql":
        pytest.skip("Independent paid intent requires production Postgres transactions")
    with factory() as session:
        session.add(WorkflowBudget(scope="campaign:test", limit_usd=Decimal("1")))
        session.commit()
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json={"companies": [], "meta": {"credits_charged": 0.5}})

    with factory() as session:
        adapter = ExpleeCompanySearch(
            "fixture-key",
            transport=httpx.MockTransport(handle),
            meter=Meter(session=session, clock=clock),
            budget_scopes=["campaign:test"],
        )
        try:
            adapter.search("clinics", limit=2)
            session.rollback()
            with pytest.raises(Permanent, match="already attempted"):
                adapter.search("clinics", limit=2)
        finally:
            adapter.close()
    assert len(calls) == 1
    with factory() as session:
        row = session.scalar(select(BudgetReservation))
        assert row.status == "settled"
        assert row.actual_usd == Decimal("0.005")
        assert session.get(WorkflowBudget, "campaign:test").committed_usd == Decimal("0.005")


def test_concurrent_paid_reservations_cannot_exceed_cap(factory, engine):
    if engine.dialect.name != "postgresql":
        pytest.skip("Production row-lock concurrency requires Postgres")
    from concurrent.futures import ThreadPoolExecutor

    from paralax.services.workflow_budget import reserve

    with factory() as session:
        session.add(WorkflowBudget(scope="concurrency", limit_usd=Decimal("0.02")))
        session.commit()

    def attempt(index):
        with factory() as session:
            try:
                reserve(session, request_key=f"request:{index}", scopes=["concurrency"], ceiling="0.01")
                session.commit()
                return True
            except Permanent:
                session.rollback()
                return False

    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(attempt, range(4)))
    assert sum(results) == 2
    with factory() as session:
        assert session.get(WorkflowBudget, "concurrency").committed_usd == Decimal("0.02")


def test_retention_archives_old_raw_pages_but_dry_run_keeps_them(session, clock):
    from datetime import timedelta

    from paralax.services.retention import run_retention

    class Fetcher:
        def fetch(self, url):
            return Page(
                url=url, final_url=url, status=200, text="Public team contact", fetched_at=clock.now()
            )

    page = snapshot_site(session, "example.com", clock=clock, fetcher=Fetcher())[0]
    page.fetched_at = clock.now() - timedelta(days=210)
    original_id = page.id
    run_retention(session, clock=clock, months=6, dry_run=True)
    assert page.text == "Public team contact"
    run_retention(session, clock=clock, months=6)
    assert page.id == original_id and page.text == "" and page.status == "archived"


def test_semantic_search_excludes_archived_empty_embeddings(session, clock):
    from paralax.db.models import CompanyEmbedding
    from paralax.services.company_search_index import MODEL, similar_companies

    w = build_world(session, clock, channel="email")
    session.add(
        CompanyEmbedding(
            company_id=w.company.id,
            model=MODEL,
            content_hash="archived",
            embedding=[],
            fetched_at=clock.now(),
        )
    )
    session.flush()

    class LLM:
        def embed_texts(self, texts, *, model):
            return [[1.0, 0.0]]

    assert similar_companies(session, "car dealers", llm=LLM(), clock=clock) == []


def test_credit_exhaustion_pauses_new_paid_queries_and_survives_rollback(factory, engine, clock):
    if engine.dialect.name != "postgresql":
        pytest.skip("Durable provider pause uses production Postgres transactions")
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.db.models import Alert

    with factory() as session:
        session.add(WorkflowBudget(scope="credit-test", limit_usd=Decimal("1")))
        session.commit()
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(402)

    with factory() as session:
        adapter = ExpleeCompanySearch(
            "fixture-key",
            transport=httpx.MockTransport(handle),
            meter=Meter(session=session, clock=clock),
            budget_scopes=["credit-test"],
        )
        try:
            with pytest.raises(Permanent, match="out of credits"):
                adapter.search("clinics", limit=2)
            session.rollback()
            with pytest.raises(AdapterNotConfigured, match="paused"):
                adapter.search("hotels", limit=2)
        finally:
            adapter.close()
    assert len(calls) == 1
    with factory() as session:
        alert = session.scalar(select(Alert).where(Alert.dedupe_key == "explee:credits_exhausted"))
        assert alert is not None and alert.resolved_at is None
        assert session.scalar(select(BudgetReservation)).status == "in_flight"
