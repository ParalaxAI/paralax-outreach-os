"""Proxy Researcher hand-off (14 Nov 2026): a company is scored and reported only once its mystery-shop
enquiry has an answer; a deferred start is retried; research runs the most valuable companies first; a
rating the company's own site publishes is used when it has no Google place id; a status report shows what
is thin."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from paralax.agents.proxy_researcher.website import site_rating
from paralax.core.clock import FrozenClock
from paralax.db.models import (
    AccountPool,
    Campaign,
    CampaignCompany,
    Company,
    Finding,
    Job,
    ResearchEnquiry,
    SendingAccount,
)
from paralax.orchestrator import pipeline as P
from paralax.services.research_plans import research_order, research_value
from paralax.services.research_status import research_status

NOW = datetime(2026, 11, 16, 8, 0, tzinfo=UTC)  # a Monday


def _world(session, *, status: str = "mapped", **company_kw):
    camp = Campaign(name="t")
    session.add(camp)
    session.flush()
    co = Company(name="Dune Line Motors", country="AE", **company_kw)
    session.add(co)
    session.flush()
    cc = CampaignCompany(campaign_id=camp.id, company_id=co.id, status=status)
    session.add(cc)
    session.flush()
    return camp, co, cc


def _account(session) -> SendingAccount:
    pool = session.scalars(select(AccountPool)).first()
    if pool is None:
        pool = AccountPool(channel="whatsapp", name="mystery")
        session.add(pool)
        session.flush()
    acct = session.scalars(select(SendingAccount)).first()
    if acct is None:
        acct = SendingAccount(
            pool_id=pool.id,
            channel="whatsapp",
            provider="fake",
            address="+971500000000",
            current_daily_volume=5,
        )
        session.add(acct)
        session.flush()
    return acct


def _enquiry(session, camp, co, cc, *, status="open", extra=None, window_end=None) -> ResearchEnquiry:
    e = ResearchEnquiry(
        campaign_id=camp.id,
        campaign_company_id=cc.id,
        company_id=co.id,
        sending_account_id=_account(session).id,
        status=status,
        extra=extra or {},
        window_ends_at=window_end,
    )
    session.add(e)
    session.flush()
    return e


# ---------------------------------------------------------------------------- the enquiry decides the timing


def test_a_company_with_no_enquiry_is_ready_to_be_scored(session) -> None:
    _, _, cc = _world(session)
    assert P._enquiry_state(session, cc, {}) == "ready"  # noqa: SLF001


def test_a_company_with_an_open_enquiry_waits(session) -> None:
    camp, co, cc = _world(session)
    _enquiry(session, camp, co, cc)
    assert P._enquiry_state(session, cc, {}) == "waiting_for_enquiry"  # noqa: SLF001


def test_a_finished_enquiry_is_ready(session) -> None:
    camp, co, cc = _world(session)
    _enquiry(session, camp, co, cc, status="closed", extra={"finalized_at": NOW.isoformat()})
    assert P._enquiry_state(session, cc, {}) == "ready"  # noqa: SLF001


def test_a_start_deferred_to_later_is_retried_but_a_hold_is_not(session) -> None:
    _, _, cc = _world(session)
    deferred = {"status": "deferred", "next_at": NOW.isoformat()}
    later = {"internal": {"methods": {"whatsapp_enquiry": deferred}}}
    held = {"internal": {"methods": {"whatsapp_enquiry": {"status": "deferred", "next_at": None}}}}
    assert P._enquiry_state(session, cc, later) == "retry_later"  # noqa: SLF001
    # a hold with no time (testing mode, say) has nothing to wait for
    assert P._enquiry_state(session, cc, held) == "ready"  # noqa: SLF001


def test_open_enquiries_count_only_unanswered_ones_inside_their_grace(session) -> None:
    camp, co, cc = _world(session)
    other_co = Company(name="Other", country="AE")
    session.add(other_co)
    session.flush()
    other_cc = CampaignCompany(campaign_id=camp.id, company_id=other_co.id, status="mapped")
    session.add(other_cc)
    session.flush()
    _enquiry(session, camp, co, cc, window_end=NOW + timedelta(days=3))  # waiting
    _enquiry(session, camp, other_co, other_cc, window_end=NOW - timedelta(days=5))  # long overdue: ignored
    assert P.open_enquiries(session, camp.id, NOW) == 1


def test_a_finished_enquiry_queues_the_qualifier_and_a_report_check(session) -> None:
    camp, co, cc = _world(session)
    e = _enquiry(session, camp, co, cc)
    P.enquiry_finished(session, e, FrozenClock(NOW))
    session.flush()
    jobs = session.scalars(select(Job.kind)).all()
    assert "agent.qualifier" in jobs and "pipeline.research_check" in jobs


def test_an_imported_company_is_not_sent_to_the_qualifier(session) -> None:
    camp, co, cc = _world(session, status="imported")
    e = _enquiry(session, camp, co, cc)
    P.enquiry_finished(session, e, FrozenClock(NOW))
    session.flush()
    jobs = session.scalars(select(Job.kind)).all()
    assert "agent.qualifier" not in jobs and "pipeline.research_check" in jobs


# ---------------------------------------------------------------------------- order by value


def test_bigger_reachable_companies_are_researched_first(session) -> None:
    camp = Campaign(name="t")
    session.add(camp)
    session.flush()
    specs = {
        "Tiny": dict(size_signals={}, website=None, phones=[]),
        "Big": dict(
            size_signals={"signals": [{"kind": "listings", "value": 300}]},
            website="https://big.ae",
            phones=["+9715"],
        ),
        "Mid": dict(
            size_signals={"signals": [{"kind": "listings", "value": 40}]}, website="https://mid.ae", phones=[]
        ),
    }
    ccs = []
    for name, kw in specs.items():
        co = Company(name=name, country="AE", **kw)
        session.add(co)
        session.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=co.id, status="mapped")
        session.add(cc)
        session.flush()
        ccs.append(cc)
    ordered = research_order(session, ccs)
    names = [session.get(Company, cc.company_id).name for cc, _ in ordered]
    assert names == ["Big", "Mid", "Tiny"]
    assert [p for _, p in ordered] == [90, 91, 92]  # lower runs first, all ahead of default-priority jobs
    assert research_value(session.get(Company, ccs[1].company_id)) > research_value(
        session.get(Company, ccs[0].company_id)
    )


# ---------------------------------------------------------------------------- a rating the site publishes


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (
            '<script type="application/ld+json">{"@type":"AutoDealer","aggregateRating":'
            '{"ratingValue":"4.6","reviewCount":"212"}}</script>',
            (4.6, 212),
        ),
        (
            '<script type="application/ld+json">{"@graph":[{"@type":"WebSite"},{"@type":"Store",'
            '"aggregateRating":{"ratingValue":4.2,"ratingCount":31}}]}</script>',
            (4.2, 31),
        ),
        ('<script type="application/ld+json">{not json</script>', None),
        (
            '<script type="application/ld+json">'
            '{"aggregateRating":{"ratingValue":4.5,"reviewCount":0}}</script>',
            None,
        ),
        (
            '<script type="application/ld+json">'
            '{"aggregateRating":{"ratingValue":9,"reviewCount":5}}</script>',
            None,
        ),
        ("<p>no structured data</p>", None),
    ],
)
def test_site_rating_reads_only_what_the_page_states(html: str, expected) -> None:
    assert site_rating(html) == expected


# ---------------------------------------------------------------------------- the status report


def test_status_report_flags_companies_with_nothing_measured_and_those_waiting(session) -> None:
    camp, co, cc = _world(session)
    # a second company: a measured finding, researched
    co2 = Company(name="Measured Motors", country="AE")
    session.add(co2)
    session.flush()
    cc2 = CampaignCompany(campaign_id=camp.id, company_id=co2.id, status="mapped")
    session.add(cc2)
    session.flush()
    session.add(
        Finding(
            campaign_id=camp.id,
            company_id=co2.id,
            kind="measured",
            method="website_check",
            metric_key="contact_form",
            text="x",
            observed_at=NOW,
        )
    )
    for c, key in ((cc, "a"), (cc2, "b")):
        session.add(
            Job(
                kind="agent.proxy_researcher",
                status="succeeded",
                campaign_id=camp.id,
                idempotency_key=f"k{key}",
                payload={"input": {"campaign_company_id": c.id}},
                result={
                    "output": {
                        "methods": {
                            "run": ["website_check"],
                            "skipped": [{"method": "google_reviews", "reason": "no place id"}],
                        }
                    }
                },
                run_after=NOW,
                finished_at=NOW,
            )
        )
    session.flush()
    rows = {r["company"]: r for r in research_status(session, camp.id)}
    assert rows["Dune Line Motors"]["flag"] == "nothing_measured"
    assert rows["Measured Motors"]["flag"] == "" and rows["Measured Motors"]["measured"] == 1
    assert rows["Measured Motors"]["methods_skipped"] == ["google_reviews: no place id"]
    _enquiry(session, camp, co, cc)
    rows = {r["company"]: r for r in research_status(session, camp.id)}
    assert rows["Dune Line Motors"]["flag"] == "waiting_for_enquiry"
    assert rows["Dune Line Motors"]["enquiry"] == "waiting for a reply"


def test_a_deferred_start_is_retried_at_the_next_allowed_time_and_not_forever(session) -> None:
    from types import SimpleNamespace

    camp, _, cc = _world(session)
    when = NOW + timedelta(days=1)
    deferred = {"status": "deferred", "next_at": when.isoformat()}
    output = {"internal": {"methods": {"whatsapp_enquiry": deferred}}}
    jctx = SimpleNamespace(session=session, clock=FrozenClock(NOW))

    first = SimpleNamespace(campaign_id=camp.id, payload={"input": {"campaign_company_id": cc.id}})
    assert P._retry_enquiry(jctx, first, cc, output) == "retry_later"  # noqa: SLF001
    session.flush()
    job = session.scalars(select(Job).where(Job.kind == "agent.proxy_researcher")).one()
    assert job.run_after.replace(tzinfo=UTC) == when
    assert job.payload["input"] == {"campaign_company_id": cc.id, "enquiry_retry": 1}

    # the same retry is not queued twice
    P._retry_enquiry(jctx, first, cc, output)  # noqa: SLF001
    session.flush()
    assert len(session.scalars(select(Job).where(Job.kind == "agent.proxy_researcher")).all()) == 1

    # after the last allowed retry the company is scored on what it has
    last = SimpleNamespace(
        campaign_id=camp.id,
        payload={"input": {"campaign_company_id": cc.id, "enquiry_retry": P.MAX_ENQUIRY_RETRIES}},
    )
    assert P._retry_enquiry(jctx, last, cc, output) == "ready"  # noqa: SLF001
