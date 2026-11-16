"""The Channel Operator's playbook (agents/channel_operator/defaults.yaml) states hard limits; the code in the
orchestrator enforces them. Nothing tied the two together, so a number could drift in one place. Each test
compares a number the playbook states with the number the code uses. Where the owner chose a different number
on purpose, the test pins the difference and names the decision, so a NEW difference still fails."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from paralax.agents.knowledge import KnowledgeBase
from paralax.compliance.base import get_pack
from paralax.orchestrator import account_health, linkedin_budget, send_planner, warmup

pytestmark = pytest.mark.guardrail

PLAYBOOK: dict[str, Any] = dict(KnowledgeBase.load("channel_operator").defaults)


def _leaves(node: Any, prefix: str = "") -> list[tuple[str, Any]]:
    if isinstance(node, dict):
        out: list[tuple[str, Any]] = []
        for k, v in node.items():
            out += _leaves(v, f"{prefix}.{k}" if prefix else str(k))
        return out
    return [(prefix, node)]


def _at(node: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(path)
        node = node[part]
    return node


# The fallback numbers the health code uses if the playbook file cannot load must equal the playbook's own.
# Differences the owner or the build chose on purpose are listed here with the reason.
KNOWN_FALLBACK_DIFFERENCES: dict[str, str] = {}


def _fallback_drift(fallback: dict[str, Any]) -> list[str]:
    drift = []
    for path, value in _leaves(fallback):
        if path in KNOWN_FALLBACK_DIFFERENCES:
            continue
        try:
            theirs = _at(PLAYBOOK, path)
        except KeyError:
            drift.append(f"{path}: in the code ({value!r}) but not in the playbook")
            continue
        if theirs != value:
            drift.append(f"{path}: code {value!r}, playbook {theirs!r}")
    return drift


def test_the_health_fallback_numbers_equal_the_playbooks() -> None:
    drift = _fallback_drift(account_health._FALLBACK)  # noqa: SLF001
    assert not drift, "the health code and the playbook disagree:\n" + "\n".join(drift)


def test_the_comparison_really_catches_a_drift() -> None:
    changed = copy.deepcopy(account_health._FALLBACK)  # noqa: SLF001
    changed["throttle"]["cut_fraction"] = 0.6  # the playbook says 0.5
    changed["whatsapp"]["rest"]["long_rest_days"] = 3  # the playbook says 7
    changed["whatsapp"]["invented_key"] = 1  # not in the playbook at all
    found = _fallback_drift(changed)
    assert len(found) == 3
    assert any("throttle.cut_fraction" in f for f in found)
    assert any("whatsapp.rest.long_rest_days" in f for f in found)
    assert any("invented_key" in f and "not in the playbook" in f for f in found)


def test_whatsapp_pacing_stays_inside_the_playbook() -> None:
    code = send_planner.PACING["whatsapp"]
    lo, hi = code["new_chat_gap_seconds"]
    book = PLAYBOOK["jitter"]["whatsapp_new_chat"]
    # the planner keeps a tighter top end than the playbook (Day-4 brief: 3-12 min, the playbook says 3-15)
    assert lo >= book["min_seconds"] and hi <= book["max_seconds"]
    assert code["min_any_gap_seconds"] == PLAYBOOK["jitter"]["whatsapp_any_message_min_seconds"] == 20
    assert send_planner.MIN_ANY_GAP_FLOOR_SECONDS == 20  # the floor no config can go below


def test_the_unanswered_cap_and_per_recipient_caps_match() -> None:
    pack = get_pack("AE")
    assert pack is not None
    book = PLAYBOOK["locked_reference"]["whatsapp_max_unanswered"]
    assert pack.rules["whatsapp"]["max_unanswered"] == book == 2
    cap = pack.rules["whatsapp_recipient_cap"]
    assert cap["per_day"] == PLAYBOOK["whatsapp"]["number"]["max_first_touch_per_company_per_day"] == 1


def test_the_allowed_hours_match() -> None:
    pack = get_pack("AE")
    assert pack is not None
    book = PLAYBOOK["locked_reference"]["allowed_hours_uae"]
    assert pack.rules["allowed_hours"]["weekdays"] == [0, 1, 2, 3, 4]  # Monday to Friday
    hours = pack.rules["allowed_hours"]
    assert hours["start"] == book["from"] and hours["end"] == book["to"]
    assert pack.rules["timezone"] == book["tz"]


def test_the_warmup_follows_the_owners_numbers_and_the_playbooks_wait() -> None:
    cfg = warmup.WARMUP_DEFAULTS
    # OWNER DECISION 10 Nov 2026 overrides CO-044's "start at 5 a day": 10 a day on days 1-3, 15 on 4-7
    stages = [(s["from_day"], s["to_day"], s["new_chats_per_day"]) for s in cfg["stages"]]
    assert stages == [(1, 3, 10), (4, 7, 15)]
    assert "10 Nov 2026" in cfg["decision_ref"]
    number = PLAYBOOK["whatsapp"]["number"]
    assert cfg["post_connect_wait_hours"] == number["post_connect_wait_hours"] == 24
    assert cfg["stages"][-1]["to_day"] == number["warmup_days"] == 7
    assert cfg["first_raise_to"] == number["default_new_chats_per_day"] == 20  # a raise is only ever proposed


def test_the_linkedin_budget_matches() -> None:
    book = PLAYBOOK["linkedin"]["account"]["profile_reads_per_account_per_day"]
    assert linkedin_budget.PROFILE_READ_DAILY_CAP == book


def test_the_linkedin_note_limit_difference_is_known() -> None:
    pack = get_pack("AE")
    assert pack is not None
    # The playbook says a note is at most 200 characters (CO-054). The compliance pack only blocks a note over
    # 300; the Copywriter holds itself to 200 (content.max_chars.linkedin_note), so a 201-300 character note
    # would pass the gate but is never written. Pinned here so a change to either number is noticed.
    assert PLAYBOOK["locked_reference"]["linkedin_note_max_chars"] == 200
    assert pack.rules["linkedin"]["note_max_chars"] == 300
    copywriter = KnowledgeBase.load("copywriter").defaults
    assert copywriter["content"]["max_chars"]["linkedin_note"] == 200
