"""QL-039 end to end through the live path and the persist hook: the first company of a campaign drafts the
ranking criteria (owner words first) and stores them once, each company's fit is judged from evidence and
stored with finding ids, a clear must-have fail is dropped as not a fit, the order uses preferences, and Hana
explains all of it in her chat in plain words."""

from __future__ import annotations

import re

from sqlalchemy import select

from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.agents.base import AgentContext, apply_result
from paralax.agents.defaults import effective_defaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.qualifier import agent as ql_agent  # noqa: F401  (registers the agent)
from paralax.agents.qualifier.acceptance import qualifier_handover_failures
from paralax.agents.qualifier.persist import persist
from paralax.agents.registry import get_agent
from paralax.db.models import Brief, Campaign, CampaignCompany, Event, Finding
from paralax.db.models.chat import ChatMessage
from paralax.llm import FakeLLM
from tests.agents.qualifier import world

RENTALS = "https://dunelinerentals.example"
RENTALS_HOME = (
    "<html><body><h1>Dune Line Rentals</h1><p>We rent cars by the day. We do not sell cars.</p></body></html>"
)

DRAFT = {
    "owner_items": [{"index": 2, "kind": "preference", "evidence": "the about page names no franchise"}],
    "must_haves": [{"text": "a used-car dealer", "evidence": "cars in stock on the site"}],  # repeats owner 1
    "preferences": [{"text": "Runs more than one branch", "evidence": "branch count on the site"}],
    "how_judged": "from the brief: dealers that sell used cars",
}


def _criteria_numbers(user: str) -> dict[str, int]:
    return {
        m.group(2): int(m.group(1)) for m in re.finditer(r"^(\d+)\. \[[a-z-]+\] (.+?)(?: \(|$)", user, re.M)
    }


def judge_fit(system: str, user: str, schema):  # type: ignore[no-untyped-def]
    n = _criteria_numbers(user)
    if "Dune Line Rentals" in user:
        return {
            "items": [
                {
                    "index": n["A used-car dealer"],
                    "verdict": "fails",
                    "excerpt": "We do not sell cars.",
                    "source_url": RENTALS,
                    "why": "a rental company that does not sell cars",
                }
            ]
        }
    return {
        "items": [
            {
                "index": n["A used-car dealer"],
                "verdict": "meets",
                "excerpt": "395 cars in stock",
                "source_url": f"{world.SITE}/about",
                "why": "395 cars in stock",
            },
            {
                "index": n["Independent, not a franchise"],
                "verdict": "unknown",
                "why": "the site does not say",
            },
            {
                "index": n["Runs more than one branch"],
                "verdict": "meets",
                "evidence_ids": ["X1"],
                "why": "X1: 4 branches",
            },
        ]
    }


def llm() -> FakeLLM:
    base = world.llm()
    base.responses["qualifier.draft_criteria"] = DRAFT
    base.responses["qualifier.judge_fit"] = judge_fit
    return base


def fetcher(clock) -> FakeWebFetcher:  # type: ignore[no-untyped-def]
    pages = {
        world.SITE: world.HOME,
        f"{world.SITE}/careers": world.CAREERS,
        f"{world.SITE}/about": world.ABOUT,
    }
    return FakeWebFetcher({**pages, RENTALS: RENTALS_HOME}, clock=clock)


def _live(session, clock, cc: CampaignCompany, model: FakeLLM):  # type: ignore[no-untyped-def]
    kb = KnowledgeBase.load("qualifier")
    ctx = AgentContext(
        session=session,
        clock=clock,
        settings=None,
        campaign_id=cc.campaign_id,
        job_id=None,
        adapters={"web_fetch": fetcher(clock)},
        llm=model,
        knowledge=kb,
        defaults=effective_defaults(session, "qualifier", campaign_id=cc.campaign_id, kb=kb),
        agent_name="qualifier",
    )
    result = get_agent("qualifier").run(ctx, {"campaign_company_id": cc.id})
    apply_result(session, result, agent="qualifier", clock=clock)
    return result, persist(session, result, campaign_id=cc.campaign_id, clock=clock)


def _chat(session, campaign_id: str) -> list[str]:  # type: ignore[no-untyped-def]
    rows = session.scalars(
        select(ChatMessage)
        .where(ChatMessage.agent == "qualifier", ChatMessage.campaign_id == campaign_id)
        .order_by(ChatMessage.created_at, ChatMessage.id)
    )
    return [m.body for m in rows]


def test_criteria_are_drafted_once_judged_from_evidence_and_explained_in_the_chat(session, clock) -> None:
    a = world.mapped_company(session)
    camp = session.get(Campaign, a.campaign_id)
    brief = session.get(Brief, camp.approved_brief_id)
    brief.limits = {**brief.limits, "good_target": "A used-car dealer\nIndependent, not a franchise"}
    session.flush()

    model = llm()
    result, ret = _live(session, clock, a, model)
    assert ret["status"] == "qualified" and ret["priority"] == 1
    tasks = [c["task"] for c in model.calls]
    assert tasks.count("qualifier.draft_criteria") == 1 and tasks.count("qualifier.judge_fit") == 1

    # stored once on the campaign: the owner's words first, the AI's duplicate dropped, source = drafted
    stored = session.get(Campaign, camp.id).options["ranking_criteria"]
    assert [(c["text"], c["by"]) for c in stored["must_haves"]] == [("A used-car dealer", "owner")]
    assert [(c["text"], c["by"]) for c in stored["preferences"]] == [
        ("Independent, not a franchise", "owner"),
        ("Runs more than one branch", "ai"),
    ]
    assert stored["source"] == "drafted" and stored["owner_words"].startswith("A used-car dealer")

    fit = session.get(CampaignCompany, a.id).scores["fit"]
    verdicts = {e["text"]: e["verdict"] for e in fit["criteria"]}
    assert verdicts == {
        "A used-car dealer": "meets",
        "Independent, not a franchise": "unknown",
        "Runs more than one branch": "meets",
    }
    assert (fit["must_met"], fit["must_total"], fit["preferences_met"], fit["preferences_total"]) == (
        1,
        1,
        1,
        2,
    )
    assert fit["still_trading"]["verdict"] == "trading"
    # every meets cites a stored finding: the page quote got its own finding, X1 is the size finding
    for e in fit["criteria"]:
        if e["verdict"] != "unknown":
            assert e["finding_ids"], e
            for fid in e["finding_ids"]:
                assert session.get(Finding, fid) is not None
    quote = session.get(Finding, fit["criteria"][0]["finding_ids"][0])
    assert quote.text == "395 cars in stock" and quote.source_url == f"{world.SITE}/about"
    assert quote.extra["score_keys"] == ["fit"]
    assert qualifier_handover_failures(session, a.id) == []

    chat = _chat(session, camp.id)
    assert len(chat) == 2
    summary = next(m for m in chat if m.startswith("Here's how I'll rank companies in this campaign."))
    assert "1) A used-car dealer" in summary and "2) Runs more than one branch" in summary
    line = next(m for m in chat if m.startswith("Dune Line Motors"))
    assert line.startswith("Dune Line Motors → P1, #1 so far: very big (4 branches), urgent need")
    assert "meets 1/1 must-haves, 1/2 preferences" in line
    assert not re.search(r"\b(X1|J1|W1|O1|FIT1)\b", "\n".join(chat))  # plain words, no ids

    # a re-run of the same job is quiet: no new draft, no new chat line, no new criteria event
    model2 = llm()
    _live(session, clock, a, model2)
    assert "qualifier.draft_criteria" not in [c["task"] for c in model2.calls]
    assert len(_chat(session, camp.id)) == 2
    assert len(session.scalars(select(Event).where(Event.type == "ranking_criteria.set")).all()) == 1


def test_a_clear_must_have_fail_is_dropped_as_not_a_fit(session, clock) -> None:
    a = world.mapped_company(session)
    camp = session.get(Campaign, a.campaign_id)
    brief = session.get(Brief, camp.approved_brief_id)
    brief.limits = {**brief.limits, "good_target": "A used-car dealer\nIndependent, not a franchise"}
    session.flush()
    _live(session, clock, a, llm())
    b = world.mapped_company(session, name="Dune Line Rentals", campaign=camp, website=RENTALS)
    result, ret = _live(session, clock, b, llm())
    assert ret["status"] == "excluded" and ret["priority"] is None
    row = session.get(CampaignCompany, b.id)
    assert row.scores["excluded"]["reason"] == "not_a_fit"
    assert row.scores["excluded"]["failed"] == [
        {"text": "A used-car dealer", "why": "a rental company that does not sell cars"}
    ]
    assert row.scores["fit"]["criteria"][0]["finding_ids"]  # the quote is a stored finding
    assert qualifier_handover_failures(session, b.id) != []
    assert (
        "Dropped Dune Line Rentals: a rental company that does not sell cars (must-have: A used-car dealer)."
    ) in _chat(session, camp.id)


def test_owner_criteria_are_used_without_a_new_draft(session, clock) -> None:
    from paralax.services.ranking_criteria import set_owner_criteria

    a = world.mapped_company(session)
    camp = session.get(Campaign, a.campaign_id)
    set_owner_criteria(
        session,
        camp,
        must_haves="A used-car dealer",
        preferences="Runs more than one branch\nIndependent, not a franchise",
        user_id="u1",
        clock=clock,
    )
    model = llm()
    _live(session, clock, a, model)
    assert "qualifier.draft_criteria" not in [c["task"] for c in model.calls]
    fit = session.get(CampaignCompany, a.id).scores["fit"]
    assert [e["text"] for e in fit["criteria"]] == [
        "A used-car dealer",
        "Runs more than one branch",
        "Independent, not a franchise",
    ]
    chat = _chat(session, camp.id)
    assert len(chat) == 2  # the summary posted on save is not repeated by the run
    assert any(m.endswith("(These are the criteria you set on the campaign page.)") for m in chat)
    ev = session.scalars(select(Event).where(Event.type == "ranking_criteria.owner_edited")).one()
    assert ev.payload["to"]["must_haves"] == ["A used-car dealer"]


def test_a_hotel_campaign_is_scored_without_waiting_for_a_signal_map(session, clock) -> None:
    cc = world.mapped_company(session, name="Creek Inn", industry="hotels")
    result, ret = _live(session, clock, cc, world.llm())  # no criteria canned: the basic checks only
    assert result.output["decision"] == "scored" and ret["status"] == "qualified"
    fit = session.get(CampaignCompany, cc.id).scores["fit"]
    assert fit["criteria"] == [] and fit["still_trading"]["verdict"] == "trading"
