"""Lead-state machine (SOP V3). Pure and table-driven.

This module defines WHICH transitions are legal. WHEN they happen comes from each lead's plan
(defaults + approved decisions), never from constants here.
"""

from __future__ import annotations

from enum import StrEnum


class LeadState(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    ENGAGED = "engaged"
    REPLIED = "replied"
    WARM = "warm"
    MEETING_BOOKED = "meeting_booked"
    PROPOSAL_SENT = "proposal_sent"
    WON = "won"
    LOST = "lost"
    COLD = "cold"
    DO_NOT_CONTACT = "do_not_contact"


S = LeadState

TRANSITIONS: dict[LeadState, frozenset[LeadState]] = {
    S.NEW: frozenset({S.CONTACTED, S.DO_NOT_CONTACT}),
    S.CONTACTED: frozenset({S.ENGAGED, S.REPLIED, S.COLD, S.DO_NOT_CONTACT}),
    S.ENGAGED: frozenset({S.REPLIED, S.WARM, S.DO_NOT_CONTACT}),
    S.REPLIED: frozenset({S.REPLIED, S.WARM, S.MEETING_BOOKED, S.LOST, S.DO_NOT_CONTACT}),
    S.WARM: frozenset({S.REPLIED, S.MEETING_BOOKED, S.COLD, S.LOST, S.DO_NOT_CONTACT}),
    S.MEETING_BOOKED: frozenset({S.PROPOSAL_SENT, S.WARM, S.LOST, S.DO_NOT_CONTACT}),
    S.PROPOSAL_SENT: frozenset({S.WON, S.LOST, S.WARM, S.DO_NOT_CONTACT}),
    S.COLD: frozenset({S.CONTACTED, S.DO_NOT_CONTACT}),
    S.WON: frozenset(),
    S.LOST: frozenset({S.DO_NOT_CONTACT}),
    S.DO_NOT_CONTACT: frozenset(),
}

TERMINAL: frozenset[LeadState] = frozenset({S.WON, S.DO_NOT_CONTACT})
# Lost is terminal for automation; only an admin may re-open it (to Warm), with a reason.
ADMIN_REOPEN: dict[LeadState, frozenset[LeadState]] = {S.LOST: frozenset({S.WARM})}
# States from which no outbound message may be sent.
NO_OUTREACH: frozenset[LeadState] = frozenset({S.WON, S.LOST, S.DO_NOT_CONTACT})


class IllegalTransition(ValueError):
    def __init__(self, src: LeadState, dst: LeadState) -> None:
        super().__init__(f"illegal lead transition {src} -> {dst}")
        self.src, self.dst = src, dst


def can_transition(src: LeadState | str, dst: LeadState | str, *, admin: bool = False) -> bool:
    s, d = LeadState(src), LeadState(dst)
    if d in TRANSITIONS[s]:
        return True
    return admin and d in ADMIN_REOPEN.get(s, frozenset())


def check_transition(src: LeadState | str, dst: LeadState | str, *, admin: bool = False) -> LeadState:
    s, d = LeadState(src), LeadState(dst)
    if not can_transition(s, d, admin=admin):
        raise IllegalTransition(s, d)
    return d


def may_receive_outreach(state: LeadState | str) -> bool:
    return LeadState(state) not in NO_OUTREACH
