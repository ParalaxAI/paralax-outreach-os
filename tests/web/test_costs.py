"""Cost tracker (/costs, the panel's "Usage and cost") and the panel's Technical tab."""

from __future__ import annotations

from datetime import timedelta

import paralax.training  # noqa: F401  (load the real modules before tests/web/fakes.py stubs some)
from paralax.db.models import AdapterCall, Job
from paralax.services import agent_tech, costs
from paralax.web.render import tokens, usd


def _calls(factory, clock) -> None:  # type: ignore[no-untyped-def]
    now = clock.now()
    with factory() as s:
        q = Job(
            kind="agent.qualifier", status="succeeded", idempotency_key="q1", run_after=now, finished_at=now
        )
        cf = Job(kind="agent.contact_finder", status="succeeded", idempotency_key="c1", run_after=now)
        s.add_all([q, cf])
        s.flush()
        s.add_all(
            [
                AdapterCall(
                    capability="llm",
                    implementation="openai:gpt-5.4",
                    job_id=q.id,
                    started_at=now,
                    units=12000,
                    cost_usd=0.42,
                ),
                AdapterCall(
                    capability="llm",
                    implementation="openai:gpt-5.4",
                    job_id=q.id,
                    started_at=now - timedelta(hours=1),
                    units=3000,
                    cost_usd=0.08,
                    ok=False,
                ),
                AdapterCall(
                    capability="places",
                    implementation="osm",
                    job_id=cf.id,
                    started_at=now,
                    units=1,
                    cost_usd=0.0,
                ),
                AdapterCall(
                    capability="email_verifier",
                    implementation="neverbounce",
                    job_id=cf.id,
                    started_at=now,
                    units=1,
                    cost_usd=0.008,
                ),
                # a real-model eval: no job
                AdapterCall(
                    capability="llm",
                    implementation="anthropic:claude-opus-5-5",
                    started_at=now,
                    units=5000,
                    cost_usd=1.10,
                ),
                # last month: counts all time, not this month
                AdapterCall(
                    capability="llm",
                    implementation="openai:gpt-5.4",
                    job_id=q.id,
                    started_at=now - timedelta(days=40),
                    units=1000,
                    cost_usd=2.00,
                ),
            ]
        )
        s.commit()


def test_cost_page_numbers(factory, clock) -> None:
    _calls(factory, clock)
    with factory() as s:
        data = costs.page(s, clock.now())
    desks = {d["desk"]: d for d in data["desks"]}
    assert round(desks["qualifier"]["cost"], 3) == 0.50 and desks["qualifier"]["calls"] == 2
    assert desks["qualifier"]["failed"] == 1 and desks["qualifier"]["tokens"] == 15000
    assert round(desks["qualifier"]["cost_all"], 2) == 2.50
    assert round(desks["contact_finder"]["cost"], 3) == 0.008 and desks["contact_finder"]["tokens"] == 0
    assert round(desks["other"]["cost"], 2) == 1.10  # tests and evals
    assert round(data["ai_month"], 2) == 1.60 and round(data["data_month"], 3) == 0.008
    assert round(data["budget"]["spent"], 2) == 1.60  # the cap counts AI calls only
    labels = {s["label"] for s in data["services"]}
    assert "OpenAI · gpt-5.4" in labels and "Email verifier · neverbounce" in labels
    assert round(data["daily_total"], 3) == round(1.60 + 0.008, 3)


def test_costs_page_and_nav(member_client, factory, clock) -> None:
    _calls(factory, clock)
    page = member_client.get("/costs").text
    assert "AI budget for" in page and "$1.60" in page and "Tests and other" in page
    assert 'href="/?agent=qualifier&amp;tab=technical"' in page
    assert 'href="/costs"' in member_client.get("/").text


def test_costs_page_empty(member_client) -> None:
    page = member_client.get("/costs").text
    assert "No paid calls this month." in page and "Nothing spent in the last 30 days." in page


def test_panel_usage_and_cost(member_client, factory, clock) -> None:
    _calls(factory, clock)
    html = member_client.get("/office/agent/qualifier").text
    assert "Usage and cost" in html and "$0.50" in html and "15.0k" in html
    assert "OpenAI · gpt-5.4" in html and "(1 failed)" in html
    assert 'data-panel-tab="technical"' in html and "AI tasks" not in html  # overview by default


def test_technical_tab(member_client) -> None:
    html = member_client.get("/office/agent/qualifier?tab=technical").text
    assert "AI model" in html and "AI tasks" in html and "qualifier.judge_signals" in html
    assert "System prompt" in html and "[QL-" in html  # the playbook part, exactly as sent
    assert "prompts are not logged" in html
    assert "<code>web_fetch</code>" in html and "Settings" in html and "agent.qualifier" in html
    rules = member_client.get("/office/agent/contact_finder?tab=technical").text
    assert "no AI model" in rules and "AI tasks" not in rules and "email_verifier" in rules
    page = member_client.get("/?agent=copywriter&tab=technical").text  # a direct link renders the tab
    assert "copywriter.humanize" in page and 'class="active">Technical</a>' in page


def test_scan_finds_tasks_tiers_and_instructions() -> None:
    cw = agent_tech.scan("copywriter")
    tasks = {t["task"]: t for t in cw["tasks"]}
    assert (
        tasks["copywriter.humanize"]["tier"] == "fast"
        and tasks["copywriter.humanize"]["schema"] == "HumanizedDraft"
    )
    assert any("You are the Copywriter" in t["fixed_text"] for t in cw["tasks"])
    assert agent_tech.scan("contact_finder")["tasks"] == []


def test_money_and_token_formatting() -> None:
    assert usd(0) == "$0" and usd(0.004) == "<$0.01" and usd(1234.5) == "$1,234.50"
    assert tokens(950) == "950" and tokens(15000) == "15.0k" and tokens(2_500_000) == "2.5M"
