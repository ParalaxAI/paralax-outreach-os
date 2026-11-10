"""Testing mode (owner, 10 Nov 2026): while the go-live hold is on agents may run unqualified;
going live makes the qualification check strict again."""

from __future__ import annotations

import pytest

from paralax.services import ops
from paralax.training import is_qualified

pytestmark = pytest.mark.guardrail


def test_unqualified_agent_runs_only_while_held(session, clock) -> None:
    assert not is_qualified(session, "copywriter", "any-model-hash")
    ops.set_go_live_hold(session, held=True, user=None, clock=clock)
    assert is_qualified(session, "copywriter", "any-model-hash")
    from paralax.db.models import User

    admin = User(name="Ronit", email="a@paralax.test", password_hash="x", role="admin")  # noqa: S106
    session.add(admin)
    session.flush()
    ops.set_go_live_hold(session, held=False, user=admin, clock=clock)
    assert not is_qualified(session, "copywriter", "any-model-hash")
