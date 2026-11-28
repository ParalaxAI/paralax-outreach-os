"""The agent contract.

An agent reads (through ``AgentContext``) and returns an ``AgentResult``; it never writes. The orchestrator
is the single writer: ``apply_result`` applies the result inside the job's transaction.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, NamedTuple, Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.core.clock import Clock
from paralax.core.config import Settings

SCOPE_TYPES = ("lead", "company", "segment", "campaign", "global")
MODES = ("live", "dry_run")


# --------------------------------------------------------------------------------------------- adapters


class AdapterLookup(Mapping[str, Any]):
    """Capability -> implementation. Explicit ``bindings`` win; otherwise ``resolver(capability)`` is asked
    (the adapter builder's binding resolver once it exists). A missing capability raises KeyError, so an
    agent can never silently run without its tool."""

    def __init__(
        self, bindings: Mapping[str, Any] | None = None, resolver: Callable[[str], Any] | None = None
    ) -> None:
        self._bindings = dict(bindings or {})
        self._resolver = resolver

    def __getitem__(self, capability: str) -> Any:
        if capability in self._bindings:
            return self._bindings[capability]
        if self._resolver is not None:
            impl = self._resolver(capability)
            if impl is not None:
                self._bindings[capability] = impl
                return impl
        raise KeyError(f"no adapter bound for capability {capability!r}")

    def __iter__(self):  # noqa: ANN204
        return iter(self._bindings)

    def __len__(self) -> int:
        return len(self._bindings)


def default_adapter_resolver(session: Session | None, campaign_id: str | None) -> Callable[[str], Any] | None:
    """Use ``paralax.adapters.registry.get_adapter(capability, session=, campaign_id=)`` when it exists."""
    try:
        mod = importlib.import_module("paralax.adapters.registry")
    except ImportError:
        return None
    get = getattr(mod, "get_adapter", None)
    if get is None:
        return None
    return lambda capability: get(capability, session=session, campaign_id=campaign_id)


# --------------------------------------------------------------------------------------------- data


@dataclass
class ProposedDecision:
    """A departure from a default: becomes a ``Decision`` and a Gate 4 approval (or is auto-handled)."""

    default_key: str
    proposed_value: Any
    scope_type: str = "lead"
    scope_ref: dict[str, Any] = field(default_factory=dict)
    reasoning: str = ""
    evidence_finding_ids: list[str] = field(default_factory=list)
    options_considered: list[Any] = field(default_factory=list)
    expected_effect: str = ""
    cost_estimate: str = ""
    risk: str = ""
    confidence: float = 0.5

    def __post_init__(self) -> None:
        if not self.default_key or not isinstance(self.default_key, str):
            raise ValueError("ProposedDecision.default_key is required")
        if self.scope_type not in SCOPE_TYPES:
            raise ValueError(f"scope_type must be one of {SCOPE_TYPES}, not {self.scope_type!r}")
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("confidence must be between 0 and 1")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LoggedDecision:
    """A choice made within the approved defaults: logged to ``decision_log`` (kind within_defaults)."""

    choice: str
    options_considered: list[Any] = field(default_factory=list)
    reasoning: str = ""
    confidence: float = 1.0
    inputs_summary: str = ""
    lead_id: str | None = None
    company_id: str | None = None
    rule_ids: list[str] = field(default_factory=list)


class Transition(NamedTuple):
    lead_id: str
    to_state: str
    reason: str = ""


@dataclass
class AgentResult:
    output: dict[str, Any] = field(default_factory=dict)
    findings: list[Any] = field(default_factory=list)  # Finding rows or dicts of Finding columns
    transitions: list[tuple[str, str, str]] = field(default_factory=list)  # (lead_id, to_state, reason)
    proposed_decisions: list[ProposedDecision] = field(default_factory=list)
    logged_decisions: list[LoggedDecision] = field(default_factory=list)
    human_tasks: list[dict[str, Any]] = field(default_factory=list)  # HumanTask columns
    cost_usd: float = 0.0
    wait_for_decisions: bool = False  # park the job until its first pending proposal is decided


@dataclass
class AgentContext:
    session: Session | None
    clock: Clock
    settings: Settings | None
    campaign_id: str | None
    job_id: str | None
    adapters: Mapping[str, Any]
    llm: Any  # paralax.llm.LLM
    knowledge: KnowledgeBase | None
    defaults: EffectiveDefaults
    agent_name: str = ""
    mode: str = "live"
    playbook_version_id: str | None = None
    lead_id: str | None = None
    company_id: str | None = None
    # services.trail.TrailRecorder: what this job did and why (agent trail); off unless the handler sets it
    trail: Any = None

    def __post_init__(self) -> None:
        if self.trail is None:
            from paralax.services.trail import TrailRecorder

            self.trail = TrailRecorder.off()

    @property
    def dry_run(self) -> bool:
        return self.mode == "dry_run"

    def prior_decision(self, default_key: str, *, scope_ref: Mapping[str, Any] | None = None) -> Any:
        """The latest Decision this job already proposed for ``default_key`` (and scope), or None. A resumed
        job reads it: approved -> act on it; rejected -> fall back to the default; pending -> wait."""
        if self.session is None or not self.job_id:
            return None
        from paralax.db.models import Decision

        rows = self.session.scalars(
            select(Decision)
            .where(Decision.job_id == self.job_id, Decision.default_key == default_key)
            .order_by(Decision.created_at.desc())
        ).all()
        for d in rows:
            if scope_ref is None or (d.scope_ref or {}) == dict(scope_ref):
                return d
        return None


@runtime_checkable
class Agent(Protocol):
    name: str
    version: str

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult: ...


# --------------------------------------------------------------------------------------------- the writer


def _finding_row(item: Any, *, agent: str, campaign_id: str | None) -> Any:
    from paralax.db.models import Finding

    if isinstance(item, Finding):
        return item
    if not isinstance(item, Mapping):
        raise TypeError(f"finding must be a Finding or a mapping, not {type(item).__name__}")
    cols = set(Finding.__table__.columns.keys()) - {"id", "created_at", "updated_at"}
    data = {k: v for k, v in item.items() if k in cols}
    data.setdefault("campaign_id", campaign_id)
    data.setdefault("captured_by", agent)
    return Finding(**data)


def apply_result(
    session: Session,
    result: AgentResult,
    *,
    agent: Agent | str,
    job: Any = None,
    clock: Clock,
    playbook_version_id: str | None = None,
    defaults: EffectiveDefaults | None = None,
) -> dict[str, Any]:
    """The single writer for an agent's result. Adds and flushes only; the caller (worker) commits.

    - transitions -> ``transition_lead`` (an illegal one raises, so the whole result is rolled back)
    - findings -> ``findings`` rows; human_tasks -> ``human_tasks`` rows
    - logged decisions -> ``decision_log`` (within_defaults)
    - proposed decisions -> ``decision_log`` (proposal) + ``services.decisions.propose`` (Gate 4)
    """
    from paralax.db.events import record_event, transition_lead
    from paralax.db.models import DecisionLog, HumanTask, Lead
    from paralax.services.decisions import propose

    name = agent if isinstance(agent, str) else agent.name
    job_id = getattr(job, "id", None)
    campaign_id = getattr(job, "campaign_id", None)
    out: dict[str, Any] = {
        "transitions": 0,
        "finding_ids": [],
        "decision_log_ids": [],
        "decision_ids": [],
        "decisions": {"pending": [], "approved": [], "rejected": []},
        "human_task_ids": [],
        "cost_usd": float(result.cost_usd or 0.0),
    }

    for t in result.transitions:
        lead_id, to_state, reason = (tuple(t) + ("",))[:3]
        lead = session.get(Lead, lead_id)
        if lead is None:
            raise ValueError(f"{name}: transition for unknown lead {lead_id}")
        transition_lead(
            session,
            lead,
            to_state,
            actor_type="agent",
            actor_id=name,
            reason=reason,
            job_id=job_id,
            clock=clock,
        )
        out["transitions"] += 1

    for item in result.findings:
        row = _finding_row(item, agent=name, campaign_id=campaign_id)
        session.add(row)
        session.flush()
        out["finding_ids"].append(row.id)

    for ld in result.logged_decisions:
        reasoning = ld.reasoning
        if ld.rule_ids:
            reasoning = f"{reasoning} [rules: {', '.join(ld.rule_ids)}]".strip()
        row = DecisionLog(
            agent=name,
            job_id=job_id,
            campaign_id=campaign_id,
            lead_id=ld.lead_id or getattr(job, "lead_id", None),
            company_id=ld.company_id or getattr(job, "company_id", None),
            inputs_summary=ld.inputs_summary,
            options_considered=list(ld.options_considered),
            choice=ld.choice,
            reasoning=reasoning,
            confidence=float(ld.confidence),
            kind="within_defaults",
            playbook_version_id=playbook_version_id,
        )
        session.add(row)
        session.flush()
        out["decision_log_ids"].append(row.id)

    for pd in result.proposed_decisions:
        ref = pd.scope_ref or {}
        log_row = DecisionLog(
            agent=name,
            job_id=job_id,
            campaign_id=campaign_id,
            lead_id=ref.get("lead_id") or getattr(job, "lead_id", None),
            company_id=ref.get("company_id") or getattr(job, "company_id", None),
            inputs_summary=f"proposal: {pd.default_key}",
            options_considered=list(pd.options_considered),
            choice=f"propose {pd.default_key} = {pd.proposed_value!r}"[:2000],
            reasoning=pd.reasoning,
            confidence=float(pd.confidence),
            kind="proposal",
            playbook_version_id=playbook_version_id,
        )
        session.add(log_row)
        session.flush()
        out["decision_log_ids"].append(log_row.id)
        d = propose(
            session,
            agent=name,
            proposal=pd,
            campaign_id=campaign_id,
            job_id=job_id,
            clock=clock,
            decision_log_id=log_row.id,
            defaults=defaults,
        )
        out["decision_ids"].append(d.id)
        out["decisions"].setdefault(d.status, []).append(d.id)

    for task in result.human_tasks:
        data = dict(task)
        data.setdefault("campaign_id", campaign_id)
        data.setdefault("lead_id", getattr(job, "lead_id", None))
        data.setdefault("created_at", clock.now())
        data.setdefault("updated_at", data["created_at"])
        row = HumanTask(**data)
        session.add(row)
        session.flush()
        out["human_task_ids"].append(row.id)

    record_event(
        session,
        entity_type="job" if job_id else "agent",
        entity_id=job_id or name,
        type="agent.result_applied",
        actor_type="agent",
        actor_id=name,
        campaign_id=campaign_id,
        payload={k: v for k, v in out.items() if k != "decisions"} | {"pending": out["decisions"]["pending"]},
        job_id=job_id,
        clock=clock,
    )
    session.flush()
    return out


def result_summary(result: AgentResult) -> dict[str, Any]:
    """What a dry run would have applied (no writes)."""
    return {
        "transitions": [list(t) for t in result.transitions],
        "findings": len(result.findings),
        "logged_decisions": len(result.logged_decisions),
        "proposed_decisions": [p.as_dict() for p in result.proposed_decisions],
        "human_tasks": len(result.human_tasks),
        "cost_usd": float(result.cost_usd or 0.0),
    }
