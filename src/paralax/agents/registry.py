"""Agent registry and the generic ``agent.<name>`` job handler.

    @register_agent("market_mapper")
    class MarketMapper: ...

registers the agent AND a job handler for kind ``agent.market_mapper``. The handler:
1. loads the knowledge base and registers its playbook version (idempotent by content hash);
2. builds the LLM client (metered into this job's transaction) and the effective defaults;
3. checks the qualification gate: a live job for an agent whose active playbook version has no passing
   EvalRun for the current model config fails with ``Permanent("agent not qualified")``.
   ``payload["mode"] == "dry_run"`` skips the gate and applies nothing;
4. runs the agent on ``payload["input"]`` (or the payload itself) and hands the result to ``apply_result``;
5. if the result asks to wait and a proposal is pending, parks the job on ``decision:<id>``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from paralax.agents.base import (
    AdapterLookup,
    Agent,
    AgentContext,
    apply_result,
    default_adapter_resolver,
    result_summary,
)
from paralax.agents.defaults import POLICY_SCOPE_KEYS, effective_defaults
from paralax.agents.knowledge import KnowledgeBase, KnowledgeBaseNotFound, register_version
from paralax.orchestrator.errors import Permanent

AgentFactory = Callable[[], Agent]
LLMFactory = Callable[[Any, Any], Any]  # (job_ctx, job) -> LLM
AdaptersFactory = Callable[[Any, Any], Any]  # (job_ctx, job) -> Mapping[capability, impl]

_AGENTS: dict[str, AgentFactory] = {}


def register_agent(name: str, *, job_handler: bool = True) -> Callable[[Any], Any]:
    """Class (or zero-arg factory) decorator. Also registers the ``agent.<name>`` job handler."""

    def deco(factory: Any) -> Any:
        current = _AGENTS.get(name)
        if current is not None and getattr(current, "__qualname__", None) != getattr(
            factory, "__qualname__", None
        ):
            raise ValueError(f"agent {name!r} is already registered: {current!r}")
        _AGENTS[name] = factory
        if job_handler:
            agent_job_handler(name)
        return factory

    return deco


def get_agent(name: str) -> Agent:
    factory = _AGENTS.get(name)
    if factory is None:
        raise KeyError(f"no agent registered as {name!r}")
    return factory()


def list_agents() -> list[str]:
    return sorted(_AGENTS)


def unregister_agent(name: str) -> None:
    from paralax.orchestrator.handlers import unregister

    _AGENTS.pop(name, None)
    unregister(f"agent.{name}")


def _default_llm(jctx: Any, job: Any) -> Any:
    from paralax.llm import LLMClient

    return LLMClient(
        session=jctx.session,
        clock=jctx.clock,
        settings=jctx.settings,
        campaign_id=job.campaign_id,
        job_id=job.id,
    )


def _scope_from_job(job: Any) -> dict[str, Any]:
    payload = job.payload or {}
    scope = {k: v for k, v in (payload.get("scope") or {}).items() if k in POLICY_SCOPE_KEYS}
    if job.lead_id:
        scope.setdefault("lead_id", job.lead_id)
    if job.company_id:
        scope.setdefault("company_id", job.company_id)
    return scope


# After-run hooks (pipeline glue): persist the agent's domain rows and enqueue the next step, in the SAME
# transaction as the agent's result. Live mode only.
AfterHook = Callable[[Any, Any, Any, dict[str, Any]], dict[str, Any] | None]
_AFTER_HOOKS: dict[str, AfterHook] = {}
# The LLM factory and knowledge-base root each ``agent.<name>`` handler was last registered with, so the
# pipeline can ask "would this agent's live job pass the qualification gate?" BEFORE queueing it.
_HANDLER_FACTORIES: dict[str, tuple[LLMFactory | None, Any]] = {}


def register_after_hook(agent_name: str, hook: AfterHook) -> None:
    """hook(jctx, job, result: AgentResult, applied: dict) -> dict merged into the job result."""
    _AFTER_HOOKS[agent_name] = hook


def agent_job_handler(
    agent_name: str,
    *,
    llm_factory: LLMFactory | None = None,
    adapters_factory: AdaptersFactory | None = None,
    kb_root: Any = None,
) -> Callable[[Any, Any], dict[str, Any]]:
    """Register (and return) the handler for job kind ``agent.<agent_name>``. Re-registering replaces the
    factories (the handler registry accepts the same function again)."""
    from paralax.orchestrator import queue
    from paralax.orchestrator.handlers import register, unregister

    def _handle(jctx: Any, job: Any) -> dict[str, Any]:
        from paralax.training import is_qualified

        session, clock = jctx.session, jctx.clock
        payload = job.payload or {}
        mode = payload.get("mode", "live")
        if mode not in ("live", "dry_run"):
            raise Permanent(f"unknown agent job mode {mode!r}")
        agent = get_agent(agent_name)
        try:
            kb = KnowledgeBase.load(agent_name, kb_root)
        except KnowledgeBaseNotFound as exc:
            raise Permanent(str(exc)) from None
        pv = register_version(session, kb, clock)
        llm = (llm_factory or _default_llm)(jctx, job)

        if mode != "dry_run" and not is_qualified(session, agent_name, llm.model_config_hash()):
            raise Permanent(
                f"agent not qualified: {agent_name} playbook {pv.version} "
                "has no passing eval for this model config"
            )

        defaults = effective_defaults(
            session, agent_name, campaign_id=job.campaign_id, scope=_scope_from_job(job), kb=kb
        )
        if adapters_factory is not None:
            adapters = adapters_factory(jctx, job)
        else:
            adapters = AdapterLookup(resolver=default_adapter_resolver(session, job.campaign_id))
        ctx = AgentContext(
            session=session,
            clock=clock,
            settings=jctx.settings,
            campaign_id=job.campaign_id,
            job_id=job.id,
            adapters=adapters,
            llm=llm,
            knowledge=kb,
            defaults=defaults,
            agent_name=agent_name,
            mode=mode,
            playbook_version_id=pv.id,
            lead_id=job.lead_id,
            company_id=job.company_id,
        )
        inp = payload.get("input", payload)
        result = agent.run(ctx, inp)

        if mode == "dry_run":
            return {"mode": "dry_run", "output": result.output, "would_apply": result_summary(result)}

        applied = apply_result(
            session, result, agent=agent, job=job, clock=clock, playbook_version_id=pv.id, defaults=defaults
        )
        pending = applied["decisions"].get("pending") or []
        if result.wait_for_decisions and pending:
            queue.set_waiting(session, job, f"decision:{pending[0]}")
        out = {"mode": "live", "output": result.output, "playbook_version": pv.version, **applied}
        hook = _AFTER_HOOKS.get(agent_name)
        if hook is not None and not (result.wait_for_decisions and pending):
            out["pipeline"] = hook(jctx, job, result, applied) or {}
        return out

    kind = f"agent.{agent_name}"
    unregister(kind)  # new factories replace the old closure for this kind
    register(kind, _handle)
    _HANDLER_FACTORIES[agent_name] = (llm_factory, kb_root)
    return _handle


def agent_llm(jctx: Any, agent_name: str, job: Any) -> Any:
    """The LLM the ``agent.<agent_name>`` handler would build for ``job`` (its registered factory, or the
    default client). Used to check a skill's qualification (e.g. the Research Planner) before queueing."""
    llm_factory, _ = _HANDLER_FACTORIES.get(agent_name, (None, None))
    return (llm_factory or _default_llm)(jctx, job)


def agent_qualified(jctx: Any, agent_name: str, job: Any) -> bool:
    """Would a live ``agent.<agent_name>`` job pass the qualification gate right now? Same check as the
    handler: the agent's current playbook version (registered here, idempotent) has a passing, full EvalRun
    for the model config of the LLM the handler would build for ``job``. False for an unregistered agent."""
    from paralax.training import is_qualified

    if agent_name not in _AGENTS:
        return False
    llm_factory, kb_root = _HANDLER_FACTORIES.get(agent_name, (None, None))
    try:
        kb = KnowledgeBase.load(agent_name, kb_root)
    except KnowledgeBaseNotFound:
        return False
    register_version(jctx.session, kb, jctx.clock)
    llm = (llm_factory or _default_llm)(jctx, job)
    return bool(is_qualified(jctx.session, agent_name, llm.model_config_hash()))
