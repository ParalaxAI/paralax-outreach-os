from __future__ import annotations

import itertools

import pytest
from hypothesis import given
from hypothesis import strategies as st

from paralax.domain.lead_states import (
    TERMINAL,
    TRANSITIONS,
    IllegalTransition,
    LeadState,
    can_transition,
    check_transition,
    may_receive_outreach,
)

S = LeadState

# The SOP happy path plus every side exit must be reachable.
HAPPY_PATH = [S.NEW, S.CONTACTED, S.ENGAGED, S.REPLIED, S.WARM, S.MEETING_BOOKED, S.PROPOSAL_SENT, S.WON]


def test_happy_path_is_legal() -> None:
    for a, b in itertools.pairwise(HAPPY_PATH):
        assert can_transition(a, b), (a, b)


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (S.CONTACTED, S.COLD),
        (S.ENGAGED, S.WARM),
        (S.WARM, S.COLD),
        (S.COLD, S.CONTACTED),
        (S.PROPOSAL_SENT, S.LOST),
        (S.PROPOSAL_SENT, S.WARM),
        (S.REPLIED, S.LOST),
    ],
)
def test_sop_side_exits(src: S, dst: S) -> None:
    assert can_transition(src, dst)


def test_every_state_can_reach_do_not_contact_except_terminal() -> None:
    for s in S:
        if s in TERMINAL:
            continue
        assert can_transition(s, S.DO_NOT_CONTACT), s


def test_terminal_states_have_no_exits() -> None:
    for s in TERMINAL:
        for d in S:
            assert not can_transition(s, d), (s, d)


def test_every_illegal_pair_raises() -> None:
    for s, d in itertools.product(S, S):
        if d in TRANSITIONS[s]:
            assert check_transition(s, d) == d
        else:
            with pytest.raises(IllegalTransition):
                check_transition(s, d)


def test_lost_reopen_only_by_admin() -> None:
    assert not can_transition(S.LOST, S.WARM)
    assert can_transition(S.LOST, S.WARM, admin=True)


def test_no_outreach_after_dnc_won_lost() -> None:
    assert not may_receive_outreach(S.DO_NOT_CONTACT)
    assert not may_receive_outreach(S.WON)
    assert not may_receive_outreach(S.LOST)
    assert may_receive_outreach(S.NEW)


@given(st.lists(st.sampled_from(list(S)), max_size=30))
def test_random_walks_never_reach_illegal_state(steps: list[S]) -> None:
    state = S.NEW
    for nxt in steps:
        if can_transition(state, nxt):
            state = nxt
        assert state in TRANSITIONS
        if state in TERMINAL:
            assert not TRANSITIONS[state]
