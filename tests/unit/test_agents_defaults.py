from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from paralax.agents.defaults import POLICY_SCOPE_KEYS, effective_defaults, policy_applies
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import Policy
from paralax.orchestrator.gates.runner import _POLICY_SCOPE_KEYS

KB = KnowledgeBase(
    agent="tester",
    root=Path("."),
    defaults={"content": {"max_words": {"email": 80, "chat": 60}, "single_question": True}, "flat.key": 7},
)


def _policy(session, key, value, *, campaign_id=None, scope_filter=None, at=None) -> Policy:
    p = Policy(campaign_id=campaign_id, scope_filter=scope_filter or {}, default_key=key, value=value)
    if at is not None:
        p.created_at = at
    session.add(p)
    session.flush()
    return p


def test_scope_keys_match_the_send_gates() -> None:
    assert POLICY_SCOPE_KEYS == _POLICY_SCOPE_KEYS


def test_defaults_only(session) -> None:
    eff = effective_defaults(session, "tester", campaign_id="c1", scope={}, kb=KB)
    assert eff.get("content.max_words.email") == 80
    assert eff.get("content.max_words") == {"email": 80, "chat": 60}
    assert eff.get("flat.key") == 7
    assert eff.get("missing.key", "x") == "x"
    assert eff.source("content.max_words.email") == "default"
    assert eff.source("missing.key") == "missing"
    assert eff.policies == {}


def test_global_then_campaign_then_segment(session) -> None:
    t = datetime(2026, 11, 1, tzinfo=UTC)
    g = _policy(session, "content.max_words.email", 90, at=t)
    c = _policy(session, "content.max_words.email", 100, campaign_id="c1", at=t)
    s = _policy(
        session, "content.max_words.email", 120, campaign_id="c1", scope_filter={"priority": "P1"}, at=t
    )
    s2 = _policy(
        session,
        "content.max_words.email",
        130,
        campaign_id="c1",
        scope_filter={"priority": "P1", "channel": "email"},
        at=t,
    )
    _policy(
        session, "content.max_words.email", 999, campaign_id="c1", scope_filter={"segment": "x"}
    )  # unknown key
    _policy(session, "content.max_words.email", 555, campaign_id="other")
    revoked = _policy(session, "content.single_question", False, campaign_id="c1")
    revoked.active = False

    other = effective_defaults(session, "tester", campaign_id="c2", scope={}, kb=KB)
    assert (
        other.get("content.max_words.email") == 90
        and other.source("content.max_words.email") == f"policy:{g.id}"
    )

    camp = effective_defaults(session, "tester", campaign_id="c1", scope={"priority": "P2"}, kb=KB)
    assert (
        camp.get("content.max_words.email") == 100
        and camp.source("content.max_words.email") == f"policy:{c.id}"
    )
    assert camp.get("content.single_question") is True  # inactive policy ignored

    seg = effective_defaults(session, "tester", campaign_id="c1", scope={"priority": "P1"}, kb=KB)
    assert (
        seg.get("content.max_words.email") == 120
        and seg.source("content.max_words.email") == f"policy:{s.id}"
    )

    most = effective_defaults(
        session, "tester", campaign_id="c1", scope={"priority": "P1", "channel": "email"}, kb=KB
    )
    assert most.get("content.max_words.email") == 130 and most.policy_for("content.max_words.email") == s2.id
    assert most.get("content.max_words") == {"email": 130, "chat": 60}
    assert most.default_value("content.max_words.email") == 80
    assert most.policies == {"content.max_words.email": 130}  # the Gate 6/7 shape


def test_policy_applies_rules() -> None:
    assert policy_applies({}, {})
    assert policy_applies({"priority": ["P1", "P2"]}, {"priority": "P2"})
    assert not policy_applies({"priority": "P1"}, {})
    assert not policy_applies({"segment": "x"}, {"segment": "x"})
