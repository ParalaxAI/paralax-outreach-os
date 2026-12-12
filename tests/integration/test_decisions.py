from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from paralax.agents.base import ProposedDecision
from paralax.agents.defaults import effective_defaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import Approval, Decision, DecisionLog, Event, Job, Policy, User
from paralax.orchestrator import queue
from paralax.services import decisions as svc
from paralax.services.campaigns import StaleApproval, decide_approval

KEY = "content.max_words.email"
KB = KnowledgeBase(
    agent="tester",
    root=Path("."),
    defaults={"content": {"max_words": {"email": 80}}, "channel": {"video": False}},
    locked_keys=frozenset({"safety.never_do_x"}),
)


@pytest.fixture
def user(session) -> User:
    u = User(name="Founder", email="f@example.test", password_hash="x", role="admin")  # noqa: S106
    session.add(u)
    session.flush()
    return u


def _propose(session, clock, value=100, *, key=KEY, job_id=None, scope_ref=None, log_id=None) -> Decision:
    return svc.propose(
        session,
        agent="tester",
        proposal=ProposedDecision(
            default_key=key,
            proposed_value=value,
            scope_type="lead",
            scope_ref=scope_ref or {"lead_id": "lead-1", "priority": "P1"},
            reasoning="longer email for a detailed finding",
            evidence_finding_ids=["f1"],
            expected_effect="+reply rate",
            cost_estimate="none",
            risk="lower read rate",
            confidence=0.7,
        ),
        campaign_id="camp-1",
        job_id=job_id,
        clock=clock,
        decision_log_id=log_id,
        kb=KB,
    )


def _approvals(session) -> list[Approval]:
    return list(session.scalars(select(Approval).where(Approval.kind == "decision")))


def test_propose_creates_pending_decision_and_approval(session, clock) -> None:
    d = _propose(session, clock)
    assert d.status == "pending" and d.default_value == 80 and d.proposed_value == 100
    (a,) = _approvals(session)
    assert d.approval_id == a.id and a.subject_type == "decision" and a.subject_id == d.id
    assert a.snapshot["proposed_value"] == 100 and a.snapshot_hash == svc.decision_hash(d)
    assert svc.decision_basis(session, d) == f"approval:{a.id}"


@pytest.mark.parametrize(
    "key",
    [
        "evidence.require_finding",
        "dnc.ignore_suppression",
        "content.no_links_first_touch",
        "platform_limit.linkedin_invites",
        "safety.never_do_x",
        "safety.never_do_x.sub",
        # sending limits: only the owner sets them, in the Sending limits card (final review, 13 Dec 2026)
        "account.limits",
        "account.limits.daily_actions",
        "account.limits.whatsapp_new_chats_per_day",
        "limits.per_day.linkedin",
    ],
)
def test_locked_key_is_auto_rejected_without_approval(session, clock, key) -> None:
    log = DecisionLog(agent="tester", kind="proposal", choice="x")
    session.add(log)
    session.flush()
    d = _propose(session, clock, True, key=key, log_id=log.id)
    assert d.status == "rejected" and d.approval_id is None
    assert _approvals(session) == []
    assert log.kind == "blocked"
    assert svc.decision_basis(session, d) == "locked_rule"


def test_approve_widen_autoapprove_revoke_cycle(session, clock, user) -> None:
    d1 = _propose(session, clock, job_id="job-1")
    svc.decide_decision(session, d1.id, user=user, decision="approved", widen_to="campaign", clock=clock)
    assert d1.status == "approved"
    (policy,) = session.scalars(select(Policy)).all()
    assert (policy.campaign_id, policy.scope_filter, policy.value, policy.source_decision_id) == (
        "camp-1",
        {},
        100,
        d1.id,
    )

    d2 = _propose(session, clock, job_id="job-2", scope_ref={"lead_id": "lead-2"})
    assert d2.status == "approved" and d2.approval_id is None
    assert svc.decision_basis(session, d2) == f"policy:{policy.id}"
    assert len(_approvals(session)) == 1  # no second approval

    eff = effective_defaults(session, "tester", campaign_id="camp-1", scope={}, kb=KB)
    assert eff.get(KEY) == 100 and eff.source(KEY) == f"policy:{policy.id}"

    d_other = _propose(session, clock, 150, job_id="job-3")  # different value: not covered
    assert d_other.status == "pending"

    svc.revoke_policy(session, policy.id, user=user, clock=clock)
    assert policy.active is False and policy.revoked_at is not None
    eff = effective_defaults(session, "tester", campaign_id="camp-1", scope={}, kb=KB)
    assert eff.get(KEY) == 80 and eff.source(KEY) == "default"
    d3 = _propose(session, clock, job_id="job-4")
    assert d3.status == "pending" and d3.approval_id is not None


def test_widen_from_approval_notes_and_segment(session, clock, user) -> None:
    d = _propose(session, clock, job_id="j1")
    decide_approval(
        session, d.approval_id, user=user, decision="approved", notes="ok\nwiden: global", clock=clock
    )
    (p,) = session.scalars(select(Policy)).all()
    assert p.campaign_id is None and p.value == 100

    d2 = _propose(session, clock, True, key="channel.video", job_id="j2")
    svc.decide_decision(
        session,
        d2.id,
        user=user,
        decision="approved",
        widen_to="segment",
        scope_filter={"priority": "P1"},
        clock=clock,
    )
    seg = session.scalars(select(Policy).where(Policy.default_key == "channel.video")).one()
    assert seg.campaign_id == "camp-1" and seg.scope_filter == {"priority": "P1"}
    p1 = effective_defaults(session, "tester", campaign_id="camp-1", scope={"priority": "P1"}, kb=KB)
    p3 = effective_defaults(session, "tester", campaign_id="camp-1", scope={"priority": "P3"}, kb=KB)
    assert p1.get("channel.video") is True and p3.get("channel.video") is False

    covered = _propose(session, clock, True, key="channel.video", job_id="j3")  # a P1 lead: segment policy
    assert covered.status == "approved" and covered.approval_id is None

    d3 = _propose(
        session, clock, True, key="channel.video", job_id="j4", scope_ref={"lead_id": "l9", "priority": "P3"}
    )
    assert d3.status == "pending"
    with pytest.raises(svc.DecisionError):
        svc.decide_decision(
            session,
            d3.id,
            user=user,
            decision="approved",
            widen_to="segment",
            scope_filter={"segment": "x"},
            clock=clock,
        )
    assert d3.status == "pending"  # validation happens before anything is decided


def test_waiting_jobs_resume_on_approve_and_reject(session, clock, user) -> None:
    d_ok, d_no = _propose(session, clock, job_id="a"), _propose(session, clock, 120, job_id="b")
    j1 = queue.enqueue(session, kind="agent.tester", idempotency_key="k1", clock=clock)
    j2 = queue.enqueue(session, kind="agent.tester", idempotency_key="k2", clock=clock)
    queue.set_waiting(session, j1, f"decision:{d_ok.id}")
    queue.set_waiting(session, j2, f"decision:{d_no.id}")

    svc.decide_decision(session, d_ok.id, user=user, decision="approved", clock=clock)
    assert session.get(Job, j1.id).status == "queued" and session.get(Job, j2.id).status == "waiting"
    svc.decide_decision(session, d_no.id, user=user, decision="rejected", clock=clock)
    assert d_no.status == "rejected" and session.get(Job, j2.id).status == "queued"
    ev = session.scalars(
        select(Event).where(Event.type == "decision.decided", Event.entity_id == d_ok.id)
    ).one()
    assert ev.payload["jobs_resumed"] == 1


def test_stale_snapshot_is_refused(session, clock, user) -> None:
    d = _propose(session, clock)
    d.proposed_value = 500  # changed after the approval was requested
    session.flush()
    with pytest.raises(StaleApproval):
        svc.decide_decision(session, d.id, user=user, decision="approved", clock=clock)
    assert d.status == "pending"


def test_propose_is_idempotent_per_job(session, clock) -> None:
    a = _propose(session, clock, job_id="same")
    b = _propose(session, clock, job_id="same")
    assert a.id == b.id and len(_approvals(session)) == 1


def test_bulk_approval_and_approval_rate(session, clock, user) -> None:
    ds = [_propose(session, clock, job_id=f"j{i}", scope_ref={"lead_id": f"l{i}"}) for i in range(3)]
    locked = _propose(session, clock, key="evidence.x", job_id="jx")
    res = svc.decide_decisions_bulk(
        session, [d.id for d in ds[:2]] + [locked.id], user=user, decision="approved", clock=clock
    )
    assert res.decided == [ds[0].id, ds[1].id]
    assert locked.id in res.errors
    svc.decide_decision(session, ds[2].id, user=user, decision="rejected", clock=clock)
    assert svc.proposal_stats(session, "tester") == {"pending": 0, "approved": 2, "rejected": 1}
    assert svc.proposal_approval_rate(session, "tester") == pytest.approx(2 / 3)
    assert svc.proposal_approval_rate(session, "tester", campaign_id="nope") is None


def test_decisions_module_is_loaded_for_approvals() -> None:
    from paralax.services.campaigns import APPROVAL_EFFECTS, SUBJECT_HASHERS, load_approval_modules

    load_approval_modules()
    assert "decision" in APPROVAL_EFFECTS and "decision" in SUBJECT_HASHERS
