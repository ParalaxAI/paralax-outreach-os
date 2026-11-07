from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.adapters.base import metered_call
from paralax.adapters.capabilities.notifier import Notifier
from paralax.adapters.impl.notifier_fake import FakeNotifier, LogOnlyNotifier
from paralax.db.models import AdapterCall


def test_metered_call_ok(session, clock) -> None:
    out = metered_call(
        session,
        capability="llm",
        implementation="fake",
        fn=lambda: 42,
        campaign_id="c1",
        job_id="j1",
        cost_usd=0.01,
        units=100,
        clock=clock,
    )
    assert out == 42
    session.flush()
    row = session.scalars(select(AdapterCall)).one()
    assert row.ok and row.error_class == "" and row.started_at == clock.now()
    assert (row.capability, row.implementation, row.campaign_id, row.job_id) == ("llm", "fake", "c1", "j1")
    assert row.cost_usd == 0.01 and row.units == 100 and row.duration_ms >= 0


def test_metered_call_error_recorded_and_reraised(session, clock) -> None:
    def boom() -> None:
        raise TimeoutError("slow")

    with pytest.raises(TimeoutError):
        metered_call(session, capability="places", implementation="google", fn=boom, clock=clock)
    session.flush()
    row = session.scalars(select(AdapterCall)).one()
    assert row.ok is False and row.error_class == "TimeoutError"


def test_notifiers_satisfy_protocol() -> None:
    assert isinstance(FakeNotifier(), Notifier)
    assert isinstance(LogOnlyNotifier(), Notifier)
