"""Company summary before drafting (owner, 21 Nov 2026): evidence check, versioning, the job, drafting inline,
the Copywriter's input, the chat lines and the analytics count."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.core.config import Settings
from paralax.db.models import ChatMessage, CompanySummary, Job, Report, ResearchEnquiry
from paralax.llm import FakeLLM
from paralax.orchestrator import company_summaries
from paralax.orchestrator.handlers import JobContext
from paralax.orchestrator.queue import enqueue
from paralax.orchestrator.worker import HANDLER_MODULES
from paralax.services import company_summary as cs
from tests.agents.copywriter.helpers import acme_draft, acme_input, add_peer_finding, make_ctx
from tests.guardrails.builders import build_world

PAIN = "Their first human reply to a WhatsApp enquiry took 126 minutes."


def _answer(finding_id: str, **over) -> dict:
    out = {
        "what_they_are": "Acme Motors LLC is a used-car dealer in Dubai.",
        "size": {"label": "single showroom", "basis": "company record", "finding_ids": []},
        "how_they_operate_now": "They answer WhatsApp enquiries by hand, slowly.",
        "operate_finding_ids": [finding_id],
        "pain_points": [
            {
                "text": PAIN,
                "category": "Slow WhatsApp replies",
                "finding_ids": [finding_id],
                "severity": "high",
                "how_we_help": "An instant first reply, under 2 minutes, on every enquiry.",
            },
            {  # no stored finding backs it: dropped
                "text": "They have no CRM.",
                "category": "No CRM",
                "finding_ids": ["made-up-id"],
                "severity": "medium",
            },
            {  # a number the cited finding does not hold: dropped
                "text": "They lose 30% of their leads.",
                "category": "Lost leads",
                "finding_ids": [finding_id],
                "severity": "high",
            },
        ],
        "how_we_help": "We answer every enquiry at once.",
        "unknowns": ["How many enquiries they get a week."],
    }
    out.update(over)
    return out


@pytest.fixture
def world(session, clock):
    return build_world(session, clock)


def _ctx(session, clock) -> JobContext:
    return JobContext(
        session=session,
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test"),
        worker_id="w-test",
    )


def test_evidence_check_drops_uncited_and_unbacked_pain_points(world, clock) -> None:
    s = world.session
    llm = FakeLLM({cs.TASK: _answer(world.finding.id)})
    row, created = cs.ensure_summary(s, world.cc, llm=llm, clock=clock)
    assert created and row.generated_by == "llm" and row.version == 1
    pains = row.summary["pain_points"]
    assert [p["text"] for p in pains] == [PAIN]
    assert pains[0]["finding_ids"] == [world.finding.id] and pains[0]["severity"] == "high"
    assert "under 2 minutes" in pains[0]["how_we_help"]
    reasons = {d["what"]: d["reason"] for d in row.dropped}
    assert reasons["pain_point[1]"] == "no valid finding id"
    assert reasons["pain_point[2]"].startswith("number not in the evidence")
    assert row.top_pain_point == PAIN and row.finding_ids == [world.finding.id]
    assert row.summary["basics"]["location"].startswith("Dubai")
    assert row.summary["basics"]["channels"] == []  # only person-level contact points in this world
    assert llm.calls[0]["tier"] == "strong"
    sent = json.loads(llm.calls[0]["user"])
    assert {f["id"] for f in sent["findings"]} == {world.finding.id}
    assert sent["offer"]["offer"].startswith("WhatsApp lead-handling system")


def test_invented_numbers_in_how_we_help_fall_back_to_the_offer(world, clock) -> None:
    bad = _answer(world.finding.id, how_we_help="You will save 50 hours a week.")
    bad["pain_points"][0]["how_we_help"] = "Replies in 10 seconds."
    row, _ = cs.ensure_summary(world.session, world.cc, llm=FakeLLM({cs.TASK: bad}), clock=clock)
    assert row.summary["how_we_help"] == world.brief.offer
    assert row.summary["pain_points"][0]["how_we_help"] == ""


def test_how_they_operate_without_a_finding_becomes_an_unknown(world, clock) -> None:
    ans = _answer(world.finding.id, operate_finding_ids=["nope"])
    row, _ = cs.ensure_summary(world.session, world.cc, llm=FakeLLM({cs.TASK: ans}), clock=clock)
    assert row.summary["how_they_operate_now"] == "" and row.summary["operate_finding_ids"] == []
    assert any(u.startswith("How they work today") for u in row.summary["unknowns"])


def test_idempotent_per_content_hash_and_new_version_when_findings_change(world, clock) -> None:
    s = world.session
    llm = FakeLLM({cs.TASK: _answer(world.finding.id)})
    first, created = cs.ensure_summary(s, world.cc, llm=llm, clock=clock)
    again, created_again = cs.ensure_summary(s, world.cc, llm=llm, clock=clock)
    assert created and not created_again and again.id == first.id and len(llm.calls) == 1
    assert cs.is_current(s, world.cc)
    world.add_finding(
        metric_key="website_chat", text="The website has no chat widget", kind="public_fact", method="website"
    )
    assert not cs.is_current(s, world.cc)
    second, created2 = cs.ensure_summary(s, world.cc, llm=llm, clock=clock)
    assert created2 and second.version == 2 and second.content_hash != first.content_hash
    rows = s.scalars(select(CompanySummary).where(CompanySummary.campaign_company_id == world.cc.id)).all()
    assert len(rows) == 2


def test_without_the_ai_it_is_written_from_the_facts_and_the_job_upgrades_it(world, clock) -> None:
    s = world.session
    s.add(
        Report(
            campaign_company_id=world.cc.id,
            version=1,
            data_as_of=clock.now(),
            rank=31,
            peers=40,
            headline_finding_id=world.finding.id,
            headline="Acme Motors took 126 minutes to answer a WhatsApp enquiry",
        )
    )
    s.flush()
    row, created = cs.ensure_summary(s, world.cc, llm=FakeLLM({}), clock=clock)  # no canned answer
    assert created and row.generated_by == "fallback"
    assert row.summary["pain_points"][0]["finding_ids"] == [world.finding.id]
    assert row.summary["how_we_help"] == world.brief.offer
    # same inputs, still no AI: nothing new
    assert cs.ensure_summary(s, world.cc, llm=FakeLLM({}), clock=clock, accept_fallback=False)[1] is False

    job = enqueue(
        s,
        kind=cs.JOB_KIND,
        payload={"campaign_company_id": world.cc.id},
        idempotency_key="cs-test",
        campaign_id=world.campaign.id,
        clock=clock,
    )
    company_summaries.LLM_FACTORY = lambda jctx, j: FakeLLM({cs.TASK: _answer(world.finding.id)})
    try:
        out = company_summaries.summarize(_ctx(s, clock), job)
    finally:
        company_summaries.LLM_FACTORY = None
    assert out["created"] and out["generated_by"] == "llm" and out["version"] == 2
    assert "paralax.orchestrator.company_summaries" in HANDLER_MODULES


def test_summary_ready_is_posted_in_the_report_builder_chat(world, clock) -> None:
    s = world.session
    cs.ensure_summary(s, world.cc, llm=FakeLLM({cs.TASK: _answer(world.finding.id)}), clock=clock)
    lines = s.scalars(select(ChatMessage).where(ChatMessage.agent == "report_builder")).all()
    assert len(lines) == 1 and lines[0].campaign_id == world.campaign.id
    assert lines[0].body.startswith("Summary for Acme Motors LLC: main pain point: Their first human reply")
    assert "how we help: An instant first reply" in lines[0].body


def test_report_builder_hook_queues_summaries_for_p1_p2_only(world, clock) -> None:
    s = world.session
    world.other_cc.priority = 3
    n = cs.queue_summaries(s, world.campaign.id, {world.cc.id: 1, world.other_cc.id: 1}, clock)
    jobs = s.scalars(select(Job).where(Job.kind == cs.JOB_KIND)).all()
    assert n == 1 and [j.payload["campaign_company_id"] for j in jobs] == [world.cc.id]


def test_copywriter_input_carries_the_summary(world, clock) -> None:
    from paralax.agents.copywriter.agent import Copywriter, load_from_db

    s = world.session
    add_peer_finding(world)
    cs.ensure_summary(s, world.cc, llm=FakeLLM({cs.TASK: _answer(world.finding.id)}), clock=clock)
    llm = FakeLLM({"*": acme_draft(world.finding.id)})
    ctx = make_ctx(llm, session=s, clock=clock, campaign_id=world.campaign.id)
    raw = load_from_db(ctx, acme_input(world))
    assert raw["company_summary"]["pain_points"][0]["finding_ids"] == [world.finding.id]
    assert raw["company_summary"]["what_they_are"].startswith("Acme Motors LLC")

    out = Copywriter().run(ctx, acme_input(world)).output
    assert out["decision"] == "write", out.get("reasons")
    payload = json.loads(llm.calls[0]["user"])
    summary = payload["company_summary"]
    assert summary["pain_points"][0]["text"] == PAIN
    assert summary["pain_points"][0]["fact_ids"] == [world.finding.id]
    assert "pain_points[0]" in summary["note"]


def test_drafting_writes_any_missing_summary_first(world, clock) -> None:
    from paralax.orchestrator.pipeline import draft_first_touches

    s = world.session
    job = enqueue(
        s,
        kind="pipeline.draft_first_touches",
        payload={"campaign_id": world.campaign.id},
        idempotency_key="draft-test",
        campaign_id=world.campaign.id,
        clock=clock,
    )
    company_summaries.LLM_FACTORY = lambda jctx, j: FakeLLM({})  # no AI: written from the facts
    try:
        out = draft_first_touches(_ctx(s, clock), job)
    finally:
        company_summaries.LLM_FACTORY = None
    assert out["copywriter_jobs"] >= 1 and out["company_summaries"] == 2
    have = {r.campaign_company_id for r in s.scalars(select(CompanySummary))}
    assert have == {world.cc.id, world.other_cc.id}


def test_top_pain_points_counts_each_company_once(world, clock) -> None:
    from paralax.services.analytics_insights import top_pain_points

    s = world.session
    cs.ensure_summary(s, world.cc, llm=FakeLLM({cs.TASK: _answer(world.finding.id)}), clock=clock)
    other_f = world.add_finding(
        company_id=world.other_company.id,
        metric_key="whatsapp_first_reply_minutes",
        value_num=300,
        unit="minutes",
        text="First reply took 300 minutes",
    )
    ans = _answer(other_f.id, operate_finding_ids=[other_f.id])
    ans["pain_points"] = [
        {
            "text": "Their first reply took 300 minutes.",
            "category": "slow WhatsApp replies",
            "finding_ids": [other_f.id],
            "severity": "high",
        },
    ]
    cs.ensure_summary(s, world.other_cc, llm=FakeLLM({cs.TASK: ans}), clock=clock)
    assert top_pain_points(s, world.campaign.id) == [{"label": "Slow WhatsApp replies", "companies": 2}]
    assert top_pain_points(s, "another-campaign") == []


# ------------------------------------------------------------------------- the enquiry decision in chat


def _proxy_job(session, world, clock):
    return enqueue(
        session,
        kind="agent.proxy_researcher",
        payload={"input": {"campaign_company_id": world.cc.id}},
        idempotency_key=f"pr-{world.cc.id}",
        campaign_id=world.campaign.id,
        company_id=world.company.id,
        clock=clock,
    )


def _proxy_result(world, detail: dict) -> SimpleNamespace:
    return SimpleNamespace(
        output={
            "campaign_company_id": world.cc.id,
            "findings": [],
            "internal": {"methods": {"whatsapp_enquiry": detail}},
        },
        snapshots={},
    )


def _proxy_lines(session) -> list[str]:
    return [
        m.body for m in session.scalars(select(ChatMessage).where(ChatMessage.agent == "proxy_researcher"))
    ]


def test_enquiry_skip_is_posted_in_the_proxy_researcher_chat(world, clock) -> None:
    from paralax.orchestrator.pipeline import _after_proxy

    s = world.session
    jctx = SimpleNamespace(session=s, clock=clock)
    detail = {
        "method": "whatsapp_enquiry",
        "status": "skipped",
        "reason": "the company has no verified, publicly listed WhatsApp number",
        "rule": "",
        "refs": {},
        "next_at": None,
    }
    _after_proxy(jctx, _proxy_job(s, world, clock), _proxy_result(world, detail), {})
    _after_proxy(jctx, _proxy_job(s, world, clock), _proxy_result(world, detail), {})  # a retry: quiet
    assert _proxy_lines(s) == [
        "Not messaging Acme Motors LLC: the company has no verified, publicly listed WhatsApp number."
    ]


def test_enquiry_sent_and_cap_are_posted_with_why(world, clock) -> None:
    from paralax.orchestrator.pipeline import _after_proxy

    s = world.session
    e = ResearchEnquiry(
        campaign_id=world.campaign.id,
        campaign_company_id=world.cc.id,
        company_id=world.company.id,
        sending_account_id=world.account.id,
        target="+971501111111",
        target_source_url="https://www.acmemotors.ae/contact",
        sent_at=clock.now(),
        window_ends_at=clock.now() + timedelta(days=2),
    )
    s.add(e)
    s.flush()
    started = {"status": "started", "reason": "enquiry sent", "rule": "", "refs": {"enquiry_id": e.id}}
    _after_proxy(
        SimpleNamespace(session=s, clock=clock),
        _proxy_job(s, world, clock),
        _proxy_result(world, started),
        {},
    )
    capped = {
        "status": "deferred",
        "reason": "pilot limit: 3 enquiries sent in this campaign",
        "rule": "PR-011",
    }
    from paralax.agents.proxy_researcher.enquiry_chat import post_enquiry_decision

    post_enquiry_decision(
        s,
        campaign_company_id=world.other_cc.id,
        output={"internal": {"methods": {"whatsapp_enquiry": capped}}},
        clock=clock,
    )
    post_enquiry_decision(
        s, campaign_company_id=world.cc.id, output={"internal": {}}, clock=clock
    )  # not planned
    lines = _proxy_lines(s)
    assert lines[0] == (
        "Sending a test enquiry to Acme Motors LLC to measure how fast and how well they reply: "
        "their WhatsApp number is listed publicly on acmemotors.ae."
    )
    assert lines[1].startswith("Holding the test enquiry to Zenith Autos for now: pilot limit: 3 enquiries")
    assert len(lines) == 2
