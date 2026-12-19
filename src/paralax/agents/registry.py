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

from collections.abc import Callable, Mapping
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
from paralax.orchestrator.errors import InstructionsChanged, Permanent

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


def _parked_for_pause(session: Any, job: Any, agent_name: str) -> dict[str, Any] | None:
    """The owner paused this agent here (chat, 21 Nov 2026): park the job until they resume it."""
    from paralax.orchestrator import queue
    from paralax.services.owner_notes import active_pause, pause_key

    pause = active_pause(session, agent_name, job.campaign_id)
    if pause is None:
        return None
    queue.set_waiting(session, job, pause_key(agent_name, pause.campaign_id))
    return {"mode": "live", "paused": True, "agent": agent_name}


def _activity_on(settings: Any) -> bool:
    flag = getattr(settings, "activity_log", None)
    if flag is not None:
        return bool(flag)
    return getattr(settings, "paralax_env", "dev") != "test"


def _recorder(jctx: Any, job: Any, agent_name: str) -> Any:
    """Live activity lines for this job (services/activity.py); off in tests unless switched on."""
    from paralax.services.activity import Recorder, activity_engine

    if not _activity_on(jctx.settings):
        return Recorder.off()
    company = ""
    if job.company_id:
        from paralax.db.models import Company

        with jctx.session.no_autoflush:
            c = jctx.session.get(Company, job.company_id)
        company = c.name if c is not None else ""
    try:
        eng = activity_engine(jctx.session.get_bind())
    except Exception:  # noqa: BLE001 - the feed is best effort
        eng = None
    return Recorder(
        engine=eng,
        clock=jctx.clock,
        agent=agent_name,
        campaign_id=job.campaign_id,
        job_id=job.id,
        company_id=job.company_id,
        company=company,
    )


def _steered(llm: Any, session: Any, job: Any, agent_name: str, rec: Any, trail_rec: Any = None) -> Any:
    """The owner's notes on every AI prompt, each AI task named in the live feed, and each AI call recorded
    in the agent trail (with the ids of the notes it was given)."""
    from paralax.services.activity import task_words
    from paralax.services.owner_notes import SteeredLLM, active_notes

    active = active_notes(session, agent_name, job.campaign_id)
    notes = [n.text for n in active]
    on_task = (lambda task: rec.line("think", f"Working out: {task_words(task)}")) if rec.on else None
    tracing = trail_rec is not None and trail_rec.on
    if not notes and on_task is None and not tracing:
        return llm
    return SteeredLLM(
        llm, notes, on_task, note_ids=[n.id for n in active], trail=trail_rec if tracing else None
    )


def _trail_refs(pipe: Mapping[str, Any]) -> dict[str, str]:
    """An agent's own output refs -> the rows its after-run hook wrote (agent trail)."""
    persisted = pipe.get("persisted") if isinstance(pipe.get("persisted"), Mapping) else {}
    refs = {
        str(k): str(v)
        for src in (persisted.get("trail_refs") or {}, pipe.get("trail_refs") or {})
        for k, v in src.items()
        if v
    }
    if persisted.get("message_id"):  # the Copywriter's draft
        refs.setdefault("message", str(persisted["message_id"]))
    if pipe.get("reply_message_id"):  # the Conversation Manager's reply
        refs.setdefault("reply", str(pipe["reply_message_id"]))
    return refs


def _start_words(agent_name: str) -> str:
    try:
        from paralax.services.office import WORK_WORDS

        return f"Started: {WORK_WORDS[agent_name][0].lower()}"
    except Exception:  # noqa: BLE001
        return "Started work"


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
        if mode == "live":
            paused = _parked_for_pause(session, job, agent_name)
            if paused is not None:
                return paused
            from paralax.services import steering

            held = steering.park_if_pending(session, job, agent_name)  # read the owner's chat first
            if held is not None:
                return held
        try:
            kb = KnowledgeBase.load(agent_name, kb_root)
        except KnowledgeBaseNotFound as exc:
            raise Permanent(str(exc)) from None
        pv = register_version(session, kb, clock)
        rec = _recorder(jctx, job, agent_name)
        from paralax.services import trail

        trail_rec = trail.TrailRecorder(
            agent=agent_name,
            clock=clock,
            campaign_id=job.campaign_id,
            job_id=job.id,
            company_id=job.company_id,
            lead_id=job.lead_id,
            playbook_version_id=pv.id,
            attempt=max(1, int(job.attempts or 1)),
            enabled=mode == "live",
        )
        if mode == "live":
            from paralax.services import steering

            trail_rec.guard = steering.Guard(session, agent_name, job.campaign_id, started_at=clock.now())
        llm = _steered((llm_factory or _default_llm)(jctx, job), session, job, agent_name, rec, trail_rec)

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
            resolver = default_adapter_resolver(session, job.campaign_id)
            snapshot_buffer = None
            from paralax.db.models import Campaign

            campaign = session.get(Campaign, job.campaign_id) if job.campaign_id else None
            if campaign and campaign.project_id and mode != "dry_run" and jctx.factory and resolver:
                from paralax.services.snapshot_buffer import SnapshotBuffer

                snapshot_buffer = SnapshotBuffer(jctx.factory, clock)
                original = resolver

                def resolver(capability):
                    value = original(capability)
                    return snapshot_buffer.wrap(value) if capability == "web_fetch" else value

            adapters = AdapterLookup(resolver=resolver)
        trail_rec.defaults = defaults
        if trail_rec.on:
            adapters = trail.TrailAdapters(adapters, trail_rec)
        if rec.on:
            from paralax.services.activity import ActivityAdapters

            adapters = ActivityAdapters(adapters, rec)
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
            trail=trail_rec,
        )
        inp = payload.get("input", payload)
        rec.line("start", _start_words(agent_name) + (" (test run)" if mode == "dry_run" else ""))
        try:
            result = agent.run(ctx, inp)
        except (Exception, InstructionsChanged) as exc:
            if isinstance(exc, InstructionsChanged):
                rec.line("stop", "Stopped to follow your new instruction; starting again")
                trail_rec.fail_last("stopped: new instruction from you")
            else:
                rec.line(
                    "error", f"Stopped with a problem ({type(exc).__name__}); it will be retried or flagged"
                )
            # the worker writes this attempt's trail in its failure transaction (services.trail.write_failed)
            try:
                exc.paralax_trail = trail_rec  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001, S110 - some exceptions refuse attributes; the trail is lost
                pass
            raise
        rec.line("done", "Finished" + (" and waiting for your decision" if result.wait_for_decisions else ""))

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
            from paralax.services.steering import STEER

            token = STEER.set(str(payload.get("steer") or ""))  # a redo under an instruction flows on
            try:
                out["pipeline"] = hook(jctx, job, result, applied) or {}
            finally:
                STEER.reset(token)
        refs = _trail_refs(out.get("pipeline") or {})
        if adapters_factory is None and snapshot_buffer is not None:
            snapshot_buffer.persist(session)
        out["trail"] = trail.write(session, trail_rec, ref_map=refs)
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
