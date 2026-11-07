"""Training harness: test-set evals, hard checks, the LLM judge and the qualification gate.

``cli_main(argv)`` backs ``paralax eval <agent> [--cases id,id]`` (wired in cli.py by its owner).
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys

from paralax.training.hard_checks import CheckInput, CheckResult, register_check, run_check
from paralax.training.harness import PassRules, is_qualified, run_eval
from paralax.training.judge import JudgeVerdict, LLMJudge


def _import_agent_module(agent: str) -> None:
    """Agents register themselves on import (``@register_agent``)."""
    for name in (f"paralax.agents.{agent}.agent", f"paralax.agents.{agent}"):
        try:
            importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name not in (name, name.rsplit(".", 1)[0]):
                raise


def cli_main(argv: list[str] | None = None) -> int:
    """Run an eval, commit the EvalRun, print a summary. Exit code 0 = passed, 1 = failed, 2 = error."""
    parser = argparse.ArgumentParser(prog="paralax eval", description="Evaluate an agent on its test set.")
    parser.add_argument("agent")
    parser.add_argument(
        "--cases", default="", help="comma-separated case ids (a partial run never qualifies)"
    )
    parser.add_argument("--json", action="store_true", help="print the full results as JSON")
    args = parser.parse_args(argv)

    from paralax.agents.registry import get_agent
    from paralax.core.clock import SystemClock
    from paralax.db.session import session_factory
    from paralax.llm import LLMClient

    _import_agent_module(args.agent)
    try:
        get_agent(args.agent)
    except KeyError as exc:
        print(f"error: {exc.args[0]}", file=sys.stderr)
        return 2
    clock = SystemClock()
    cases = [c.strip() for c in args.cases.split(",") if c.strip()] or None
    with session_factory()() as session:
        llm = LLMClient(session=session, clock=clock)
        run = run_eval(session, args.agent, llm=llm, clock=clock, cases=cases)
        session.commit()
        summary = run.results["summary"]
        if args.json:
            print(json.dumps(run.results, indent=1, default=str, ensure_ascii=False))
        else:
            print(
                f"{args.agent} {run.results['playbook_version']}: {'PASSED' if run.passed else 'FAILED'} "
                f"({summary['cases_passed']}/{summary['cases']} cases, hard checks "
                f"{summary['hard_pass_rate']:.0%}, judge mean {summary['judge_mean']})"
            )
            for r in summary["reasons"]:
                print(f"  - {r}")
        return 0 if run.passed else 1


__all__ = [
    "CheckInput",
    "CheckResult",
    "JudgeVerdict",
    "LLMJudge",
    "PassRules",
    "cli_main",
    "is_qualified",
    "register_check",
    "run_check",
    "run_eval",
]
