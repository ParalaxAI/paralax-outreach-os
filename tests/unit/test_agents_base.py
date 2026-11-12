from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.agents.base import (
    AdapterLookup,
    AgentResult,
    LoggedDecision,
    ProposedDecision,
    apply_result,
)
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.handover import check_handover, quality_score, rejection_rate
from paralax.db.models import Approval, Decision, DecisionLog, Event, Finding, HandoverCheck, HumanTask
from paralax.domain.lead_states import IllegalTransition
from paralax.orchestrator import queue
from tests.guardrails.builders import build_world

DEFAULTS = EffectiveDefaults(agent="tester", base={"content": {"max_words": {"email": 80}}})


def test_proposed_decision_validation() -> None:
    with pytest.raises(ValueError):
        ProposedDecision(default_key="", proposed_value=1)
    with pytest.raises(ValueError):
        ProposedDecision(default_key="k", proposed_value=1, scope_type="planet")
    with pytest.raises(ValueError):
        ProposedDecision(default_key="k", proposed_value=1, confidence=1.5)


def test_adapter_lookup() -> None:
    lookup = AdapterLookup(
        {"places": "fake-places"}, resolver=lambda cap: "resolved" if cap == "web_fetch" else None
    )
    assert lookup["places"] == "fake-places" and lookup["web_fetch"] == "resolved"
    with pytest.raises(KeyError):
        lookup["email_sender"]


def test_apply_result_writes_transitions_logs_decisions(session, clock) -> None:
    w = build_world(session, clock)
    job = queue.enqueue(
        session,
        kind="agent.tester",
        idempotency_key="j1",
        campaign_id=w.campaign.id,
        lead_id=w.lead.id,
        clock=clock,
    )
    result = AgentResult(
        output={"ok": True},
        findings=[
            {
                "company_id": w.company.id,
                "kind": "measured",
                "method": "mystery_shop",
                "metric_key": "m",
                "value_num": 5.0,
                "unit": "minutes",
                "observed_at": clock.now() - timedelta(days=1),
                "source_url": "https://e.test/1",
                "not_a_column": "ignored",
            }
        ],
        transitions=[(w.lead.id, "contacted", "first touch sent")],
        logged_decisions=[
            LoggedDecision(
                choice="email A",
                options_considered=["A", "B"],
                reasoning="verified",
                confidence=0.9,
                rule_ids=["CW-001"],
            )
        ],
        proposed_decisions=[
            ProposedDecision(
                default_key="content.max_words.email",
                proposed_value=100,
                scope_ref={"lead_id": w.lead.id},
                reasoning="long finding",
            ),
            ProposedDecision(default_key="evidence.skip_check", proposed_value=True, reasoning="faster"),
        ],
        human_tasks=[{"kind": "manual_review", "reason": "check the name"}],
        cost_usd=0.02,
    )
    out = apply_result(
        session, result, agent="tester", job=job, clock=clock, playbook_version_id="pv1", defaults=DEFAULTS
    )

    assert w.lead.state == "contacted" and out["transitions"] == 1
    ev = session.scalars(
        select(Event).where(Event.type == "lead.state_changed", Event.entity_id == w.lead.id)
    ).one()
    assert ev.actor_id == "tester" and ev.job_id == job.id and ev.payload["reason"] == "first touch sent"

    logs = session.scalars(select(DecisionLog).order_by(DecisionLog.created_at)).all()
    kinds = sorted(log.kind for log in logs)
    assert kinds == ["blocked", "proposal", "within_defaults"]
    within = next(log for log in logs if log.kind == "within_defaults")
    assert (
        within.choice == "email A"
        and within.playbook_version_id == "pv1"
        and "[rules: CW-001]" in within.reasoning
    )
    assert within.lead_id == w.lead.id and within.campaign_id == w.campaign.id

    decisions = {d.default_key: d for d in session.scalars(select(Decision))}
    assert decisions["content.max_words.email"].status == "pending"
    assert decisions["content.max_words.email"].default_value == 80
    assert decisions["evidence.skip_check"].status == "rejected"
    assert out["decisions"]["pending"] == [decisions["content.max_words.email"].id]
    assert session.scalars(select(Approval).where(Approval.kind == "decision")).all()[0].subject_id == (
        decisions["content.max_words.email"].id
    )
    assert len(session.scalars(select(Approval).where(Approval.kind == "decision")).all()) == 1

    f = session.get(Finding, out["finding_ids"][0])
    assert f.captured_by == "tester" and f.campaign_id == w.campaign.id
    task = session.get(HumanTask, out["human_task_ids"][0])
    assert task.lead_id == w.lead.id and task.kind == "manual_review"
    assert task.created_at == clock.now() and task.updated_at == clock.now()


def test_illegal_transition_raises(session, clock) -> None:
    w = build_world(session, clock)
    with pytest.raises(IllegalTransition):
        apply_result(session, AgentResult(transitions=[(w.lead.id, "won", "")]), agent="tester", clock=clock)


def test_handover_checks_and_rejection_rate(session, clock) -> None:
    assert rejection_rate(session, "market_mapper") is None
    assert check_handover(
        session,
        from_agent="market_mapper",
        to_agent="qualifier",
        subject_type="company",
        subject_id="c1",
        check_fn=lambda: [],
        clock=clock,
    )
    assert not check_handover(
        session,
        from_agent="market_mapper",
        to_agent="qualifier",
        subject_type="company",
        subject_id="c2",
        check_fn=lambda: ["no website or phone"],
        clock=clock,
    )

    def boom() -> bool:
        raise RuntimeError("bad input")

    assert not check_handover(
        session,
        from_agent="market_mapper",
        to_agent="qualifier",
        subject_type="company",
        subject_id="c3",
        check_fn=boom,
        clock=clock,
    )
    assert check_handover(
        session,
        from_agent="market_mapper",
        to_agent="qualifier",
        subject_type="company",
        subject_id="c4",
        check_fn=lambda: (True, []),
        clock=clock,
    )
    rows = session.scalars(select(HandoverCheck).order_by(HandoverCheck.subject_id)).all()
    assert [r.passed for r in rows] == [True, False, False, True]
    assert rows[1].reasons == ["no website or phone"] and rows[2].reasons[0].startswith(
        "check_error:RuntimeError"
    )
    assert rejection_rate(session, "market_mapper") == 0.5 and quality_score(session, "market_mapper") == 0.5
