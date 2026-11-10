"""Agent 12: the Analyst. Shows what is happening in every campaign (KPI cards for all 12 agents, the funnel,
cost per meeting, decision quality), finds the weakest link when RESULTS call for it, and proposes one change
through Gate 4.

Inputs:
- the test set (``testset/cases``): ``run_case`` in ``engine.py`` (deterministic; the LLM judge grades it);
- live job ``agent.analyst``: ``{"campaign_id": ..., "owner_request": bool}``: a review now (the owner asks).
  Like every agent job it passes the qualification gate first (no passing eval of this playbook for the model
  in use -> ``Permanent("agent not qualified")``). The after-run hook stores snapshots and the review.
- job ``analyst.review`` (``review.py``): queued hourly by the scheduler; reviews ONLY on a result trigger.

Locked, whatever a KPI would gain: every number traces to events (AN-001), missing events are
``not_measurable`` (AN-011), never a review on a date (AN-037), at most one proposal of one variable
(AN-040), only through Gate 4 (AN-041), never a locked rule, guardrail or owner switch (AN-042), no winner
outside a completed pre-registered test (AN-030, AN-046, AN-049), no uncorrected peeking (AN-047), harm
stops a
test (AN-048).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from paralax.agents.analyst import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.analyst import engine as en
from paralax.agents.base import AgentContext, AgentResult, LoggedDecision
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.registry import register_after_hook, register_agent
from paralax.orchestrator.errors import Permanent

AGENT = "analyst"


def defaults_sha256(d: EffectiveDefaults) -> str:
    blob = json.dumps({"base": d.base, "policies": d.policies}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


@register_agent(AGENT)
class Analyst:
    name = AGENT
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("campaign_id") and ctx.session is not None:
            return self._run_live(ctx, inp)
        if inp.get("campaign_id") and not isinstance(inp.get("campaign"), Mapping):
            raise Permanent("analyst: a live review needs a database session")
        out = en.run_case(inp, ctx.defaults)
        out["version"] = {
            "playbook": ctx.knowledge.version.lstrip("v") if ctx.knowledge else "",
            "defaults_sha256": defaults_sha256(ctx.defaults),
        }
        trig = out.get("trigger") or {}
        logged = [
            LoggedDecision(
                choice=(
                    f"review={out['review_triggered']} ({trig.get('kind')}); weakest "
                    f"{(out.get('weakest_link') or {}).get('agent')}; proposals {len(out['proposals'])}"
                ),
                options_considered=[p.get("default_key") for p in out["proposals"]]
                + list(out["deferred_ideas"]),
                reasoning=str(out.get("text") or "")[:4000],
                confidence=1.0,
            )
        ]
        return AgentResult(output=out, logged_decisions=logged)

    def _run_live(self, ctx: AgentContext, inp: Mapping[str, Any]) -> AgentResult:
        from paralax.agents.analyst import kpis as live
        from paralax.agents.analyst.review import build_review

        cid = str(inp["campaign_id"])
        measured = live.campaign_kpis(ctx.session, cid, now=ctx.clock.now(), d=ctx.defaults)
        trig = [{"kind": "owner_request", "ref": "owner"}] if inp.get("owner_request", True) else []
        review = build_review(measured, trig, snapshot_ids={}, d=ctx.defaults)
        return AgentResult(
            output={"mode": "live", "campaign_id": cid, "review": review},
            logged_decisions=[
                LoggedDecision(
                    choice="owner review: weakest "
                    + str((review.get("weakest_link") or {}).get("agent") or "none"),
                    reasoning=str(review.get("text") or "")[:4000],
                    confidence=1.0,
                )
            ],
        )


def _after(jctx: Any, job: Any, result: AgentResult, applied: dict[str, Any]) -> dict[str, Any]:
    """A qualified owner-requested review: store snapshots and the review, and send its one proposal to Gate 4
    (the same path as the triggered review)."""
    from paralax.agents.analyst.review import review_campaign

    out = result.output or {}
    if out.get("mode") != "live":
        return {}
    return review_campaign(
        jctx.session,
        str(out["campaign_id"]),
        clock=jctx.clock,
        qualified=True,
        owner_request=True,
        job_id=job.id,
    )


register_after_hook(AGENT, _after)
