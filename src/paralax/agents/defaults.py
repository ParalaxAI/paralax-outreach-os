"""Effective defaults: an agent's defaults.yaml overlaid with the active approved defaults (``Policy`` rows).

Order (later wins): global policies, then campaign policies, then policies with a matching ``scope_filter``,
the most specific (most filter keys) last; ties by creation time. A filter applies only when every key is a
known scope fact and matches (unknown key -> does not apply), the same rule Gate 6/7 use at send time
(``orchestrator.gates.runner._policy_applies``). ``EffectiveDefaults.policies`` is the ``key -> value``
mapping those gates read.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from paralax.agents.knowledge import KnowledgeBase, KnowledgeBaseNotFound

# Must equal orchestrator.gates.runner._POLICY_SCOPE_KEYS (a unit test pins this).
POLICY_SCOPE_KEYS = frozenset(
    {"channel", "company_id", "lead_id", "campaign_company_id", "priority", "wave", "industry_id", "country"}
)

_MISSING = object()


def policy_applies(scope_filter: Mapping[str, Any], facts: Mapping[str, Any]) -> bool:
    for k, want in (scope_filter or {}).items():
        if k not in POLICY_SCOPE_KEYS:
            return False
        have = facts.get(k)
        if isinstance(want, list | tuple | set):
            if have not in want:
                return False
        elif have != want:
            return False
    return True


def _lookup(tree: Any, key: str) -> Any:
    if isinstance(tree, Mapping) and key in tree:
        return tree[key]
    node = tree
    for part in key.split("."):
        if isinstance(node, Mapping) and part in node:
            node = node[part]
        else:
            return _MISSING
    return node


@dataclass
class EffectiveDefaults:
    agent: str
    base: dict[str, Any] = field(default_factory=dict)
    overrides: dict[str, tuple[Any, str]] = field(default_factory=dict)  # key -> (value, policy id)

    def get(self, key: str, default: Any = None) -> Any:
        if key in self.overrides:
            return self.overrides[key][0]
        value = _lookup(self.base, key)
        if value is _MISSING:
            return default
        if isinstance(value, Mapping):  # a subtree: apply overrides that sit under it
            merged = {**value}
            prefix = key + "."
            for k, (v, _) in self.overrides.items():
                if k.startswith(prefix) and "." not in k[len(prefix) :]:
                    merged[k[len(prefix) :]] = v
            return merged
        return value

    def __contains__(self, key: str) -> bool:
        return key in self.overrides or _lookup(self.base, key) is not _MISSING

    def source(self, key: str) -> str:
        """``policy:<id>`` when an approved default overrides the key, ``default`` when defaults.yaml has it,
        ``missing`` otherwise."""
        if key in self.overrides:
            return f"policy:{self.overrides[key][1]}"
        return "default" if _lookup(self.base, key) is not _MISSING else "missing"

    def default_value(self, key: str, default: Any = None) -> Any:
        """The defaults.yaml value, ignoring policies."""
        value = _lookup(self.base, key)
        return default if value is _MISSING else value

    def policy_for(self, key: str) -> str | None:
        return self.overrides[key][1] if key in self.overrides else None

    @property
    def policies(self) -> dict[str, Any]:
        return {k: v for k, (v, _) in self.overrides.items()}


def active_policies(session: Session, campaign_id: str | None) -> list[Any]:
    from paralax.db.models import Policy

    conds = [Policy.active.is_(True), Policy.revoked_at.is_(None)]
    if campaign_id:
        conds.append(or_(Policy.campaign_id.is_(None), Policy.campaign_id == campaign_id))
    else:
        conds.append(Policy.campaign_id.is_(None))
    return list(session.scalars(select(Policy).where(*conds)).all())


def effective_defaults(
    session: Session,
    agent: str,
    *,
    campaign_id: str | None,
    scope: Mapping[str, Any] | None = None,
    kb: KnowledgeBase | None = None,
) -> EffectiveDefaults:
    if kb is None:
        try:
            kb = KnowledgeBase.load(agent)
        except KnowledgeBaseNotFound:
            kb = None
    base = dict(kb.defaults) if kb is not None else {}
    facts = dict(scope or {})
    rows = [p for p in active_policies(session, campaign_id) if policy_applies(p.scope_filter or {}, facts)]
    rows.sort(
        key=lambda p: (
            bool(p.scope_filter),
            len(p.scope_filter or {}),
            p.campaign_id is not None,
            p.created_at,
            p.id,
        )
    )
    overrides: dict[str, tuple[Any, str]] = {}
    for p in rows:
        overrides[p.default_key] = (p.value, p.id)
    return EffectiveDefaults(agent=agent, base=base, overrides=overrides)
