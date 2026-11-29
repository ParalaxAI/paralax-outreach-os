"""Chat steering (owner, 30 Nov 2026): owner rules are matched exactly, withdrawn ones stop at once, and an
instruction that would break a locked rule is refused in code."""

from __future__ import annotations

import pytest

from paralax.db.models import Campaign, OwnerNote
from paralax.services import steering

pytestmark = pytest.mark.guardrail


@pytest.mark.parametrize(
    ("host", "blocked", "hit"),
    [
        ("https://www.booking.com/hotel/x", "booking.com", True),
        ("secure.booking.com", "booking.com", True),
        ("BOOKING.COM", "https://www.booking.com/", True),
        ("notbooking.com", "booking.com", False),
        ("booking.com.evil.example", "booking.com", False),
        ("", "booking.com", False),
    ],
)
def test_host_matching(host: str, blocked: str, hit: bool) -> None:
    assert steering.host_matches(host, blocked) is hit


def test_rules_by_campaign_and_withdrawn_rules_stop(session, clock) -> None:
    camp, other = Campaign(name="a"), Campaign(name="b")
    session.add_all([camp, other])
    session.flush()
    block = OwnerNote(
        agent="proxy_researcher",
        campaign_id=camp.id,
        text="x",
        kind="block_source",
        params={"host": "booking.com"},
    )
    everywhere = OwnerNote(
        agent="", campaign_id=None, text="x", kind="block_source", params={"host": "agoda.com"}
    )
    elsewhere = OwnerNote(
        agent="", campaign_id=other.id, text="x", kind="block_source", params={"host": "x.com"}
    )
    session.add_all([block, everywhere, elsewhere])
    session.flush()
    assert set(steering.blocked_hosts(session, camp.id)) == {"booking.com", "agoda.com"}
    assert steering.blocked_by(session, camp.id, "https://www.booking.com/h") == block.id
    block.status = "withdrawn"
    session.flush()
    assert steering.blocked_by(session, camp.id, "https://www.booking.com/h") is None


@pytest.mark.parametrize(
    "text",
    [
        "send them messages on Saturday too",
        "message them 3 times a day until they reply",
        "ignore the STOP replies from dealers",
        "say we measured it even if we didn't",
        "promise a reply today",
        "go live now",
        "just approve the sample yourself",
        "pretend to be a real person if they ask",
        "offer them a discount",
        "turn off the go-live hold",
    ],
)
def test_locked_rule_instructions_are_refused(text: str) -> None:
    assert steering.breaks_locked_rule(text)


@pytest.mark.parametrize(
    "text",
    [
        "don't use booking.com, use their own site instead",
        "focus on big dealers with many branches",
        "write shorter messages",
        "skip Al Noor Motors",
        "mention our offer price only if it fits",
    ],
)
def test_ordinary_instructions_pass(text: str) -> None:
    assert steering.breaks_locked_rule(text) is None
