"""Owner, 10 Nov: PARALAX_NEVER_SEND_FROM may be left empty (only dedicated Paralax SIMs are connected).
An empty value must never block connecting a number or sending."""

from __future__ import annotations

from paralax.domain import never_send


def test_empty_never_send_list_blocks_nothing(monkeypatch) -> None:
    monkeypatch.setenv(never_send.ENV_NAME, "")
    assert never_send.never_send_numbers() == frozenset()
    assert never_send.is_never_send("+971501234567") is False
    monkeypatch.setenv(never_send.ENV_NAME, " , ")
    assert never_send.is_never_send("+971501234567") is False
