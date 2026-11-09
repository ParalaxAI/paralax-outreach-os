"""The same Google place returned by several searches must not flood the company timeline with merge events
(owner report 9 Nov: ~64 identical 'merged' events on one dealer)."""

from __future__ import annotations

from paralax.agents.market_mapper.persist import _merge_summary


def _m(kept: str, merged: list[str], rule: str = "MM-016", key: str = "place_id:p1") -> dict:
    return {"kept": kept, "merged": merged, "rule": rule, "keys": [key], "similarity": None}


def test_repeated_hits_of_one_listing_collapse_into_one_summary() -> None:
    # 8 search hits of the same listing ref: 7 raw merges all keyed on the same ref
    merges = [_m("p1#en", ["p1#en"]) for _ in range(7)]
    row = {"ref": "p1#en", "refs": ["p1#en"] * 8}
    out = _merge_summary(row, {"p1#en": merges})
    assert out == {
        "kept": "p1#en",
        "merged": [],
        "repeat_hits": 7,
        "rules": ["MM-016"],
        "keys": ["place_id:p1"],
        "similarity": None,
    }


def test_real_merges_are_listed_once_each() -> None:
    a = _m("p1#en", ["p1#ar"])
    b = _m("p1#en", ["site-acme"], rule="MM-017", key="domain:acme.ae")
    row = {"ref": "p1#en", "refs": ["p1#en", "p1#ar", "p1#ar", "site-acme"]}
    out = _merge_summary(row, {"p1#en": [a, b], "p1#ar": [a]})
    assert out["merged"] == ["p1#ar", "site-acme"] and out["repeat_hits"] == 0
    assert out["rules"] == ["MM-016", "MM-017"]


def test_no_merges_no_event() -> None:
    assert _merge_summary({"ref": "x", "refs": ["x"]}, {}) is None
