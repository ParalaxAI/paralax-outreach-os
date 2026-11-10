"""The demo's relaxed sending hours exist only while the demo runner sets the module flag; by default the UAE
hours and the weekend rule are fully enforced."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from paralax.compliance.base import get_pack
from paralax.orchestrator import sandbox

pytestmark = pytest.mark.guardrail

SATURDAY_NOON = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
TUESDAY_3AM = datetime(2026, 11, 10, 23, 0, tzinfo=UTC)


def test_hours_are_enforced_unless_the_demo_flag_is_set() -> None:
    pack = get_pack("AE")
    assert sandbox.DEMO_ANYTIME is False
    assert not pack.allowed_now(SATURDAY_NOON) and not pack.allowed_now(TUESDAY_3AM)
    sandbox.DEMO_ANYTIME = True
    try:
        assert pack.allowed_now(SATURDAY_NOON) and pack.allowed_now(TUESDAY_3AM)
    finally:
        sandbox.DEMO_ANYTIME = False
    assert not pack.allowed_now(SATURDAY_NOON)


def test_the_flag_is_never_read_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("DEMO_ANYTIME", "1")
    monkeypatch.setenv("PARALAX_DEMO_ANYTIME", "1")
    assert get_pack("AE").allowed_now(SATURDAY_NOON) is False
