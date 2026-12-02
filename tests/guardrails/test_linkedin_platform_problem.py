"""Locked (owner, 2 Dec 2026): the LinkedIn account is permanent, so ONE warning, limit or refusal from the
platform stops Paralax using it at once: sends pause the account (found by its Unipile id), and a profile read
that hits a problem pauses it too, so the next read is refused. A human resumes it."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.db.models import AccountPool, Alert, SendingAccount
from paralax.orchestrator.errors import ChannelProblem

pytestmark = pytest.mark.guardrail


def _account(session) -> SendingAccount:
    pool = AccountPool(channel="linkedin", name="LinkedIn pool")
    session.add(pool)
    session.flush()
    acc = SendingAccount(
        pool_id=pool.id,
        channel="linkedin",
        provider="unipile",
        address="harman",
        provider_account_ref="acc_01unipile",
        status="active",
    )
    session.add(acc)
    session.flush()
    return acc


def test_a_send_problem_with_the_unipile_id_pauses_our_account(session, clock) -> None:
    from paralax.orchestrator.queue import _pause_account

    acc = _account(session)
    job = SimpleNamespace(kind="message.send", id="job-1", campaign_id=None)  # only these are read
    _pause_account(
        session,
        ChannelProblem("422 provider/too_many_requests", account_id="acc_01unipile"),
        job=job,
        clock=clock,
        notifier=None,
    )
    assert acc.status == "paused"
    assert session.scalars(select(Alert).where(Alert.kind == "sending_paused")).first() is not None


def test_a_read_that_hits_a_problem_pauses_the_account(session, clock, monkeypatch) -> None:
    from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
    from paralax.orchestrator import linkedin_budget

    acc = _account(session)
    monkeypatch.setattr(linkedin_budget, "reserve_profile_read", lambda *a, **k: acc)

    class Refusing:
        def read_profile(self, account_id, ref):
            raise ChannelProblem(
                "unipile v2 GET /users -> 429 provider/too_many_requests", account_id=account_id
            )

    reader = BudgetedProfileReader(
        Refusing(), implementation="unipile", session=session, campaign_id="c1", clock=clock
    )
    with pytest.raises(ChannelProblem):
        reader.read_profile("feras", agent="person_profiler", lead_id="l1", sn_gap="x")
    assert acc.status == "paused"
    alert = session.scalars(select(Alert).where(Alert.kind == "sending_paused")).one()
    assert "harman" in alert.subject
