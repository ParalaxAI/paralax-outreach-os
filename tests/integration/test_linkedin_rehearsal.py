"""``paralax linkedin-rehearsal`` (owner, 2 Dec 2026): three simulated days on a fake LinkedIn, through the
real planner, gates and outbox. Each guardrail must show in the report."""

from __future__ import annotations

import logging

from paralax.orchestrator.linkedin_rehearsal import run


def test_rehearsal_shows_every_linkedin_guardrail() -> None:
    logging.disable(logging.ERROR)
    try:
        report = run()
    finally:
        logging.disable(logging.NOTSET)
    assert "Nothing reached LinkedIn" in report
    monday = report.split("Monday")[1].split("Overnight")[0]
    # owner, 10 Dec 2026 (D1): 25 requests a day (was 15); the scenario now has 30 people (29 good notes)
    assert "Sent: 25 connection request(s), 0 message(s)." in monday  # the daily cap
    assert "Held for the next working day (over today's cap, not dropped): 4." in monday
    assert "compliance:linkedin_note_link" in monday and "compliance:linkedin_note_pitch" in monday
    tuesday = report.split("Tuesday:")[1].split("Wednesday:")[0]
    assert "Sent: 4 connection request(s), 6 message(s)." in tuesday
    assert "compliance:linkedin_not_connected" in tuesday
    assert "compliance:linkedin_max_unanswered" in report
    assert "Account status afterwards: paused" in report
    assert "Requests LinkedIn received after the warning: 0." in report
    assert "A connection request: BLOCKED (health: health:go_live_hold)." in report
    assert "A profile read: REFUSED (testing_mode_no_reads)." in report
    for line in report.splitlines():  # pacing: never two LinkedIn actions closer than 2 minutes
        if "after the previous" in line:
            gap = line.rsplit("(", 1)[1]
            minutes = int(gap.split(" min")[0]) if " min" in gap else 0
            assert minutes >= 2, line
