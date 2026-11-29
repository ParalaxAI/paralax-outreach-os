"""Job handler ``chat.reply``: answer one owner chat message (services/agent_chat.py)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from paralax.db.models import ChatMessage, Job
from paralax.orchestrator.handlers import JobContext, handler

# Tests swap this for a FakeLLM factory: fn(job_ctx, job) -> LLM.
LLM_FACTORY: Callable[[JobContext, Job], Any] | None = None


def _llm(ctx: JobContext, job: Job) -> Any:
    if LLM_FACTORY is not None:
        return LLM_FACTORY(ctx, job)
    from paralax.llm import LLMClient

    return LLMClient(
        session=ctx.session,
        clock=ctx.clock,
        settings=ctx.settings,
        campaign_id=job.campaign_id,
        job_id=job.id,
    )


@handler("chat.reply")
def chat_reply(ctx: JobContext, job: Job) -> dict[str, Any]:
    from paralax.services.agent_chat import answer

    msg = ctx.session.get(ChatMessage, str((job.payload or {}).get("message_id", "")))
    if msg is None:
        return {"skipped": "message gone"}
    about = (job.payload or {}).get("about_company_id") or None
    return answer(ctx.session, msg, llm=_llm(ctx, job), clock=ctx.clock, about_company_id=about)
