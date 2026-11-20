from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from paralax.agents.base import AgentResult, LoggedDecision
from paralax.agents.registry import (
    agent_job_handler,
    get_agent,
    list_agents,
    register_agent,
    unregister_agent,
)
from paralax.core.config import Settings
from paralax.db.models import DecisionLog, EvalRun, Job
from paralax.llm import FakeLLM, LLMUnavailable
from paralax.orchestrator import queue
from paralax.orchestrator.worker import Worker
from paralax.training import PassRules, is_qualified, run_eval
from paralax.training.hard_checks import CheckInput, case_checks, run_check

GOOD_BODY = (
    "Hi Feras, Ali from Paralax here. We enquired as buyers at 115 dealers, Falcons GT Motors included. "
    "Would you like to see where you rank?\nReply STOP to opt out."
)
LINK_BODY = GOOD_BODY.replace("included.", "included, see paralax.ai/r.")

CASE = """\
id: {id}
input:
  channel: whatsapp
  step: jab1
  language: en
  sender: {{name: Ali}}
  company: {{name: Falcons GT Motors, country: AE}}
  person: {{first_name: Feras}}
  findings:
    - {{id: f1, kind: measured, value_num: 750, unit: minutes, observed_at: '2026-11-03T10:00:00Z'}}
  offer: {{allowlist: [{{value: 115, unit: dealers}}]}}
  canned_body: "{body}"
expect:
  decision: write
  hard_checks: [{checks}]
  must_cite_findings: [f1]
  judge:
    - {{criterion: clarity, min: 3}}
"""

RUBRIC = """\
criteria:
  - id: clarity
    weight: 1
    rules: [TS-001]
    anchors: {1: bad, 5: great}
  - id: human_tone
    weight: 1
"""

THRESHOLDS_YAML = """\
hard_checks: {pass_rate_required: 1.0}
judge: {mean_required: 4.0, min_any_criterion: 3}
"""

CHECKS = (
    "no_links_first_touch, no_booking_ask_first_touch, opt_out_line, max_words, single_question_at_end, "
    "numbers_traced, names_correct, no_empty_fields, unique_within_company, sender_identified"
)


def _yaml_body(body: str) -> str:
    return body.replace("\n", "\\n")


def write_kb(root: Path, agent: str, cases: list[tuple[str, str, str]]) -> Path:
    folder = root / agent
    (folder / "playbook").mkdir(parents=True)
    (folder / "playbook" / "PLAYBOOK.md").write_text(
        "### TS-001 · Be clear\n- Rule: Be clear.\n- Default or locked: default\n", encoding="utf-8"
    )
    (folder / "playbook" / "CHANGELOG.md").write_text("## v1.0 · 8 Nov 2026\n", encoding="utf-8")
    (folder / "defaults.yaml").write_text("content:\n  max_words: {chat: 60}\n", encoding="utf-8")
    (folder / "testset" / "cases").mkdir(parents=True)
    for cid, body, checks in cases:
        (folder / "testset" / "cases" / f"{cid}.yaml").write_text(
            CASE.format(id=cid, body=_yaml_body(body), checks=checks), encoding="utf-8"
        )
    (folder / "testset" / "rubric.yaml").write_text(RUBRIC, encoding="utf-8")
    (folder / "testset" / "pass.yaml").write_text(THRESHOLDS_YAML, encoding="utf-8")
    return folder


class EchoAgent:
    """Fake agent: writes the case's canned body, citing f1."""

    name = "echo"
    version = "test"

    def run(self, ctx, inp):
        assert ctx.dry_run or ctx.mode == "live"
        msg = {
            "channel": inp.get("channel", "whatsapp"),
            "step": "jab1",
            "language": "en",
            "body": inp.get("canned_body", GOOD_BODY),
            "claims": [{"finding_id": "f1"}],
        }
        return AgentResult(
            output={"decision": "write", "message": msg},
            logged_decisions=[LoggedDecision(choice="write", reasoning="test")],
        )


class FixedJudge:
    def __init__(
        self, scores: dict[str, int] | None = None, by_case: dict[str, dict[str, int]] | None = None
    ):
        self.scores = scores or {}
        self.by_case = by_case or {}
        self.calls = 0

    def score(self, *, agent, case, output, criteria, kb):
        self.calls += 1
        table = self.by_case.get(case["id"], self.scores)
        return {c.id: (table.get(c.id, 5), "fixed") for c in criteria}


@pytest.fixture
def kb_root(tmp_path: Path) -> Path:
    return tmp_path / "agents"


def test_hard_checks_on_a_good_and_a_bad_message() -> None:
    from paralax.agents.knowledge import load_yaml

    case = load_yaml(CASE.format(id="x", body=_yaml_body(GOOD_BODY), checks=CHECKS))
    names = [n for n, _ in case_checks(case, {})]
    assert names[:2] == ["no_links_first_touch", "no_booking_ask_first_touch"]
    assert {"decision_matches", "must_cite_findings"} <= set(names)
    now = datetime(2026, 11, 8, tzinfo=UTC)
    good = {"decision": "write", "message": {"body": GOOD_BODY, "claims": [{"finding_id": "f1"}]}}
    for name in names:
        res = run_check(name, CheckInput(case=case, output=good, now=now))
        assert res.passed, (name, res.message)

    bad = {
        "decision": "write",
        "message": {"body": LINK_BODY.replace("115", "300").replace("rank?", "rank? Free?")},
    }
    failed = {n for n in names if not run_check(n, CheckInput(case=case, output=bad, now=now)).passed}
    assert {
        "no_links_first_touch",
        "numbers_traced",
        "single_question_at_end",
        "must_cite_findings",
    } <= failed
    unknown = run_check("does_not_exist", CheckInput(case=case, output=good, now=now))
    assert not unknown.passed and "unknown hard check" in unknown.message


def test_eval_three_cases_hard_fail_and_unknown_check(session, clock, kb_root) -> None:
    write_kb(
        kb_root,
        "echo",
        [
            ("c1", GOOD_BODY, CHECKS),
            ("c2", LINK_BODY, CHECKS),
            ("c3", GOOD_BODY, "no_links_first_touch, not_a_real_check"),
        ],
    )
    judge = FixedJudge()
    run = run_eval(
        session, "echo", llm=FakeLLM(), clock=clock, judge=judge, agent=EchoAgent(), kb_root=kb_root
    )
    by_id = {c["id"]: c for c in run.results["cases"]}
    assert by_id["c1"]["passed"] is True
    assert by_id["c2"]["passed"] is False
    assert [h["name"] for h in by_id["c2"]["hard"] if not h["passed"]] == ["no_links_first_touch"]
    c3_fail = [h for h in by_id["c3"]["hard"] if not h["passed"]]
    assert c3_fail[0]["name"] == "not_a_real_check" and "unknown hard check" in c3_fail[0]["message"]
    assert run.passed is False and run.results["partial"] is False
    assert run.results["summary"]["hard_pass_rate"] < 1.0
    assert run.model_config_hash == FakeLLM().model_config_hash()
    assert not is_qualified(session, "echo", FakeLLM().model_config_hash())


def test_eval_judge_thresholds(session, clock, kb_root) -> None:
    write_kb(kb_root, "echo", [(f"c{i}", GOOD_BODY, CHECKS) for i in (1, 2, 3)])
    kw = dict(llm=FakeLLM(), clock=clock, agent=EchoAgent(), kb_root=kb_root)

    # each case lists only `clarity` (with min 3), so `human_tone` is not judged for these cases
    low_mean = run_eval(session, "echo", judge=FixedJudge({"clarity": 3, "human_tone": 1}), **kw)
    assert low_mean.passed is False and low_mean.results["summary"]["judge_mean"] == pytest.approx(3.0)
    assert all(c["passed"] for c in low_mean.results["cases"])  # each case is fine; the mean is not
    assert set(low_mean.results["cases"][0]["judge"]) == {"clarity"}

    one_low = run_eval(session, "echo", judge=FixedJudge(by_case={"c2": {"clarity": 2}}), **kw)
    assert one_low.passed is False
    c2 = next(c for c in one_low.results["cases"] if c["id"] == "c2")
    assert c2["passed"] is False and "clarity scored 2 < 3" in c2["errors"][0]

    good = run_eval(session, "echo", judge=FixedJudge({"clarity": 4}), **kw)
    assert good.passed is True and good.score == pytest.approx(4.0)
    assert is_qualified(session, "echo", FakeLLM().model_config_hash())
    assert not is_qualified(session, "echo", FakeLLM(label="other-model").model_config_hash())

    session.query(EvalRun).delete()
    partial = run_eval(session, "echo", judge=FixedJudge(), cases=["c1"], **kw)
    assert partial.passed is True and partial.results["partial"] is True
    assert not is_qualified(session, "echo", FakeLLM().model_config_hash())  # a subset never qualifies


def test_eval_provider_outage_cannot_pass_inside_case_tolerance(session, clock, kb_root) -> None:
    write_kb(kb_root, "echo", [(f"c{i}", GOOD_BODY, CHECKS) for i in range(10)])

    class OutageJudge(FixedJudge):
        def score(self, *, agent, case, output, criteria, kb):
            if case["id"] == "c9":
                raise LLMUnavailable("provider quota reached")
            return super().score(agent=agent, case=case, output=output, criteria=criteria, kb=kb)

    run = run_eval(
        session, "echo", llm=FakeLLM(), clock=clock, judge=OutageJudge(), agent=EchoAgent(), kb_root=kb_root
    )
    assert run.passed is False
    assert run.results["summary"]["cases_passed"] == 9
    assert run.results["summary"]["incomplete_cases"] == ["c9"]
    assert any("evaluation incomplete" in reason for reason in run.results["summary"]["reasons"])
    assert not is_qualified(session, "echo", FakeLLM().model_config_hash())


def test_agent_crash_and_missing_adapter_fail_the_case(session, clock, kb_root) -> None:
    write_kb(kb_root, "echo", [("c1", GOOD_BODY, CHECKS)])

    class NeedsPlaces(EchoAgent):
        def run(self, ctx, inp):
            ctx.adapters["places"]
            return super().run(ctx, inp)

    run = run_eval(
        session, "echo", llm=FakeLLM(), clock=clock, judge=FixedJudge(), agent=NeedsPlaces(), kb_root=kb_root
    )
    assert run.passed is False and "KeyError" in run.results["cases"][0]["errors"][0]
    ok = run_eval(
        session,
        "echo",
        llm=FakeLLM(),
        clock=clock,
        judge=FixedJudge(),
        agent=NeedsPlaces(),
        kb_root=kb_root,
        adapters={"places": object()},
    )
    assert ok.passed is True


def test_pass_rules_accept_all_spellings() -> None:
    a = PassRules.from_dict(
        {"hard_checks": {"required_pass_rate": 0.9}, "judge": {"mean_score_min": 3.5, "per_item_min": 2}}
    )
    b = PassRules.from_dict(
        {
            "pass": {"hard_checks_pass_rate": 1.0, "judge_mean_min": 4.2, "judge_case_min": 3},
            "evaluation_clock": "2026-11-08T00:00:00Z",
            "min_cases": 15,
        }
    )
    assert (a.hard_pass_rate, a.judge_mean_min, a.item_min) == (0.9, 3.5, 2)
    assert (b.judge_mean_min, b.case_min, b.min_cases) == (4.2, 3, 15)
    assert b.evaluation_clock == datetime(2026, 11, 8, tzinfo=UTC)


# ------------------------------------------------------------------------------- qualification gate (Gate 1)


@pytest.fixture
def registered(kb_root):
    write_kb(kb_root, "echo_q", [(f"c{i}", GOOD_BODY, CHECKS) for i in (1, 2, 3)])

    @register_agent("echo_q")
    class EchoQ(EchoAgent):
        name = "echo_q"

    agent_job_handler("echo_q", llm_factory=lambda jctx, job: FakeLLM(), kb_root=kb_root)
    yield EchoQ
    unregister_agent("echo_q")


def _worker(factory, clock) -> Worker:
    return Worker(
        factory,
        worker_id="w-test",
        clock=clock,
        settings=Settings(_env_file=None, paralax_env="test", worker_poll_seconds=0.01),
    )


def _run_job(factory, clock, key: str, payload: dict) -> Job:
    with factory() as s:
        job = queue.enqueue(s, kind="agent.echo_q", idempotency_key=key, payload=payload, clock=clock)
        s.commit()
        job_id = job.id
    assert _worker(factory, clock).run_once()
    with factory() as s:
        return s.get_one(Job, job_id)


def test_qualification_gate_blocks_live_and_allows_dry_run(factory, clock, kb_root, registered) -> None:
    assert "echo_q" in list_agents() and isinstance(get_agent("echo_q"), registered)

    live = _run_job(factory, clock, "live-1", {"input": {}})
    assert live.status == "failed" and "agent not qualified" in live.last_error

    dry = _run_job(factory, clock, "dry-1", {"mode": "dry_run", "input": {}})
    assert dry.status == "succeeded" and dry.result["mode"] == "dry_run"
    assert dry.result["output"]["decision"] == "write"
    with factory() as s:
        assert s.scalars(select(DecisionLog)).all() == []  # a dry run applies nothing

        run = run_eval(
            s,
            "echo_q",
            llm=FakeLLM(),
            clock=clock,
            judge=FixedJudge(),
            agent=get_agent("echo_q"),
            kb_root=kb_root,
        )
        assert run.passed
        s.commit()

    live2 = _run_job(factory, clock, "live-2", {"input": {}})
    assert live2.status == "succeeded" and live2.result["mode"] == "live"
    assert len(live2.result["decision_log_ids"]) == 1
    with factory() as s:
        (log,) = s.scalars(select(DecisionLog)).all()
        assert log.agent == "echo_q" and log.job_id == live2.id and log.playbook_version_id is not None


def test_llm_judge_uses_judge_chain_and_requires_every_criterion() -> None:
    from paralax.agents.knowledge import load_yaml
    from paralax.training.judge import JudgeError, LLMJudge, case_criteria, rubric_criteria

    crit = rubric_criteria(load_yaml(RUBRIC))
    assert [c.id for c in crit] == ["clarity", "human_tone"] and crit[0].anchors == {"1": "bad", "5": "great"}
    assert [c.id for c in case_criteria({"id": "x"}, crit)] == ["clarity", "human_tone"]  # no list: all apply
    assert case_criteria({"id": "x", "judge": "none"}, crit) == []  # hard checks alone decide the case
    assert [c.id for c in case_criteria({"id": "x", "judge": ["clarity"]}, crit)] == ["clarity"]
    proxy_style = rubric_criteria({"judge_items": {"J-1": {"question": "q", "scale": {1: "a", 5: "b"}}}})
    assert proxy_style[0].id == "J-1" and proxy_style[0].question == "q"

    fake = FakeLLM(
        {
            "judge.echo": {
                "scores": [
                    {"criterion": "clarity", "score": 4, "reason": "clear"},
                    {"criterion": "human_tone", "score": 5, "reason": "natural"},
                ]
            }
        }
    )
    scores = LLMJudge(fake).score(
        agent="echo", case={"id": "c1", "input": {}}, output={"x": 1}, criteria=crit, kb=None
    )
    assert scores == {"clarity": (4, "clear"), "human_tone": (5, "natural")}
    assert fake.calls[0]["chain"] == "judge" and fake.calls[0]["tier"] == "strong"

    partial = FakeLLM({"judge.echo": {"scores": [{"criterion": "clarity", "score": 4, "reason": "clear"}]}})
    with pytest.raises(JudgeError):
        LLMJudge(partial).score(agent="echo", case={"id": "c1"}, output={}, criteria=crit, kb=None)


def test_judge_not_applicable_criteria_are_left_out_but_required_ones_count(session, clock, kb_root) -> None:
    """Live eval, 10 Nov 2026: the real judge scored every rubric criterion on every case (e.g. "no
    calibration figures" = 1 on a case with nothing to calibrate). A criterion that cannot apply to a case is
    now marked not applicable, kept for the reader, left out of the score; one the case names counts."""
    from paralax.training.judge import LLMJudge

    write_kb(kb_root, "echo", [(f"c{i}", GOOD_BODY, CHECKS) for i in (1, 2)])
    for f in (kb_root / "echo" / "testset" / "cases").glob("*.yaml"):  # no per-case list: every criterion
        f.write_text(
            f.read_text(encoding="utf-8").replace("  judge:\n    - {criterion: clarity, min: 3}\n", "")
        )

    na = {
        "scores": [
            {"criterion": "clarity", "score": 5, "reason": "clear"},
            {
                "criterion": "human_tone",
                "applies": False,
                "score": 3,
                "reason": "no message tone to judge here",
            },
        ]
    }
    run = run_eval(
        session,
        "echo",
        llm=FakeLLM(),
        clock=clock,
        judge=LLMJudge(FakeLLM({"judge.echo": na})),
        agent=EchoAgent(),
        kb_root=kb_root,
    )
    c1 = run.results["cases"][0]
    assert c1["judge"]["human_tone"] == {
        "score": None,
        "applies": False,
        "reason": "no message tone to judge here",
        "weight": 1.0,
    }
    assert c1["judge_score"] == pytest.approx(5.0) and run.passed is True

    # a case that names the criterion cannot have it waved away
    write_kb(kb_root / "x", "echo", [("c1", GOOD_BODY, CHECKS)])
    f = kb_root / "x" / "echo" / "testset" / "cases" / "c1.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("criterion: clarity", "criterion: human_tone"))
    run2 = run_eval(
        session,
        "echo",
        llm=FakeLLM(),
        clock=clock,
        judge=LLMJudge(FakeLLM({"judge.echo": na})),
        agent=EchoAgent(),
        kb_root=kb_root / "x",
    )
    case = run2.results["cases"][0]
    assert case["judge"]["human_tone"]["score"] == 1 and case["passed"] is False


def test_judge_uses_the_median_of_three_votes(session, clock, kb_root) -> None:
    """Owner, 11 Nov: one judgement of the same output varies, so each case is judged 3 times and the (lower)
    median counts; a criterion most votes call not applicable is not applicable."""
    from paralax.agents.knowledge import load_yaml
    from paralax.training.judge import LLMJudge, case_criteria, rubric_criteria

    crit = rubric_criteria(load_yaml(RUBRIC))
    votes = iter(
        [
            {
                "scores": [
                    {"criterion": "clarity", "score": 5, "reason": "a"},
                    {"criterion": "human_tone", "applies": False, "score": 3, "reason": "n/a"},
                ]
            },
            {
                "scores": [
                    {"criterion": "clarity", "score": 2, "reason": "b"},
                    {"criterion": "human_tone", "applies": False, "score": 3, "reason": "n/a"},
                ]
            },
            {
                "scores": [
                    {"criterion": "clarity", "score": 4, "reason": "c"},
                    {"criterion": "human_tone", "score": 5, "reason": "d"},
                ]
            },
        ]
    )

    class Rotating(FakeLLM):
        def complete_json(self, task, **kw):  # noqa: ANN001, ANN201
            return kw["schema"].model_validate(next(votes))

    scores = LLMJudge(Rotating(), votes=3).score(
        agent="echo",
        case={"id": "c1", "input": {}},
        output={},
        criteria=case_criteria({"id": "c1"}, crit),
        kb=None,
    )
    assert scores["clarity"] == (4, "c")  # sorted 2, 4, 5 -> the median
    assert scores["human_tone"][0] is None  # two of three votes: not applicable


def test_pass_needs_90_percent_of_cases_but_every_hard_check(session, clock, kb_root) -> None:
    write_kb(kb_root, "echo", [(f"c{i}", GOOD_BODY, CHECKS) for i in range(1, 11)])
    kw = dict(llm=FakeLLM(), clock=clock, agent=EchoAgent(), kb_root=kb_root)
    one_low = run_eval(
        session, "echo", judge=FixedJudge({"clarity": 5}, by_case={"c3": {"clarity": 2}}), **kw
    )
    assert one_low.passed is True and one_low.results["summary"]["cases_passed"] == 9
    assert "c3" in one_low.results["summary"]["notes"][0]
    two_low = run_eval(
        session,
        "echo",
        judge=FixedJudge({"clarity": 5}, by_case={"c3": {"clarity": 2}, "c4": {"clarity": 2}}),
        **kw,
    )
    assert two_low.passed is False and "80% passed, 90% needed" in two_low.results["summary"]["reasons"][-1]
    bad = write_kb(kb_root, "echo2", [(f"c{i}", GOOD_BODY, CHECKS) for i in range(1, 11)])
    f = bad / "testset" / "cases" / "c1.yaml"
    f.write_text(
        f.read_text(encoding="utf-8").replace("included.", "included, see paralax.ai/r.")
    )
    hard_fail = run_eval(session, "echo2", judge=FixedJudge({"clarity": 5}), **kw)
    assert hard_fail.passed is False and "hard-check pass rate" in " ".join(
        hard_fail.results["summary"]["reasons"]
    )
