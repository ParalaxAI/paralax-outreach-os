"""Home: Go live needs an admin and the typed confirmation; the testing-mode banner shows while held."""

from __future__ import annotations

from paralax.services import ops
from tests.web.helpers import post


def test_home_go_live_needs_the_typed_confirmation(factory, clock, admin_client) -> None:
    with factory() as s:
        ops.set_go_live_hold(s, held=True, user=None, clock=clock)
        s.commit()
    page = admin_client.get("/").text
    assert "Testing mode: not live." in page and "Type GO LIVE to confirm" in page
    post(admin_client, "/go-live", {"action": "release", "confirm": "yes"}, page="/")
    with factory() as s:
        assert ops.is_held(s)
    post(admin_client, "/go-live", {"action": "release", "confirm": "GO LIVE"}, page="/")
    with factory() as s:
        assert not ops.is_held(s)
    assert "Testing mode: not live." not in admin_client.get("/").text
