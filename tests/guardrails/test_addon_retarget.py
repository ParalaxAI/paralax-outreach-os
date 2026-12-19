"""Retargeted audience history cannot restart cold outreach through an older approval."""

import pytest

from tests.guardrails.builders import build_world

pytestmark = pytest.mark.guardrail


def test_retargeted_parent_blocks_new_cold_outreach_and_still_checks_all_nine_gates(session, clock):
    world = build_world(session, clock, channel="email")
    world.campaign.options = {**world.campaign.options, "retargeted_by": "replacement-campaign"}
    report = world.run()
    assert len(report.checked) == 9
    assert not report.allowed
    assert "dnc:audience_superseded_for_new_outreach" in report.reasons()
