"""Brief Drafter: source-linked hypotheses only, never approved claims or campaign actions."""

from paralax.agents.base import AgentContext, AgentResult
from paralax.agents.brief_drafter import checks as _checks  # noqa: F401
from paralax.agents.brief_drafter.engine import draft_business
from paralax.agents.registry import register_agent


@register_agent("brief_drafter")
class BriefDrafter:
    name = "brief_drafter"
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict) -> AgentResult:
        return AgentResult(output=draft_business(ctx.llm, inp.get("inputs", {}), inp.get("sources", [])))
