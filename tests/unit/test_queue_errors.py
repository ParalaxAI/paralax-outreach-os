from __future__ import annotations

from paralax.orchestrator.errors import ChannelProblem, OutcomeUnknown, Permanent, Retryable
from paralax.orchestrator.handlers import get_handler, handler, registered_kinds, unregister


def test_channel_problem_carries_account_and_reason() -> None:
    e = ChannelProblem("smtp 535", account_id="acct-1")
    assert e.reason == "smtp 535" and e.account_id == "acct-1"
    assert "acct-1" in str(e)
    assert ChannelProblem("x").account_id is None


def test_error_classes_are_distinct() -> None:
    for cls in (Retryable, Permanent, ChannelProblem, OutcomeUnknown):
        assert issubclass(cls, Exception)
    assert not issubclass(Permanent, Retryable)


def test_handler_registry_rejects_conflicting_kind() -> None:
    import pytest

    @handler("test.unit.kind")
    def a(ctx, job):
        return None

    try:
        assert get_handler("test.unit.kind") is a
        assert "test.unit.kind" in registered_kinds()
        with pytest.raises(ValueError):
            handler("test.unit.kind")(lambda ctx, job: None)
    finally:
        unregister("test.unit.kind")
    assert get_handler("test.unit.kind") is None
