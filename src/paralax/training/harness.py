"""The eval harness: run an agent over its test set, grade it, store an ``EvalRun``.

Per case: the agent runs in dry-run mode (no session, so it cannot write; adapters are the fakes given, and a
capability with no fake raises, failing the case), then the hard checks, then the LLM judge. A case passes
when it ran, every applicable hard check passed, and its judge scores meet the per-case and pass.yaml
minimums. The run passes per pass.yaml: hard-check pass rate (default 100%), judge mean, no item / case
below the minimum, minimum case count, and every case passing. A run over a subset of cases is stored as
``partial`` and never qualifies the agent.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import AdapterLookup, Agent, AgentContext, AgentResult
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase, active_playbook_version, register_version
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import EvalRun
from paralax.llm.errors import LLMBudgetExceeded, LLMUnavailable
from paralax.training.hard_checks import CheckInput, case_checks, run_check
from paralax.training.judge import (
    Judge,
    LLMJudge,
    case_criteria,
    case_required_criteria,
    rubric_criteria,
)


def _first(*values: Any, default: Any = None) -> Any:
    for v in values:
        if v is not None:
            return v
    return default


def _get(d: Any, key: str) -> Any:
    return d.get(key) if isinstance(d, Mapping) else None


@dataclass
class PassRules:
    hard_pass_rate: float = 1.0
    case_pass_rate: float = 0.9  # owner decision 11 Nov: pass with at least 90% of cases passing
    judge_mean_min: float | None = 4.0
    item_min: float | None = None
    case_min: float | None = None
    min_cases: int | None = None
    evaluation_clock: datetime | None = None

    @classmethod
    def from_dict(cls, d: Mapping[str, Any] | None) -> PassRules:
        """Accepts the key spellings the research sprints used (pass_rate_required / required_pass_rate /
        hard_checks_pass_rate; mean_required / mean_score_min / judge_mean_min; min_any_criterion /
        per_item_min; judge_case_min; min_cases)."""
        d = d or {}
        p, h, j = _get(d, "pass") or {}, _get(d, "hard_checks") or {}, _get(d, "judge") or {}
        clock = _get(d, "evaluation_clock")
        if isinstance(clock, str):
            clock = datetime.fromisoformat(clock.replace("Z", "+00:00"))
        if isinstance(clock, datetime) and clock.tzinfo is None:
            clock = clock.replace(tzinfo=UTC)
        mean = _first(
            _get(p, "judge_mean_min"),
            _get(j, "mean_required"),
            _get(j, "mean_score_min"),
            _get(d, "judge_mean_min"),
            default=4.0,
        )
        return cls(
            hard_pass_rate=float(
                _first(
                    _get(p, "hard_checks_pass_rate"),
                    _get(h, "pass_rate_required"),
                    _get(h, "required_pass_rate"),
                    _get(d, "hard_checks_pass_rate"),
                    default=1.0,
                )
            ),
            case_pass_rate=float(_first(_get(p, "case_pass_rate"), _get(d, "case_pass_rate"), default=0.9)),
            judge_mean_min=float(mean) if mean is not None else None,
            item_min=_first(_get(j, "min_any_criterion"), _get(j, "per_item_min"), _get(p, "judge_item_min")),
            case_min=_first(_get(p, "judge_case_min"), _get(d, "judge_case_min")),
            min_cases=_first(_get(d, "min_cases"), _get(p, "min_cases")),
            evaluation_clock=clock if isinstance(clock, datetime) else None,
        )


AdaptersArg = Mapping[str, Any] | Callable[[Mapping[str, Any]], Mapping[str, Any]] | None


def _select_cases(kb: KnowledgeBase, cases: Iterable[Any] | None) -> tuple[list[dict[str, Any]], bool]:
    if cases is None:
        return list(kb.cases), False
    wanted = list(cases)
    if wanted and all(isinstance(c, Mapping) for c in wanted):
        return [dict(c) for c in wanted], True
    ids = {str(c) for c in wanted}
    return [c for c in kb.cases if str(c.get("id")) in ids], True


def _eval_case(
    *,
    case: dict[str, Any],
    agent: Agent,
    agent_name: str,
    kb: KnowledgeBase,
    llm: Any,
    judge: Judge,
    clock: Clock,
    now: datetime,
    adapters: AdaptersArg,
    rules: PassRules,
    criteria_all: list[Any],
) -> dict[str, Any]:
    cr: dict[str, Any] = {
        "id": case.get("id"),
        "file": case.get("_file"),
        "errors": [],
        "hard": [],
        "judge": {},
    }
    if case.get("_load_error"):
        cr["errors"].append("the case file could not be parsed")
        cr["passed"] = False
        return cr
    bound = adapters(case) if callable(adapters) else adapters
    ctx = AgentContext(
        session=None,
        clock=clock,
        settings=None,
        campaign_id=None,
        job_id=None,
        adapters=bound if isinstance(bound, AdapterLookup) else AdapterLookup(bound or {}),
        llm=llm,
        knowledge=kb,
        defaults=EffectiveDefaults(agent=agent_name, base=dict(kb.defaults)),
        agent_name=agent_name,
        mode="dry_run",
    )
    try:
        result = agent.run(ctx, dict(case.get("input") or {}))
        if not isinstance(result, AgentResult):
            raise TypeError(f"agent returned {type(result).__name__}, not AgentResult")
    except Exception as exc:  # noqa: BLE001 - a crashing agent fails the case, the run goes on
        cr["errors"].append(f"agent raised {type(exc).__name__}: {exc}"[:500])
        if isinstance(exc, (LLMUnavailable, LLMBudgetExceeded)):
            cr["incomplete"] = True
        cr["passed"] = False
        return cr
    output = dict(result.output or {})
    cr["output"] = output

    for name, params in case_checks(case, kb.rubric):
        res = run_check(
            name,
            CheckInput(case=case, output=output, now=now, params=params, result=result),
            agent=agent_name,
        )
        cr["hard"].append(res.as_dict())

    criteria = case_criteria(case, criteria_all)
    applies_to = kb.rubric.get("applies_to_decision")
    if applies_to and output.get("decision") not in (None, applies_to):
        criteria = []
    case_score = None
    if criteria:
        try:
            scores = judge.score(agent=agent_name, case=case, output=output, criteria=criteria, kb=kb)
            required = case_required_criteria(case)
            applied = []
            for c in criteria:
                s, reason = scores[c.id]
                if s is None and c.id in required:
                    # the case itself lists this criterion: it applies, whatever the judge said
                    s, reason = 1, f"judge called a criterion this case requires not applicable: {reason}"
                floor = max(x for x in (c.min, rules.item_min, 0) if x is not None)
                if s is None:  # not applicable to this case: shown to the reader, left out of the score
                    cr["judge"][c.id] = {
                        "score": None,
                        "applies": False,
                        "reason": reason,
                        "weight": c.weight,
                    }
                    continue
                applied.append((c, s))
                cr["judge"][c.id] = {"score": s, "reason": reason, "min": floor or None, "weight": c.weight}
                if s < floor:
                    cr["errors"].append(f"judge: {c.id} scored {s} < {floor}")
            if applied:
                total_w = sum(c.weight for c, _ in applied) or 1.0
                case_score = sum(s * c.weight for c, s in applied) / total_w
        except Exception as exc:  # noqa: BLE001
            cr["errors"].append(f"judge failed: {type(exc).__name__}: {exc}"[:500])
            cr["incomplete"] = True
    cr["judge_score"] = case_score
    if case_score is not None and rules.case_min is not None and case_score < float(rules.case_min):
        cr["errors"].append(f"judge: case score {case_score:.2f} < {rules.case_min}")
    hard_failed = [h for h in cr["hard"] if not h["passed"]]
    cr["passed"] = not hard_failed and not cr["errors"]
    return cr


def run_eval(
    session: Session,
    agent_name: str,
    *,
    llm: Any,
    clock: Clock,
    cases: Iterable[Any] | None = None,
    judge: Judge | None = None,
    agent: Agent | None = None,
    kb: KnowledgeBase | None = None,
    kb_root: Any = None,
    adapters: AdaptersArg = None,
) -> EvalRun:
    """Evaluate ``agent_name`` on its test set and store the EvalRun (added and flushed, not committed)."""
    from paralax.agents.registry import get_agent

    kb = kb or KnowledgeBase.load(agent_name, kb_root)
    agent = agent or get_agent(agent_name)
    pv = register_version(session, kb, clock)
    judge = judge or LLMJudge(llm)
    rules = PassRules.from_dict(kb.pass_rules)
    now = rules.evaluation_clock or clock.now()
    selected, partial = _select_cases(kb, cases)
    criteria_all = rubric_criteria(kb.rubric)

    case_results = [
        _eval_case(
            case=c,
            agent=agent,
            agent_name=agent_name,
            kb=kb,
            llm=llm,
            judge=judge,
            clock=clock,
            now=now,
            adapters=adapters,
            rules=rules,
            criteria_all=criteria_all,
        )
        for c in selected
    ]
    hard = [h for cr in case_results for h in cr["hard"]]
    hard_rate = (sum(1 for h in hard if h["passed"]) / len(hard)) if hard else 1.0
    judged = [cr["judge_score"] for cr in case_results if cr.get("judge_score") is not None]
    judge_mean = sum(judged) / len(judged) if judged else None

    reasons: list[str] = []
    if not selected:
        reasons.append("no test cases")
    if rules.min_cases is not None and len(selected) < int(rules.min_cases) and not partial:
        reasons.append(f"{len(selected)} cases < min_cases {rules.min_cases}")
    if hard_rate < rules.hard_pass_rate:
        reasons.append(f"hard-check pass rate {hard_rate:.2%} < {rules.hard_pass_rate:.0%}")
    if judge_mean is not None and rules.judge_mean_min is not None and judge_mean < rules.judge_mean_min:
        reasons.append(f"judge mean {judge_mean:.2f} < {rules.judge_mean_min}")
    failed_cases = [cr["id"] for cr in case_results if not cr["passed"]]
    incomplete_cases = [cr["id"] for cr in case_results if cr.get("incomplete")]
    if incomplete_cases:
        affected = ", ".join(map(str, incomplete_cases))
        reasons.append(f"evaluation incomplete: model or judge unavailable in {affected}")
    notes: list[str] = []
    if failed_cases:
        passing = (len(selected) - len(failed_cases)) / len(selected) if selected else 0.0
        if passing < rules.case_pass_rate:
            reasons.append(
                f"failed cases: {', '.join(map(str, failed_cases))} ({passing:.0%} passed, "
                f"{rules.case_pass_rate:.0%} needed)"
            )
        else:
            notes.append(
                f"within the {rules.case_pass_rate:.0%} tolerance: {', '.join(map(str, failed_cases))}"
            )
    passed = not reasons

    summary = {
        "cases": len(selected),
        "cases_passed": len(selected) - len(failed_cases),
        "incomplete_cases": incomplete_cases,
        "hard_checks": len(hard),
        "hard_pass_rate": hard_rate,
        "judge_mean": judge_mean,
        "passed": passed,
        "reasons": reasons,
        "notes": notes,
    }
    run = EvalRun(
        agent=agent_name,
        playbook_version_id=pv.id,
        model_config_hash=llm.model_config_hash(),
        score=float(judge_mean if judge_mean is not None else hard_rate * 5),
        passed=passed,
        results={
            "summary": summary,
            "partial": partial,
            "playbook_version": pv.version,
            "content_hash": kb.content_hash,
            "pass_rules": {
                k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in asdict(rules).items()
            },
            "cases": case_results,
        },
        run_at=clock.now(),
    )
    session.add(run)
    session.flush()
    record_event(
        session,
        entity_type="eval_run",
        entity_id=run.id,
        type="eval.completed",
        actor_type="system",
        actor_id=agent_name,
        payload={k: v for k, v in summary.items() if k != "reasons"} | {"playbook_version": pv.version},
        clock=clock,
    )
    return run


def is_qualified(session: Session, agent_name: str, model_config_hash: str) -> bool:
    """True when the agent's ACTIVE playbook version has a passing, full (non-partial) EvalRun for this
    model configuration (Gate 1 'agent qualified').

    Testing mode (owner, 10 Nov 2026): while the go-live hold is on, nothing reaches a real company, so
    agents may run before passing their real-model test; going live makes this check strict again."""
    from paralax.services.ops import is_held

    if is_held(session):
        return True
    pv = active_playbook_version(session, agent_name)
    if pv is None:
        return False
    runs = session.scalars(
        select(EvalRun).where(
            EvalRun.agent == agent_name,
            EvalRun.playbook_version_id == pv.id,
            EvalRun.model_config_hash == model_config_hash,
            EvalRun.passed.is_(True),
        )
    ).all()
    return any(not (r.results or {}).get("partial") for r in runs)
