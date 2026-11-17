"""Rolling pipeline (owner, 17 Nov 2026): companies move on as soon as THEY are ready.

Reports start once an industry has enough finished peers (RB-027), then roll as more finish; each target-list
approval's contacts and drafts wait only for their own companies, not for another approval's."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import select

from paralax.core.clock import FrozenClock
from paralax.db.models import Approval, Campaign, CampaignCompany, Company, Industry, Job, Report
from paralax.orchestrator import pipeline as P
from paralax.orchestrator import queue

NOW = datetime(2026, 11, 16, 8, 0, tzinfo=UTC)  # a Monday
CLOCK = FrozenClock(NOW)


def _company(session, camp, industry, n: int, *, priority=1, approved=False) -> CampaignCompany:
    co = Company(name=f"Co {n}", country="AE")
    session.add(co)
    session.flush()
    cc = CampaignCompany(
        campaign_id=camp.id,
        company_id=co.id,
        industry_id=industry.id,
        status="mapped",
        priority=priority,
        in_approved_target_list=approved,
    )
    session.add(cc)
    session.flush()
    return cc


def _campaign(session):
    camp = Campaign(name="roll")
    session.add(camp)
    session.flush()
    ind = Industry(campaign_id=camp.id, name="car dealers")
    session.add(ind)
    session.flush()
    return camp, ind


def _busy(session, camp, cc, kind="agent.proxy_researcher") -> None:
    queue.enqueue(
        session,
        kind=kind,
        payload={},
        idempotency_key=f"{kind}:{cc.id}",
        campaign_id=camp.id,
        company_id=cc.company_id,
        clock=CLOCK,
    )


def _report(cc) -> Report:
    return Report(
        campaign_company_id=cc.id, version=1, data_as_of=NOW, headline="h", body_html="x", blob_key="k"
    )


def _ctx(session):
    return SimpleNamespace(session=session, clock=CLOCK)


def _report_jobs(session) -> list[Job]:
    return list(session.scalars(select(Job).where(Job.kind == "agent.report_builder")))


def test_reports_wait_below_the_minimum_peers(session) -> None:
    camp, ind = _campaign(session)
    done = [_company(session, camp, ind, i) for i in range(9)]
    _busy(session, camp, _company(session, camp, ind, 99))
    out = P._rolling_report(_ctx(session), camp.id, 0)  # noqa: SLF001
    assert out["waiting"] and out["finished"] == len(done) and not _report_jobs(session)


def test_reports_start_at_the_minimum_while_other_companies_are_still_researched(session) -> None:
    camp, ind = _campaign(session)
    for i in range(10):
        _company(session, camp, ind, i)
    _busy(session, camp, _company(session, camp, ind, 99))  # still being researched
    out = P._rolling_report(_ctx(session), camp.id, 0)  # noqa: SLF001
    assert out["report_builder"].startswith("queued") and out["new_reports"] == 10
    assert len(_report_jobs(session)) == 1


def test_no_second_report_run_while_one_is_open_and_no_rerun_for_reported_companies(session) -> None:
    camp, ind = _campaign(session)
    ccs = [_company(session, camp, ind, i) for i in range(10)]
    _busy(session, camp, _company(session, camp, ind, 99))
    P._rolling_report(_ctx(session), camp.id, 0)  # noqa: SLF001
    assert P._rolling_report(_ctx(session), camp.id, 0)["report_builder"] == "running"  # noqa: SLF001
    for j in _report_jobs(session):
        j.status = "succeeded"
    for cc in ccs:
        session.add(_report(cc))
    session.flush()
    out = P._rolling_report(_ctx(session), camp.id, 0)  # noqa: SLF001
    assert out.get("nothing_new") and len(_report_jobs(session)) == 1


def test_a_finished_company_after_the_first_release_gets_its_own_report(session) -> None:
    camp, ind = _campaign(session)
    for i in range(10):
        cc = _company(session, camp, ind, i)
        session.add(_report(cc))
    late = _company(session, camp, ind, 50)  # finished after the first release
    _busy(session, camp, _company(session, camp, ind, 99))
    session.flush()
    out = P._rolling_report(_ctx(session), camp.id, 0)  # noqa: SLF001
    assert out["new_reports"] == 1 and late.id


def test_an_open_enquiry_keeps_only_its_own_company_out_of_the_finished_set(session) -> None:
    from paralax.db.models import AccountPool, ResearchEnquiry, SendingAccount

    camp, ind = _campaign(session)
    ccs = [_company(session, camp, ind, i) for i in range(11)]
    pool = AccountPool(channel="whatsapp", name="p")
    session.add(pool)
    session.flush()
    acct = SendingAccount(pool_id=pool.id, channel="whatsapp", provider="fake", address="+971500000001")
    session.add(acct)
    session.flush()
    session.add(
        ResearchEnquiry(
            campaign_id=camp.id,
            campaign_company_id=ccs[0].id,
            company_id=ccs[0].company_id,
            sending_account_id=acct.id,
            status="open",
            extra={},
            window_ends_at=None,
        )
    )
    session.flush()
    finished = P._finished_company_ids(session, camp.id, NOW)  # noqa: SLF001
    assert {cc.id for cc in finished} == {cc.id for cc in ccs[1:]}


def test_each_approval_only_sees_its_own_companies(session) -> None:
    camp, ind = _campaign(session)
    a = _company(session, camp, ind, 1, approved=True)
    b = _company(session, camp, ind, 2, approved=True)
    ap = Approval(
        campaign_id=camp.id,
        kind="target_list",
        subject_type="campaign",
        subject_id=camp.id,
        status="approved",
        snapshot={"companies": [{"campaign_company_id": a.id}]},
    )
    session.add(ap)
    session.flush()
    assert [cc.id for cc in P._list_ccs(session, camp.id, ap.id)] == [a.id]  # noqa: SLF001
    assert {cc.id for cc in P._list_ccs(session, camp.id, None)} == {a.id, b.id}  # noqa: SLF001
    # a contact search still open for B does not hold back A's checks
    _busy(session, camp, b, kind="agent.contact_finder")
    horizon = NOW.replace(year=2027)
    assert P._due_jobs(session, camp.id, P.CONTACT_KINDS, horizon, {a.company_id}) == []  # noqa: SLF001
    assert len(P._due_jobs(session, camp.id, P.CONTACT_KINDS, horizon, {b.company_id})) == 1  # noqa: SLF001
