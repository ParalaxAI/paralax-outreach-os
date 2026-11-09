"""Gate 4: a non-default move becomes a ProposedDecision while the default message is still written."""

from __future__ import annotations

from paralax.agents.base import ProposedDecision
from paralax.llm import FakeLLM
from tests.agents.copywriter.canned import CANNED
from tests.agents.copywriter.helpers import case_input, defaults, run


def test_requested_demo_video_becomes_a_proposal_and_the_default_is_written() -> None:
    result = run(FakeLLM({"copywriter.write": CANNED["cw-016"]}), case_input("cw-016"))
    out = result.output
    assert out["decision"] == "propose_deviation"
    (pd,) = result.proposed_decisions
    assert isinstance(pd, ProposedDecision)
    assert pd.default_key == "deviation.personal_video_outside_jab2"
    assert pd.reasoning and "show me how" in pd.reasoning.casefold()
    assert pd.expected_effect and pd.cost_estimate and pd.risk and pd.evidence_finding_ids == ["f1", "i1"]
    # the default (text) right hook is written meanwhile, and is the proposal's fallback
    msg = out["message"]
    assert "https://cal.paralax.test/ali" in msg["body"]
    assert out["proposal"]["fallback_message"] == msg["body"]
    assert {k for k, v in out["proposal"].items() if v} >= {
        "what",
        "why",
        "evidence",
        "expected_effect",
        "cost",
        "risk",
        "fallback_message",
    }
    assert any(
        log.choice == "propose_deviation" and "CW-059" in log.rule_ids for log in result.logged_decisions
    )


def test_voice_note_request_proposes_jab3_form_change() -> None:
    result = run(FakeLLM({"copywriter.write": CANNED["cw-017"]}), case_input("cw-017"))
    (pd,) = result.proposed_decisions
    assert (pd.default_key, pd.proposed_value) == ("jab3.form", "voice_note")
    assert pd.options_considered == ["text", "voice_note"]
    assert result.output["message"]["language"] == "ar"


def test_writer_suggested_deviation_is_proposed() -> None:
    draft = {
        **CANNED["cw-001"],
        "deviation": {
            "kind": "longer_message",
            "proposed_value": 80,
            "reasoning": "owner writes long posts",
            "expected_effect": "more context",
            "cost": "none",
            "risk": "lower reply rate",
        },
    }
    result = run(FakeLLM({"copywriter.write": draft}), case_input("cw-001"))
    (pd,) = result.proposed_decisions
    assert pd.default_key == "content.max_words.whatsapp" and pd.proposed_value == 80
    assert result.output["decision"] == "propose_deviation"
    assert result.output["message"]["word_count"] < 60  # still the default length


def test_deviation_covered_by_an_approved_policy_is_not_proposed_again() -> None:
    eff = defaults({"jab3.form": ("voice_note", "pol-7")})
    result = run(FakeLLM({"copywriter.write": CANNED["cw-017"]}), case_input("cw-017"), eff=eff)
    assert result.proposed_decisions == []
    assert result.output["decision"] == "write"
    assert result.output["applied"] == [
        {"kind": "voice_note", "default_key": "jab3.form", "value": "voice_note", "policy_id": "pol-7"}
    ]


def test_a_move_that_breaks_a_locked_rule_is_never_proposed() -> None:
    draft = {
        **CANNED["cw-018"],
        "deviation": {"kind": "personal_video_outside_jab2", "reasoning": "loves video"},
    }
    result = run(FakeLLM({"copywriter.write": draft}), case_input("cw-018"))
    assert result.proposed_decisions == [] and result.output["decision"] == "write"
    assert "http" not in result.output["message"]["body"]
    assert any(log.choice.startswith("not proposed") for log in result.logged_decisions)


def test_applied_proposal_lands_in_the_gate4_queue(session, clock) -> None:
    from paralax.agents.base import apply_result
    from paralax.db.models import Approval, Decision
    from paralax.orchestrator import queue
    from tests.guardrails.builders import build_world

    w = build_world(session, clock)
    result = run(FakeLLM({"copywriter.write": CANNED["cw-016"]}), case_input("cw-016"))
    job = queue.enqueue(
        session,
        kind="agent.copywriter",
        idempotency_key="cw-dev-1",
        lead_id=w.lead.id,
        campaign_id=w.campaign.id,
        clock=clock,
    )
    out = apply_result(session, result, agent="copywriter", job=job, clock=clock, defaults=defaults())
    (pending,) = out["decisions"]["pending"]
    d = session.get(Decision, pending)
    assert d.default_key == "deviation.personal_video_outside_jab2" and d.status == "pending"
    assert d.expected_effect and d.risk and d.evidence_finding_ids == ["f1", "i1"]
    assert session.query(Approval).filter_by(kind="decision", subject_id=d.id).count() == 1
