"""Analytics page lead insights: priority by industry, exclusion reasons, reply rates, response speed,
stage by stage, cost and agent work (services.analytics_insights)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from paralax.db.models import (
    AdapterCall,
    Campaign,
    CampaignCompany,
    Company,
    Event,
    Finding,
    Industry,
    Job,
    Lead,
    Message,
    Person,
)
from paralax.services import analytics, analytics_insights


def _world(factory, clock) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """Campaign A: 6 companies (P1, P2 car dealers; P3, excluded, not scored clinics; one excluded with no
    industry) and 6 people. Campaign B: one unscored company and one paid call."""
    now = clock.now()
    t0 = now - timedelta(days=2)
    with factory() as s:
        a, b = Campaign(name="Dealers A"), Campaign(name="Clinics B")
        s.add_all([a, b])
        s.flush()
        cars, clinics = (
            Industry(campaign_id=a.id, name="Car dealers"),
            Industry(campaign_id=a.id, name="Clinics"),
        )
        s.add_all([cars, clinics])
        s.flush()
        cos = [Company(name=f"Co {i}", country="AE") for i in range(7)]
        s.add_all(cos)
        s.flush()
        p1, p2, p3, ex_dnt, unscored, ex_closed, b_cc = (
            CampaignCompany(campaign_id=a.id, company_id=cos[0].id, industry_id=cars.id, priority=1),
            CampaignCompany(campaign_id=a.id, company_id=cos[1].id, industry_id=cars.id, priority=2),
            CampaignCompany(campaign_id=a.id, company_id=cos[2].id, industry_id=clinics.id, priority=3),
            CampaignCompany(
                campaign_id=a.id,
                company_id=cos[3].id,
                industry_id=clinics.id,
                status="excluded",
                scores={"excluded": {"reason": "do_not_target"}, "version": "v1"},
            ),
            CampaignCompany(campaign_id=a.id, company_id=cos[4].id, industry_id=clinics.id),
            CampaignCompany(
                campaign_id=a.id,
                company_id=cos[5].id,
                status="excluded",
                scores={"excluded": {"reason": "closed"}},
            ),
            CampaignCompany(campaign_id=b.id, company_id=cos[6].id),
        )
        s.add_all([p1, p2, p3, ex_dnt, unscored, ex_closed, b_cc])
        s.flush()
        people = [Person(company_id=cos[0].id, full_name=f"P{i}") for i in range(6)]
        s.add_all(people)
        s.flush()
        plan = [  # (campaign company, state)
            (p1, "replied"),
            (p1, "contacted"),
            (p2, "meeting_booked"),
            (p3, "new"),
            (p2, "lost"),
            (p3, "cold"),
        ]
        leads = [
            Lead(campaign_id=a.id, person_id=people[i].id, campaign_company_id=cc.id, state=st)
            for i, (cc, st) in enumerate(plan)
        ]
        s.add_all(leads)
        s.flush()

        def out(lead: Lead, channel: str, at) -> None:  # type: ignore[no-untyped-def]
            s.add(Message(lead_id=lead.id, channel=channel, direction="out", status="delivered", sent_at=at))

        def inbound(lead: Lead, at) -> None:  # type: ignore[no-untyped-def]
            s.add(Message(lead_id=lead.id, channel="whatsapp", direction="in", received_at=at))

        out(leads[0], "whatsapp", t0)
        inbound(leads[0], t0 + timedelta(hours=2))
        out(leads[1], "email", t0)
        out(leads[2], "whatsapp", t0)
        inbound(leads[2], t0 + timedelta(hours=10))
        out(leads[4], "whatsapp", t0)
        inbound(leads[4], t0 - timedelta(hours=1))  # they wrote first
        inbound(leads[4], t0 + timedelta(hours=4))  # the reply to our message
        s.add(
            Event(
                occurred_at=now,
                campaign_id=a.id,
                entity_type="lead",
                entity_id=leads[5].id,
                type="lead.state_changed",
                payload={"from": "warm", "to": "cold", "reason": ""},
                actor_type="system",
            )
        )

        # test enquiries (mystery shop): Co 0 answered in 30 and 50 working minutes, Co 1 in 300, Co 2 never
        def finding(company: Company, value: float, *, censored: bool = False, metric: str = "") -> None:
            s.add(
                Finding(
                    campaign_id=a.id,
                    company_id=company.id,
                    kind="measured",
                    method="mystery_shop",
                    metric_key=metric or analytics_insights.ENQUIRY_METRIC,
                    value_num=value,
                    unit="working_minutes",
                    observed_at=t0,
                    captured_by="proxy_researcher",
                    extra={"censored": censored},
                )
            )

        finding(cos[0], 30)
        finding(cos[0], 50)
        finding(cos[1], 300)
        finding(cos[2], 1440, censored=True)
        finding(cos[0], 1, metric="first_response_wall_minutes")  # another metric: not counted
        finding(cos[4], 5, metric="reviews_count")  # makes the unscored company "researched"

        # jobs: the Qualifier did 2 and failed 1 this week; the Copywriter's one job died
        keys = iter(range(100))

        def job(kind: str, status: str, finished, campaign_id: str | None = a.id) -> Job:  # type: ignore[no-untyped-def]
            j = Job(
                kind=kind,
                idempotency_key=f"test:{next(keys)}",
                status=status,
                run_after=t0,
                finished_at=finished,
                campaign_id=campaign_id,
            )
            s.add(j)
            s.flush()
            return j

        q1 = job("agent.qualifier", "succeeded", now - timedelta(days=1))
        q2 = job("agent.qualifier", "succeeded", now - timedelta(hours=3))
        job("agent.qualifier", "failed", now - timedelta(hours=2))
        job("agent.copywriter", "dead", now - timedelta(hours=1))
        job("agent.qualifier", "succeeded", now - timedelta(days=10))  # too old
        job("agent.qualifier", "queued", None)  # not finished
        job("pipeline.tick", "succeeded", now)  # not an agent

        def call(cap: str, cost: float, *, job_id=None, campaign_id=None, ms: int = 0) -> None:  # type: ignore[no-untyped-def]
            s.add(
                AdapterCall(
                    capability=cap,
                    implementation="x",
                    campaign_id=campaign_id,
                    job_id=job_id,
                    started_at=t0,
                    duration_ms=ms,
                    cost_usd=cost,
                )
            )

        call("llm", 0.30, job_id=q1.id, campaign_id=a.id, ms=2000)
        call("places", 0.20, job_id=q2.id, ms=1000)  # no campaign on the call: the job's campaign counts
        call("llm", 0.0, job_id=q2.id, ms=5000)
        call("llm", 1.00)  # an eval: no campaign
        call("llm", 0.50, campaign_id=b.id)
        s.commit()
        return {"a": a.id, "b": b.id}


def _facts(s, campaign_id=None):  # type: ignore[no-untyped-def]
    return analytics.summary(s, campaign_id)["_facts"]


def test_companies_by_priority_and_industry(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        ins = analytics_insights.insights(s, clock.now(), _facts(s, ids["a"]), campaign_id=ids["a"])
    rows = {r["industry"]: r for r in ins["by_priority"]["rows"]}
    assert [r["industry"] for r in ins["by_priority"]["rows"]] == [
        "Clinics",
        "Car dealers",
        "No industry set",
    ]
    assert (rows["Car dealers"]["p1"], rows["Car dealers"]["p2"], rows["Car dealers"]["total"]) == (1, 1, 2)
    assert (rows["Clinics"]["p3"], rows["Clinics"]["excluded"], rows["Clinics"]["unscored"]) == (1, 1, 1)
    assert rows["No industry set"]["excluded"] == 1
    total = ins["by_priority"]["total"]
    assert total == {"p1": 1, "p2": 1, "p3": 1, "excluded": 2, "unscored": 1, "total": 6}


def test_exclusion_reasons(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        rows = analytics_insights.exclusion_reasons(_facts(s, ids["a"]).ccs)
    assert {r["label"]: r["n"] for r in rows} == {"On the do-not-target list": 1, "Closed permanently": 1}
    assert all(r["share"] == 0.5 for r in rows)
    assert analytics_insights.exclusion_label("") == "No reason recorded"
    assert analytics_insights.exclusion_label("something_new") == "Something new"


def test_reply_rates_agree_with_the_tiles(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        data = analytics.page(s, clock.now(), campaign_id=ids["a"])
    by = data["insights"]["reply_by"]
    assert [(r["label"], r["reached"], r["replied"]) for r in by["priority"]] == [("P1", 2, 1), ("P2", 2, 2)]
    assert [(r["label"], r["reached"], r["replied"], r["rate"]) for r in by["industry"]] == [
        ("Car dealers", 4, 3, 0.75)
    ]
    # by channel: the same numbers as the page's existing channel table and the headline tiles
    assert [(r["label"], r["reached"], r["replied"]) for r in by["channel"]] == [
        (c["channel"], c["reached"], c["replied"]) for c in data["channels"]
    ]
    assert sum(r["reached"] for r in by["industry"]) == data["headline"]["reached"] == 4
    assert sum(r["replied"] for r in by["priority"]) == data["headline"]["replied"] == 3


def test_response_speed_uses_the_first_reply_after_our_message(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        sp = analytics_insights.response_speed(s, _facts(s, ids["a"]))
    assert sp is not None
    # replies after 2, 10 and 4 hours (the message written before ours does not count)
    assert sp["n"] == 3 and sp["median"] == pytest.approx(4.0) and sp["p90"] == pytest.approx(8.8)
    assert sp["median_text"] == "4 hours" and sp["p90_text"] == "8.8 hours"


def test_enquiry_speed_per_company(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        es = analytics_insights.enquiry_speed(s, ids["a"])
        none_in_b = analytics_insights.enquiry_speed(s, ids["b"])
    assert es is not None and none_in_b is None
    assert (es["companies"], es["answered"], es["no_answer"]) == (3, 2, 1)
    assert es["best"] == {"company": "Co 0", "text": "40 working minutes"}
    assert es["worst"] == {"company": "Co 1", "text": "5 working hours"}
    assert es["median_text"] == "2.8 working hours"  # middle of 40 and 300 minutes


def test_drop_off_follows_the_lead_states(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        d = analytics_insights.drop_off(s, _facts(s, ids["a"]), ids["a"])
    got = {r["key"]: r["got"] for r in d["rows"]}
    assert [r["key"] for r in d["rows"]] == [
        "new",
        "contacted",
        "engaged",
        "replied",
        "warm",
        "meeting_booked",
        "proposal_sent",
        "won",
    ]
    # the cold lead was warm before (event); the lost one had replied
    assert got == {
        "new": 6,
        "contacted": 5,
        "engaged": 4,
        "replied": 4,
        "warm": 2,
        "meeting_booked": 1,
        "proposal_sent": 0,
        "won": 0,
    }
    first = d["rows"][0]
    assert first["carried"] == round(5 / 6, 4) and first["now"] == 1
    assert d["rows"][-1]["carried"] is None
    assert {r["key"]: r["now"] for r in d["side"]} == {"lost": 1, "cold": 1, "do_not_contact": 0}


def test_cost_per_company_lead_and_reply(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        a = analytics_insights.cost(s, _facts(s, ids["a"]), ids["a"])
        everything = analytics_insights.cost(s, _facts(s), None)
        b = analytics_insights.cost(s, _facts(s, ids["b"]), ids["b"])
    assert (
        a["total"] == pytest.approx(0.50)
        and a["ai"] == pytest.approx(0.30)
        and a["data"] == pytest.approx(0.20)
    )
    assert (a["researched"], a["reached"], a["replied"]) == (4, 4, 3)  # P1, P2, P3 + the one with a finding
    assert a["per_company"] == pytest.approx(0.125) and a["per_reply"] == pytest.approx(0.50 / 3)
    assert everything["total"] == pytest.approx(1.00) and everything["untied"] == pytest.approx(1.00)
    assert b["total"] == pytest.approx(0.50) and b["per_company"] is None and b["per_reply"] is None


def test_agent_work_last_7_days(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        rows = analytics_insights.agent_work(s, clock.now(), None)
        in_b = analytics_insights.agent_work(s, clock.now(), ids["b"])
    by = {r["agent"]: r for r in rows}
    assert set(by) == {"qualifier", "copywriter"} and in_b == []
    q = by["qualifier"]
    assert (q["succeeded"], q["failed"], q["failure_rate"]) == (2, 1, round(1 / 3, 4))
    assert q["run_seconds"] == pytest.approx(4.0) and q["run_text"] == "4 seconds"  # middle of 2 s and 6 s
    c = by["copywriter"]
    assert (c["succeeded"], c["failed"], c["failure_rate"], c["run_seconds"]) == (0, 1, 1.0, None)
    assert c["label"] == "Copywriter"


def test_pain_points_placeholder_is_empty(factory) -> None:
    with factory() as s:
        assert analytics_insights.top_pain_points(s) == []


def test_durations_in_plain_english() -> None:
    d = analytics_insights.duration_text
    assert (d(0.005), d(0.5), d(1), d(2.25), d(50)) == (
        "under a minute",
        "30 minutes",
        "1 hour",
        "2.2 hours",
        "2.1 days",
    )
    assert d(50, working=True) == "50 working hours"
    assert analytics_insights.quantile([5.0], 0.9) == 5.0 and analytics_insights.quantile([], 0.5) is None


def test_analytics_page_shows_the_insights(member_client, factory, clock) -> None:
    ids = _world(factory, clock)
    page = member_client.get(f"/analytics?campaign={ids['a']}").text
    for text in (
        "Companies by priority and industry",
        "Car dealers",
        "Why companies were excluded",
        "On the do-not-target list",
        "Reply rate by industry",
        "Reply rate by priority",
        "How fast prospects replied",
        "8.8 hours",
        "How fast companies answered our test enquiries",
        "Stage by stage",
        "Gone cold",
        "What it cost",
        "$0.12",  # per company researched
        "Agent work, last 7 days",
        "Qualifier",
    ):
        assert text in page, text
    assert "Top pain points" not in page  # the placeholder is empty
    main = page.split("<main", 1)[1]
    assert "style=" not in main and "<script>" not in main  # CSP: no inline styles or scripts


def test_analytics_page_empty_hides_speed(member_client) -> None:
    page = member_client.get("/analytics").text
    assert "Companies by priority and industry" in page and "No companies discovered yet." in page
    assert "How fast prospects replied" not in page and "How fast companies answered" not in page
    assert "n/a" in page  # cost per company / person / reply with nothing to divide by
    assert "No agent jobs finished in the last 7 days." in page
