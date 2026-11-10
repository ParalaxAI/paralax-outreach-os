"""Research methods looked up by name (owner decision M1).

The Research Planner writes plans in the playbook's method names (``whatsapp_enquiry``, ``google_reviews``,
``website_audit``, ...). The Proxy Researcher runs each planned method through this registry:

- the week-1 methods (``google_reviews``, ``website_check``, ``booking_flow_test``) are built into the agent
  and registered as ``builtin`` here, so they are "available";
- any other method is registered by its own module, on import::

      from paralax.agents.proxy_researcher.method_registry import register_method
      register_method("whatsapp_enquiry", run)          # run(call: MethodCall) -> MethodOutcome | dict | None

  The module is found by name: ``paralax.agents.proxy_researcher.methods.<name>`` (then
  ``paralax.orchestrator.mystery_shop`` for ``whatsapp_enquiry``) is imported the first time the method is
  looked up;
- a method the plan lists but nobody has registered yet stays in the plan, and the run records
  "method not available yet" for it (no error, no silent drop).

The runner gets a ``MethodCall`` (agent context, ids, the plan's moment and its entry for this method, the
result to add evidence snapshots to) and returns findings as ``findings.make_finding`` keyword dicts, notes,
and a status: ``run`` (findings now), ``started`` (e.g. an enquiry was sent; findings come later) or
``skipped`` (with a note saying why).
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

BUILTIN = "builtin"
NOT_AVAILABLE = "method not available yet"
# Where a method's own module may live (first match wins). {name} is the playbook method name.
MODULE_CANDIDATES = (
    "paralax.agents.proxy_researcher.methods.{name}",
    "paralax.orchestrator.mystery_shop_{name}",
)
EXTRA_CANDIDATES = {"whatsapp_enquiry": ("paralax.orchestrator.mystery_shop",)}


@dataclass
class MethodCall:
    ctx: Any  # AgentContext
    method: str
    campaign_id: str
    campaign_company_id: str
    company_id: str
    moment: dict[str, Any]
    plan_entry: dict[str, Any]
    result: Any  # findings.ResearchResult (add_snapshot for evidence)
    now: datetime
    research_plan_id: str | None = None


@dataclass
class MethodOutcome:
    status: str = "run"  # run | started | skipped
    findings: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


Runner = Callable[[MethodCall], Any]
_METHODS: dict[str, Runner | str] = {}
_TRIED: set[str] = set()
IMPORT_ERRORS: dict[str, str] = {}  # method -> why its module could not be imported (shown in run notes)


def register_method(name: str, runner: Runner | str) -> None:
    """Register (or replace) the runner for a method name. ``runner`` is a callable or ``"builtin"``."""
    if not name or not isinstance(name, str):
        raise ValueError("method name is required")
    _METHODS[name] = runner


def unregister_method(name: str) -> None:
    _METHODS.pop(name, None)
    _TRIED.discard(name)


def _discover(name: str) -> None:
    if name in _METHODS or name in _TRIED:
        return
    _TRIED.add(name)
    for pattern in (*MODULE_CANDIDATES, *EXTRA_CANDIDATES.get(name, ())):
        module = pattern.format(name=name)
        try:
            importlib.import_module(module)
        except ModuleNotFoundError as exc:
            if exc.name and (module == exc.name or module.startswith(f"{exc.name}.")):
                continue  # this candidate does not exist
            IMPORT_ERRORS[name] = f"{module}: {type(exc).__name__}: {exc}"
            continue
        except Exception as exc:  # noqa: BLE001 - a broken method module must not stop the other methods
            IMPORT_ERRORS[name] = f"{module}: {type(exc).__name__}: {exc}"
            continue
        if name in _METHODS:
            return


def get_method(name: str) -> Runner | str | None:
    """The runner for ``name`` (``"builtin"`` for the agent's own methods), or None when not available."""
    _discover(name)
    return _METHODS.get(name)


def is_available(name: str) -> bool:
    return get_method(name) is not None


def registered_methods() -> list[str]:
    return sorted(_METHODS)


def outcome_from(value: Any) -> MethodOutcome:
    """Accept a MethodOutcome, a dict with the same keys, or None (= started, nothing to record yet)."""
    if isinstance(value, MethodOutcome):
        return value
    if value is None:
        return MethodOutcome(status="started")
    if isinstance(value, dict):
        return MethodOutcome(
            status=str(value.get("status") or "run"),
            findings=list(value.get("findings") or []),
            notes=[str(n) for n in value.get("notes") or []],
            detail=dict(value.get("detail") or {}),
        )
    return MethodOutcome(status="run", detail={"returned": repr(value)[:200]})


for _builtin in ("google_reviews", "website_check", "booking_flow_test"):
    register_method(_builtin, BUILTIN)

__all__ = [
    "BUILTIN",
    "NOT_AVAILABLE",
    "MethodCall",
    "MethodOutcome",
    "get_method",
    "is_available",
    "outcome_from",
    "register_method",
    "registered_methods",
    "unregister_method",
]
