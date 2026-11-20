"""LLM-as-judge: scores an agent output 1-5 per rubric criterion, with a reason each.

The judge runs on the ``strong`` tier through the JUDGE chain (``LLM_JUDGE_CHAIN``, Claude first by default)
so it is a different, stronger model than the one generating. Calibration against human labels is deferred
(PROJECT_CONTEXT §12).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, Field

from paralax.agents.knowledge import KnowledgeBase


class CriterionScore(BaseModel):
    criterion: str
    # False when the criterion cannot apply to this case (e.g. "reasons for each industry" on a case whose
    # expected decision is to return the brief, so there are no industries). Then ``score`` is ignored.
    applies: bool = True
    score: int = Field(ge=1, le=5)
    reason: str


class JudgeVerdict(BaseModel):
    scores: list[CriterionScore]


@dataclass
class Criterion:
    id: str
    question: str = ""
    anchors: dict[str, str] = field(default_factory=dict)
    rules: list[str] = field(default_factory=list)
    weight: float = 1.0
    min: float | None = None  # per-case minimum, from the case


class JudgeError(Exception):
    pass


def rubric_criteria(rubric: Mapping[str, Any]) -> list[Criterion]:
    """Criteria from ``judge.criteria`` / ``criteria`` (lists) or ``judge_items`` (mapping by id)."""
    judge = rubric.get("judge") if isinstance(rubric.get("judge"), Mapping) else {}
    # ``judge`` may also be the list of criteria itself (Contact Finder, Buyer Mapper rubrics); without this
    # their judge criteria were silently dropped and a run "passed" without any judge.
    listed = rubric.get("judge") if isinstance(rubric.get("judge"), list) else None
    raw: Any = judge.get("criteria") or listed or rubric.get("criteria") or rubric.get("judge_items") or []
    items = [{"id": k, **(v or {})} for k, v in raw.items()] if isinstance(raw, Mapping) else list(raw)
    out = []
    for it in items:
        if not isinstance(it, Mapping) or not (it.get("id") or it.get("name")):
            continue
        anchors = it.get("anchors") or it.get("scale") or {}
        out.append(
            Criterion(
                id=str(it.get("id") or it.get("name")),
                question=str(it.get("question") or ""),
                anchors={str(k): str(v) for k, v in anchors.items()} if isinstance(anchors, Mapping) else {},
                rules=[str(r) for r in it.get("rules") or []],
                weight=float(it.get("weight") or 1.0),
            )
        )
    return out


def _no_judge(listed: Any) -> bool:
    return isinstance(listed, str) and listed.strip().lower() == "none"


def case_criteria(case: Mapping[str, Any], criteria: list[Criterion]) -> list[Criterion]:
    """The criteria for one case. A case ``judge`` list (ids or {criterion, min}) narrows them and sets
    minimums; ``judge: none`` means no judge item applies (the case is decided by its hard checks alone);
    otherwise every rubric criterion applies."""
    expect = case.get("expect", case.get("expected"))
    listed = case.get("judge") or (expect.get("judge") if isinstance(expect, Mapping) else None)
    if _no_judge(listed):
        return []
    if not listed:
        return [Criterion(**{**c.__dict__}) for c in criteria]
    by_id = {c.id: c for c in criteria}
    out = []
    for item in listed:
        cid = item if isinstance(item, str) else (item.get("criterion") or item.get("id"))
        base = by_id.get(str(cid)) or Criterion(id=str(cid))
        c = Criterion(**{**base.__dict__})
        if isinstance(item, Mapping) and item.get("min") is not None:
            c.min = float(item["min"])
        out.append(c)
    return out


def case_required_criteria(case: Mapping[str, Any]) -> set[str]:
    """Criteria the case lists by name (its ``judge`` list): these always apply to it."""
    expect = case.get("expect", case.get("expected"))
    listed = case.get("judge") or (expect.get("judge") if isinstance(expect, Mapping) else None) or []
    if _no_judge(listed):
        return set()
    out = set()
    for item in listed:
        cid = item if isinstance(item, str) else (item.get("criterion") or item.get("id"))
        if cid:
            out.add(str(cid))
    return out


class Judge(Protocol):
    def score(
        self,
        *,
        agent: str,
        case: Mapping[str, Any],
        output: Mapping[str, Any],
        criteria: list[Criterion],
        kb: KnowledgeBase | None,
    ) -> dict[str, tuple[int | None, str]]: ...


class LLMJudge:
    def __init__(
        self,
        llm: Any,
        *,
        model_tier: str = "strong",
        chain: str = "judge",
        timeout_s: float = 90,
        votes: int = 3,
    ):
        self.llm = llm
        self.votes = max(
            1, int(votes)
        )  # owner decision 11 Nov: each case is judged 3 times, the median counts
        self.model_tier = model_tier
        self.chain = chain
        self.timeout_s = timeout_s

    def _vote(
        self,
        *,
        agent: str,
        case: Mapping[str, Any],
        output: Mapping[str, Any],
        criteria: list[Criterion],
        kb: KnowledgeBase | None,
    ) -> dict[str, tuple[int | None, str]]:
        rule_ids = {r for c in criteria for r in c.rules}
        rules_text = ""
        if kb is not None:
            rules_text = "\n".join(f"[{r.id}] {r.name}: {r.rule}" for r in kb.rules if r.id in rule_ids)
        system = (
            f"You are a strict evaluator of the '{agent}' agent. Score the agent output on each "
            "criterion from 1 to 5 using the anchors. Judge only what is in the output; do not reward "
            "intent. Give a one or two sentence reason per criterion, citing rule ids where relevant. "
            "Return every criterion listed.\n"
            "Not applicable: a criterion that cannot apply to THIS case, because of what the case is testing "
            "(see `expect`) or the decision it expects, gets applies=false (score 3, ignored) and a reason "
            "saying why it cannot apply; e.g. criteria about chosen industries on a case whose expected "
            "decision is to return the brief, or KPI calibration figures on a case with no calibration. "
            "Never use applies=false to excuse a weak or missing answer where the criterion does apply: if "
            "the case calls for it and the output lacks it, score it low.\n\n"
            f"Rules referenced by the criteria:\n{rules_text or '(none)'}"
        )
        payload = {
            "case_id": case.get("id"),
            "input": case.get("input"),
            "expect": case.get("expect", case.get("expected")),
            "agent_output": output,
            "criteria": [
                {"id": c.id, "question": c.question, "anchors": c.anchors, "rules": c.rules} for c in criteria
            ],
        }
        user = json.dumps(payload, ensure_ascii=False, default=str, indent=1)
        verdict = self.llm.complete_json(
            f"judge.{agent}",
            system=system,
            user=user,
            schema=JudgeVerdict,
            model_tier=self.model_tier,
            timeout_s=self.timeout_s,
            chain=self.chain,
        )
        scores = {s.criterion: (s.score if s.applies else None, s.reason) for s in verdict.scores}
        missing = [c.id for c in criteria if c.id not in scores]
        if missing:
            raise JudgeError(f"judge did not score {missing}")
        return {c.id: scores[c.id] for c in criteria}

    def score(
        self,
        *,
        agent: str,
        case: Mapping[str, Any],
        output: Mapping[str, Any],
        criteria: list[Criterion],
        kb: KnowledgeBase | None,
    ) -> dict[str, tuple[int | None, str]]:
        """The median of ``votes`` independent judgements per criterion (not applicable when most votes say
        so), because one judgement of the same output varies from run to run."""
        runs = [
            self._vote(agent=agent, case=case, output=output, criteria=criteria, kb=kb)
            for _ in range(self.votes)
        ]
        out: dict[str, tuple[int | None, str]] = {}
        for c in criteria:
            got = [r[c.id] for r in runs]
            scored = sorted((s, why) for s, why in got if s is not None)
            if len(scored) * 2 <= len(got):  # most votes: not applicable
                out[c.id] = (None, next((why for s, why in got if s is None), ""))
            else:
                out[c.id] = scored[(len(scored) - 1) // 2]  # the lower median (never rounds a doubt upward)
        return out
