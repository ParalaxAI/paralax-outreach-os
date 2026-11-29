"""The agent trail: causes, validation, the per-job recorder and writing (owner, 29 Nov 2026).

"I don't want to see anything false or random over here, I want true facts only." So:

- a cause is a REFERENCE to something that exists (``CAUSE_TYPES``), never free text, except the AI's own
  reason, which is stored only as a verbatim quote of its reply;
- ``validate`` checks every cause against the database and the playbook snapshot before a row is written; a
  cause that fails is dropped (event ``trail.invalid_cause``) and never shown;
- a step with no valid cause is stored with none and the page says "No reason recorded";
- nothing here may fail or change the agent's work: writing errors are logged and recorded as
  ``trail.write_failed``.

Design: ``docs/superpowers/specs/2026-11-29-agent-trail-design.md``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents import conditions

log = logging.getLogger(__name__)

CAUSE_TYPES = (
    "plan_entry",
    "rule",
    "note",
    "finding",
    "setting",
    "campaign_option",
    "decision",
    "pipeline",
    "condition",
    "ai_reason",
)
MAX_QUOTE = 500


@dataclass(frozen=True, eq=True, unsafe_hash=False)
class Cause:
    type: str
    ref: str
    quote: str = ""
    value: Any = None

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"type": self.type, "ref": self.ref}
        if self.quote:
            d["quote"] = self.quote
        if self.value is not None:
            d["value"] = self.value
        return d

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Cause:
        return cls(str(d.get("type", "")), str(d.get("ref", "")), str(d.get("quote", "")), d.get("value"))


def rule(rule_id: str) -> Cause:
    return Cause("rule", rule_id)


def plan(plan_id: str, method: str) -> Cause:
    return Cause("plan_entry", f"{plan_id}:{method}")


def note(note_id: str) -> Cause:
    return Cause("note", note_id)


def finding(finding_id: str) -> Cause:
    return Cause("finding", finding_id)


def setting(key: str, value: Any) -> Cause:
    return Cause("setting", key, value=value)


def option(key: str, value: Any) -> Cause:
    return Cause("campaign_option", key, value=value)


def decision(decision_id: str, status: str) -> Cause:
    return Cause("decision", decision_id, value=status)


def pipeline(step: str) -> Cause:
    return Cause("pipeline", step)


def condition(cid: str, **params: Any) -> Cause:
    return Cause("condition", cid, value=params or None)


def ai(quote: str) -> Cause:
    return Cause("ai_reason", "", quote=(quote or "").strip()[:MAX_QUOTE])


# --------------------------------------------------------------------------------------------- validation


@dataclass
class Scope:
    """What a cause is checked against: the job's agent, campaign, company and playbook version, and when."""

    agent: str
    at: datetime
    campaign_id: str | None = None
    company_id: str | None = None
    playbook_version_id: str | None = None
    defaults: Any = None  # EffectiveDefaults of the job, when known


def _rule_ids(session: Session, agent: str, playbook_version_id: str | None) -> set[str]:
    from paralax.db.models import PlaybookSnapshot

    if playbook_version_id:
        snap = session.scalar(
            select(PlaybookSnapshot).where(PlaybookSnapshot.playbook_version_id == playbook_version_id)
        )
        if snap is not None:
            return {str(r.get("id")) for r in snap.rules or []}
    from paralax.agents.knowledge import KnowledgeBase

    try:
        return {r.id for r in KnowledgeBase.load(agent).rules}
    except Exception:  # noqa: BLE001 - an unknown agent has no rules
        return set()


def _aware(dt: datetime | None) -> datetime | None:
    from datetime import UTC

    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _plan_ok(session: Session, ref: str, at: datetime) -> bool:
    from paralax.db.models import ResearchPlan

    plan_id, _, method = ref.partition(":")
    p = session.get(ResearchPlan, plan_id) if plan_id else None
    if p is None or p.status not in ("approved", "superseded") or not method:
        return False
    decided = _aware(p.decided_at)
    if decided is None or decided > _aware(at):
        return False
    return method in {str(m) for m in (p.methods or [])}


def _note_ok(session: Session, ref: str, scope: Scope) -> bool:
    from paralax.db.models import OwnerNote

    n = session.get(OwnerNote, ref) if ref else None
    # a blocked site binds every agent of the campaign, whichever agent the owner said it to (chat steering)
    every_agent = getattr(n, "kind", "") == "block_source"
    if n is None or (n.agent not in ("", scope.agent) and not every_agent):
        return False
    if n.campaign_id not in (None, scope.campaign_id):
        return False
    at = _aware(scope.at)
    created = _aware(n.created_at)
    if created is not None and created > at:
        return False
    withdrawn = _aware(n.withdrawn_at)
    return not (n.status == "withdrawn" and withdrawn is not None and withdrawn <= at)


def _finding_ok(session: Session, ref: str, scope: Scope) -> bool:
    from paralax.db.models import Finding

    f = session.get(Finding, ref) if ref else None
    if f is None:
        return False
    if scope.company_id:
        return getattr(f, "company_id", None) == scope.company_id
    return getattr(f, "campaign_id", None) in (None, scope.campaign_id)


def _setting_ok(ref: str, scope: Scope) -> bool:
    d = scope.defaults
    if d is None:
        from paralax.agents.defaults import EffectiveDefaults
        from paralax.agents.knowledge import KnowledgeBase

        try:
            d = EffectiveDefaults(agent=scope.agent, base=dict(KnowledgeBase.load(scope.agent).defaults))
        except Exception:  # noqa: BLE001
            return False
    return bool(ref) and ref in d


def _option_ok(session: Session, cause: Cause, scope: Scope) -> bool:
    from paralax.db.models import Campaign
    from paralax.services import campaign_options as co

    c = session.get(Campaign, scope.campaign_id) if scope.campaign_id else None
    if c is None:
        return False
    try:
        current = co.option(c, cause.ref)
    except KeyError:
        stored = c.options or {}
        if cause.ref not in stored:
            return False
        current = stored[cause.ref]
    return cause.value is None or current == cause.value


def _decision_ok(session: Session, cause: Cause) -> bool:
    from paralax.db.models import Decision

    d = session.get(Decision, cause.ref) if cause.ref else None
    return d is not None and (cause.value is None or d.status == cause.value)


def _pipeline_ok(ref: str) -> bool:
    from paralax.orchestrator.handlers import registered_kinds

    return bool(ref) and ref in set(registered_kinds())


def validate(session: Session, cause: Cause, scope: Scope, *, ai_reply: str = "") -> bool:
    """True only when the cause points at something that exists and was true at ``scope.at``."""
    try:
        t = cause.type
        if t == "rule":
            return cause.ref in _rule_ids(session, scope.agent, scope.playbook_version_id)
        if t == "plan_entry":
            return _plan_ok(session, cause.ref, scope.at)
        if t == "note":
            return _note_ok(session, cause.ref, scope)
        if t == "finding":
            return _finding_ok(session, cause.ref, scope)
        if t == "setting":
            return _setting_ok(cause.ref, scope)
        if t == "campaign_option":
            return _option_ok(session, cause, scope)
        if t == "decision":
            return _decision_ok(session, cause)
        if t == "pipeline":
            return _pipeline_ok(cause.ref)
        if t == "condition":
            return conditions.known(cause.ref)
        if t == "ai_reason":
            q = cause.quote.strip()
            return bool(q) and len(q) <= MAX_QUOTE and q in (ai_reply or "")
    except Exception:  # noqa: BLE001 - a check that cannot run proves nothing
        log.debug("trail cause check failed", exc_info=True)
    return False


def record_invalid(session: Session, cause: Cause, *, agent: str, job_id: str | None, clock: Any) -> None:
    from paralax.db.events import record_event

    record_event(
        session,
        entity_type="job",
        entity_id=job_id or "",
        type="trail.invalid_cause",
        actor_type="system",
        actor_id=agent,
        payload={"agent": agent, "type": cause.type, "ref": cause.ref[:200]},
        clock=clock,
    )


# --------------------------------------------------------------------------------------------- recorder


@dataclass
class _Step:
    seq: int
    at: datetime
    kind: str
    target: str
    outcome: str = "done"
    detail: str = ""
    causes: list[Cause] = field(default_factory=list)
    notes_given: list[str] = field(default_factory=list)
    person_id: str | None = None
    label: str = ""
    ai_reply: str = ""


@dataclass
class _Output:
    output_type: str
    ref_or_id: str
    intent: str
    based_on: list[Cause | tuple[str, str]]
    at: datetime
    person_id: str | None = None
    company_id: str | None = None
    lead_id: str | None = None


class TrailRecorder:
    """Buffers one job attempt's steps and outputs. ``off()`` buffers nothing (dry runs, tests without it)."""

    def __init__(
        self,
        *,
        agent: str,
        clock: Any,
        campaign_id: str | None = None,
        job_id: str | None = None,
        company_id: str | None = None,
        lead_id: str | None = None,
        playbook_version_id: str | None = None,
        attempt: int = 1,
        defaults: Any = None,
        enabled: bool = True,
    ) -> None:
        self.agent, self.clock, self.enabled = agent, clock, enabled
        self.campaign_id, self.job_id = campaign_id, job_id
        self.company_id, self.lead_id = company_id, lead_id
        self.playbook_version_id, self.attempt, self.defaults = playbook_version_id, attempt, defaults
        self.guard: Any = None  # services.steering.Guard on live jobs: a new owner instruction stops the job
        self.steps: list[_Step] = []
        self.outputs: list[_Output] = []
        self._stack: list[tuple[Cause, ...]] = []

    @classmethod
    def off(cls) -> TrailRecorder:
        return cls(agent="", clock=None, enabled=False)

    @property
    def on(self) -> bool:
        return self.enabled

    def _now(self) -> datetime:
        from paralax.core.clock import SystemClock

        return (self.clock or SystemClock()).now()

    def current_causes(self) -> list[Cause]:
        return [c for frame in self._stack for c in frame]

    @contextmanager
    def because(self, *causes: Cause) -> Iterator[None]:
        self._stack.append(tuple(c for c in causes if c is not None))
        try:
            yield
        finally:
            self._stack.pop()

    def step(
        self,
        kind: str,
        target: str,
        *,
        outcome: str = "done",
        detail: str = "",
        causes: Sequence[Cause] = (),
        person_id: str | None = None,
        label: str = "",
        notes_given: Sequence[str] = (),
        ai_reply: str = "",
    ) -> int:
        if not self.enabled:
            return 0
        seq = len(self.steps) + 1
        all_causes: list[Cause] = []
        for c in [*self.current_causes(), *causes]:
            if c not in all_causes:  # equality, not hashing: a condition's params are a dict
                all_causes.append(c)
        self.steps.append(
            _Step(
                seq=seq,
                at=self._now(),
                kind=kind[:16],
                target=(target or "")[:1000],
                outcome=outcome,
                detail=(detail or "")[:500],
                causes=all_causes,
                notes_given=list(notes_given),
                person_id=person_id,
                label=(label or "")[:300],
                ai_reply=ai_reply,
            )
        )
        return seq

    def skip(self, target: str, *causes: Cause, detail: str = "", label: str = "") -> int:
        return self.step("skip", target, outcome="skipped", detail=detail, causes=causes, label=label)

    def ai(self, task: str, reply: Any, note_ids: Sequence[str] = ()) -> int:
        from paralax.agents.ai_reasons import reasons_for, reply_text
        from paralax.services.activity import task_words

        if not self.enabled:
            return 0
        causes = [ai(r) for r in reasons_for(task, reply)]
        return self.step(
            "ai",
            task_words(task),
            causes=causes,
            notes_given=note_ids,
            ai_reply=reply_text(reply),
        )

    def fail_last(self, detail: str) -> None:
        if self.steps:
            self.steps[-1].outcome = "failed"
            self.steps[-1].detail = (detail or "")[:500]

    def output(
        self,
        output_type: str,
        ref_or_id: str,
        *,
        intent: str,
        based_on: Sequence[Cause | tuple[str, str]] = (),
        person_id: str | None = None,
        company_id: str | None = None,
        lead_id: str | None = None,
    ) -> None:
        """``company_id`` / ``lead_id``: the output's own, when one job covers several (campaign-level)."""
        if not self.enabled:
            return
        self.outputs.append(
            _Output(
                output_type[:24],
                str(ref_or_id),
                intent[:500],
                list(based_on),
                self._now(),
                person_id,
                company_id,
                lead_id,
            )
        )


# --------------------------------------------------------------------------------------------- adapters

# Targets that would name a person are masked in the trail whatever the agent knows (spec §9.4).
_MASK_TARGET = {("linkedin_profile", "read_profile"): "a LinkedIn profile"}


class _Traced:
    """One adapter: each described call (``activity.DESCRIBE``) becomes a trail step with the current causes.
    A call that raises is recorded as failed and the error is re-raised unchanged."""

    def __init__(self, impl: Any, capability: str, rec: TrailRecorder) -> None:
        object.__setattr__(self, "_impl", impl)
        object.__setattr__(self, "_cap", capability)
        object.__setattr__(self, "_rec", rec)

    def __getattr__(self, name: str) -> Any:
        from paralax.services.activity import DESCRIBE

        attr = getattr(self._impl, name)
        describe = DESCRIBE.get(self._cap, {}).get(name)
        if describe is None or not callable(attr):
            return attr
        rec, cap = self._rec, self._cap

        def call(*args: Any, **kwargs: Any) -> Any:
            try:
                action, text, url = describe(args, kwargs)
            except Exception:  # noqa: BLE001 - describing a call must never break it
                action, text, url = "lookup", f"{cap}.{name}", ""
            target = _MASK_TARGET.get((cap, name)) or url or text
            if rec.guard is not None:
                rec.guard.check()  # read the owner's chat first: a new instruction restarts the job
                _refuse_blocked(rec, cap, name, args, kwargs, url, target)
            seq = rec.step(action, target)
            try:
                return attr(*args, **kwargs)
            except Exception as exc:
                for s in rec.steps:
                    if s.seq == seq:
                        s.outcome, s.detail = "failed", type(exc).__name__
                raise

        return call

    @property  # type: ignore[misc]
    def __class__(self) -> type:  # isinstance() checks in agents see the wrapped adapter's own class
        return type(self._impl)

    def __repr__(self) -> str:
        return f"Traced({self._impl!r})"


class TrailAdapters(Mapping[str, Any]):
    """The agent's adapters, each wrapped so its calls become trail steps."""

    def __init__(self, inner: Mapping[str, Any], rec: TrailRecorder) -> None:
        self._inner, self._rec = inner, rec
        self._wrapped: dict[str, Any] = {}

    def __getitem__(self, capability: str) -> Any:
        if capability not in self._wrapped:
            self._wrapped[capability] = _Traced(self._inner[capability], capability, self._rec)
        return self._wrapped[capability]

    def __iter__(self) -> Iterator[str]:
        return iter(self._inner)

    def __len__(self) -> int:
        return len(self._inner)


# Capabilities whose calls name no URL: the site they read (chat steering: "don't use Google Maps").
CAPABILITY_HOSTS = {"places": "google.com", "reviews": "google.com"}


def _refuse_blocked(
    rec: TrailRecorder,
    cap: str,
    name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    url: str,
    target: str,
) -> None:
    """The owner blocked this site (chat steering): record the skip with the instruction as its cause and
    refuse the call (``SourceBlocked``; agents treat it as a page they could not read)."""
    from paralax.services import steering

    guard = rec.guard
    if guard is None or not getattr(guard, "blocked", None):
        return
    candidates = [url] if url else []
    platform = kwargs.get("platform") or (
        args[0] if cap == "listings" and args and isinstance(args[0], str) else ""
    )
    if platform:
        candidates.append(str(platform))
    if cap in CAPABILITY_HOSTS:
        candidates.append(CAPABILITY_HOSTS[cap])
    if cap == "web_search":
        candidates.append(str(getattr(rec, "search_host", "") or "search engine"))
    for c in candidates:
        note_id = guard.blocked_by(c)  # in memory: safe from an agent's worker threads
        if note_id:
            rec.skip(target, note(note_id), detail="you blocked this site")
            raise steering.SourceBlocked(f"{steering.host_of(c)} is blocked by the owner")


def traced(impl: Any, capability: str, rec: TrailRecorder) -> Any:
    """For adapters an agent gets outside ``ctx.adapters`` (``get_adapter`` fallbacks): the same tracing."""
    return _Traced(impl, capability, rec) if rec is not None and rec.on else impl


# --------------------------------------------------------------------------------------------- writing


def _scope(rec: TrailRecorder, at: datetime) -> Scope:
    return Scope(
        agent=rec.agent,
        at=at,
        campaign_id=rec.campaign_id,
        company_id=rec.company_id,
        playbook_version_id=rec.playbook_version_id,
        defaults=rec.defaults,
    )


def _resolve(ref_or_id: str, ref_map: Mapping[str, str]) -> str:
    if ref_or_id.startswith("ref:"):
        return str(ref_map.get(ref_or_id[4:], ""))
    return ref_or_id


def _write_rows(session: Session, rec: TrailRecorder, ref_map: Mapping[str, str]) -> dict[str, int]:
    from paralax.db.models import TrailOutput, TrailStep

    dropped = 0
    for s in rec.steps:
        kept: list[dict[str, Any]] = []
        for c in s.causes:
            if c.type == "finding":
                c = Cause(c.type, _resolve(c.ref, ref_map), c.quote, c.value)
            if validate(session, c, _scope(rec, s.at), ai_reply=s.ai_reply):
                kept.append(c.as_dict())
            else:
                dropped += 1
                record_invalid(session, c, agent=rec.agent, job_id=rec.job_id, clock=rec.clock)
        notes = [n for n in s.notes_given if validate(session, note(n), _scope(rec, s.at))]
        session.add(
            TrailStep(
                job_id=rec.job_id or "",
                agent=rec.agent,
                campaign_id=rec.campaign_id,
                company_id=rec.company_id,
                lead_id=rec.lead_id,
                person_id=s.person_id,
                attempt=rec.attempt,
                seq=s.seq,
                at=s.at,
                kind=s.kind,
                target=s.target,
                label=s.label,
                outcome=s.outcome,
                detail=s.detail,
                causes=kept,
                notes_given=notes,
                playbook_version_id=rec.playbook_version_id,
            )
        )
    written_outputs = 0
    for o in rec.outputs:
        out_id = _resolve(o.ref_or_id, ref_map)
        if not out_id:
            continue
        basis: list[dict[str, Any]] = []
        for b in o.based_on:
            if isinstance(b, tuple):  # ("step", "3")
                basis.append({"type": b[0], "ref": str(b[1])})
                continue
            c = Cause(b.type, _resolve(b.ref, ref_map), b.quote, b.value) if b.type == "finding" else b
            scope = _scope(rec, o.at)
            scope.company_id = o.company_id or scope.company_id
            if validate(session, c, scope):
                basis.append(c.as_dict())
            else:
                dropped += 1
                record_invalid(session, c, agent=rec.agent, job_id=rec.job_id, clock=rec.clock)
        session.add(
            TrailOutput(
                job_id=rec.job_id or "",
                agent=rec.agent,
                campaign_id=rec.campaign_id,
                company_id=o.company_id or rec.company_id,
                lead_id=o.lead_id or rec.lead_id,
                person_id=o.person_id,
                attempt=rec.attempt,
                at=o.at,
                output_type=o.output_type,
                output_id=out_id[:36],
                intent=o.intent,
                based_on=basis,
            )
        )
        written_outputs += 1
    session.flush()
    return {"steps": len(rec.steps), "outputs": written_outputs, "dropped_causes": dropped}


def _write_failed_event(session: Session, rec: TrailRecorder, exc: Exception) -> None:
    from paralax.db.events import record_event

    try:
        record_event(
            session,
            entity_type="job",
            entity_id=rec.job_id or "",
            type="trail.write_failed",
            actor_type="system",
            actor_id=rec.agent,
            payload={"agent": rec.agent, "error": type(exc).__name__},
            clock=rec.clock,
        )
    except Exception:  # noqa: BLE001
        log.warning("could not record trail.write_failed", exc_info=True)


def write(session: Session, rec: TrailRecorder | None, *, ref_map: Mapping[str, str] | None = None) -> dict:
    """Write a finished attempt's trail in the job's own transaction. Never raises."""
    if rec is None or not rec.on or (not rec.steps and not rec.outputs):
        return {}
    try:
        with session.begin_nested():
            return _write_rows(session, rec, ref_map or {})
    except Exception as exc:  # noqa: BLE001 - the trail never fails the work
        log.warning("trail not written for job %s", rec.job_id, exc_info=True)
        _write_failed_event(session, rec, exc)
        return {"error": type(exc).__name__}


def write_failed(session: Session, rec: TrailRecorder | None, error: BaseException | None) -> None:
    """Write a failed attempt's trail (the worker's failure transaction). The last step is marked failed."""
    if rec is None or not rec.on or not rec.steps:
        return
    if error is not None and rec.steps[-1].outcome == "done":
        rec.fail_last(f"stopped: {type(error).__name__}")
    rec.outputs = []  # a failed attempt produced nothing that was kept
    write(session, rec)
