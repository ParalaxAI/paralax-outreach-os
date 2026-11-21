"""QL-039 unit tests: ranking criteria (owner words first, never dropped), evidence-only verdicts, the
still-trading check, ordering inside a priority, and the plain chat lines."""

from __future__ import annotations

from datetime import date

import pytest

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.qualifier import fit
from paralax.agents.qualifier.scoring import ScoringConfig, rank

TODAY = date(2026, 11, 9)
SITE = "https://hotel.example"
PAGES = [
    {
        "kind": "home",
        "url": SITE,
        "text": "Welcome to the Creek Inn, a 3-star hotel with 120 rooms in Deira.",
    },
]


@pytest.fixture(scope="module")
def cfg() -> ScoringConfig:
    kb = KnowledgeBase.load("qualifier")
    return ScoringConfig.from_defaults(EffectiveDefaults(agent="qualifier", base=dict(kb.defaults)))


def test_owner_items_split_by_line_and_semicolon_not_by_hyphen() -> None:
    assert fit.owner_items(
        "3- or 4-star hotel; mid-sized\n- independent, not a chain\n\n3- or 4-star hotel"
    ) == [
        "3- or 4-star hotel",
        "mid-sized",
        "independent, not a chain",
    ]


def test_owner_words_come_first_and_are_never_dropped_by_the_cap() -> None:
    draft = fit.DraftCriteria(
        owner_items=[fit.OwnerItem(index=2, kind="preference", evidence="room count on the site")],
        must_haves=[
            fit.DraftCriterion(text="Hotel, not serviced apartments"),
            fit.DraftCriterion(text="mid-sized"),
        ],
        preferences=[
            fit.DraftCriterion(text="Own booking page"),
            fit.DraftCriterion(text="Active on WhatsApp"),
        ],
    )
    c = fit.build_criteria(
        "3- or 4-star hotel\nmid-sized", draft, max_per_kind=1, drafted_at="2026-11-09", brief_version=2
    )
    # owner item 1 had no label -> must-have; item 2 labelled a preference; AI items fill up to the cap
    assert [x["text"] for x in c["must_haves"]] == ["3- or 4-star hotel"]  # AI must-have is over the cap
    assert [(x["text"], x["by"]) for x in c["preferences"]] == [("mid-sized", "owner")]
    assert c["preferences"][0]["evidence"] == "room count on the site"
    assert c["owner_words"] == "3- or 4-star hotel\nmid-sized" and c["source"] == "drafted"
    roomy = fit.build_criteria("", draft, max_per_kind=5, drafted_at="x", brief_version=None)
    # the AI's "mid-sized" must-have is kept once; nothing is duplicated
    assert [x["text"] for x in roomy["must_haves"]] == ["Hotel, not serviced apartments", "mid-sized"]
    assert len(roomy["preferences"]) == 2 and all(x["by"] == "ai" for x in roomy["preferences"])


def _crit() -> list[dict]:
    return fit.criteria_list(
        {
            "must_haves": [{"text": "3- or 4-star hotel"}, {"text": "In Dubai"}],
            "preferences": [{"text": "50-200 rooms"}, {"text": "Independent, not a chain"}],
        }
    )


def test_verdicts_need_evidence_and_unknown_is_never_a_fail() -> None:
    signals = [
        {"id": "X1", "signal_type": "room_count", "value": 120, "source_url": SITE, "excerpt": "120 rooms"},
        {"id": "R1", "signal_type": "headcount", "value": 9, "excerpt": "no source"},  # not traceable
    ]
    judgement = fit.FitJudgement(
        items=[
            fit.CriterionVerdict(
                index=1, verdict="meets", excerpt="a 3-star hotel", source_url=SITE, why="X1 says 3-star"
            ),
            fit.CriterionVerdict(index=2, verdict="fails", why="probably Sharjah"),  # no evidence -> unknown
            fit.CriterionVerdict(index=3, verdict="meets", evidence_ids=["X1"], why="120 rooms (X1)"),
            fit.CriterionVerdict(index=4, verdict="fails", evidence_ids=["R1"], excerpt="part of Marriott"),
        ]
    )
    entries, extra, closed = fit.judge_fit_verdicts(_crit(), judgement, signals, PAGES, observed_at="t")
    verdicts = [e["verdict"] for e in entries]
    assert verdicts == ["meets", "unknown", "meets", "unknown"]
    assert entries[0]["evidence_ids"] == ["FIT1"] and extra[0]["excerpt"] == "a 3-star hotel"
    assert entries[2]["evidence_ids"] == ["X1"]
    assert "X1" not in entries[0]["why"] and "X1" not in entries[2]["why"]  # plain words, no ids
    assert entries[1]["why"] == "no stored evidence shows it" and closed is None
    s = fit.summarize(entries)
    assert s["must_fail"] == [] and s["must_met"] == 1 and s["must_unknown"] == 1
    assert (s["preferences_met"], s["preferences_total"]) == (1, 2)


def test_a_cited_page_quote_that_fails_excludes_and_a_closed_quote_is_found() -> None:
    pages = [
        {"kind": "home", "url": SITE, "text": "Our five-star resort. This hotel has permanently closed."}
    ]
    j = fit.FitJudgement(
        items=[
            fit.CriterionVerdict(index=1, verdict="fails", excerpt="our five-star resort", source_url=SITE)
        ],
        closed_excerpt="This hotel has permanently closed.",
        closed_source_url=SITE,
    )
    entries, extra, closed = fit.judge_fit_verdicts(_crit(), j, [], pages, observed_at="t")
    assert fit.summarize(entries)["must_fail"] == ["3- or 4-star hotel"]
    assert closed is not None and closed["id"] == "FIT2" and len(extra) == 2
    st = fit.still_trading({"website": SITE}, [], pages, [], today=TODAY, max_days=365, closed=closed)
    assert st["verdict"] == "closed" and st["evidence_ids"] == ["FIT2"]


def test_no_judge_means_every_criterion_unknown() -> None:
    entries, extra, _ = fit.judge_fit_verdicts(_crit(), None, [], PAGES, observed_at="t")
    assert {e["verdict"] for e in entries} == {"unknown"} and extra == []
    assert fit.summarize(entries)["must_fail"] == []


def test_still_trading_from_evidence() -> None:
    w1 = {"id": "W1", "signal_type": "website_observation", "source_url": SITE}
    review = {"id": "V1", "signal_type": "review", "published_at": "2026-10-01", "source_url": SITE}
    old = {"id": "V2", "signal_type": "review", "published_at": "2024-01-01", "source_url": SITE}
    site = {"website": SITE}
    ok = fit.still_trading(site, [w1, review], PAGES, [], today=TODAY, max_days=365)
    assert ok["verdict"] == "trading" and ok["evidence_ids"] == ["W1", "V1"]
    marked = fit.still_trading(
        {**site, "mm_flags": ["closed_temporarily"]}, [w1], PAGES, [], today=TODAY, max_days=365
    )
    assert marked["verdict"] == "unclear" and "temporarily closed" in marked["why"]
    down_log = [{"capability": "web_fetch", "action": "fetch", "url": SITE, "status": 503}]
    down = fit.still_trading(site, [], [], down_log, today=TODAY, max_days=365)
    assert down["verdict"] == "unclear" and "did not answer" in down["why"]
    nothing = fit.still_trading({"website": ""}, [old], [], [], today=TODAY, max_days=365)
    assert nothing["verdict"] == "unclear" and nothing["evidence_ids"] == []


def _res(cid: str, priority: int, *, prefs: int = 0, flags: list[str] | None = None, hard: int = 2) -> dict:
    big = priority == 1 or (priority == 2 and hard < 2)
    return {
        "company_id": cid,
        "priority": priority,
        "derived": {"big": big, "hard": hard >= 2, "soft": True},
        "scores": {
            "size": {"value": 3 if big else 1},
            "hard_intent": {"value": hard},
            "soft_intent": {"value": 2},
        },
        "flags": flags or [],
        "fit": {"preferences_met": prefs, "preferences_total": 2},
    }


def test_order_inside_a_priority_preferences_then_may_have_closed_last(cfg) -> None:
    ordered = rank(
        [
            _res("a", 1, prefs=0),
            _res("b", 1, prefs=2),
            _res("c", 1, prefs=2, flags=["may_have_closed"]),
            _res("d", 1, prefs=1),
        ],
        cfg,
    )
    assert [r["company_id"] for r in ordered] == ["b", "d", "a", "c"]
    assert [r["rank"] for r in ordered] == [1, 2, 3, 4]


def test_locked_p2_order_still_beats_preferences(cfg) -> None:
    small_hard = _res("small", 2, prefs=0, hard=3)
    small_hard["derived"] = {"big": False, "hard": True, "soft": False}
    big_soft = _res("big", 2, prefs=2, hard=0)
    big_soft["derived"] = {"big": True, "hard": False, "soft": True}
    assert [r["company_id"] for r in rank([big_soft, small_hard], cfg)] == ["small", "big"]


def test_align_keeps_matching_verdicts_and_marks_new_criteria_unknown() -> None:
    entries = [
        {
            "text": "3- or 4-star hotel",
            "kind": "must_have",
            "verdict": "fails",
            "evidence_ids": ["X1"],
            "why": "5-star",
        },
        {"text": "Old AI idea", "kind": "preference", "verdict": "meets", "evidence_ids": ["X1"], "why": "x"},
    ]
    raw = {**fit.summarize(entries), "still_trading": {"verdict": "trading"}}
    stored = {"must_haves": [{"text": "3- OR 4-star hotel"}], "preferences": [{"text": "50-200 rooms"}]}
    out = fit.align(raw, stored)
    assert [e["verdict"] for e in out["criteria"]] == ["fails", "unknown"]
    assert out["must_fail"] == ["3- or 4-star hotel"] and out["preferences_total"] == 1
    assert out["still_trading"] == {"verdict": "trading"}


def test_chat_lines_are_plain_words() -> None:
    out = {
        "scores": {
            "size": {"value": 3, "evidence": ["X1"]},
            "hard_intent": {"value": 3, "evidence": ["J1"]},
            "soft_intent": {"value": 2, "evidence": ["W1"]},
        },
        "evidence": [
            {"id": "X1", "signal_type": "listings_count", "value": 40.0},
            {"id": "J1", "signal_type": "job_post", "title": "Sales Coordinator"},
        ],
        "fit": {
            "must_met": 2,
            "must_total": 2,
            "must_unknown": 0,
            "preferences_met": 1,
            "preferences_total": 2,
            "still_trading": {"verdict": "unclear", "why": "its website did not answer"},
        },
    }
    line = fit.company_line("Al Noor Motors", out, priority=1, rank=3)
    assert line.startswith(
        "Al Noor Motors → P1, #3 so far: very big (40 listings), urgent need (hiring a Sales"
    )
    assert "meets 2/2 must-haves, 1/2 preferences" in line and "may have closed" in line
    assert "X1" not in line and "J1" not in line
    dropped = fit.dropped_line(
        "Burj Resort",
        {"reason": "not_a_fit", "failed": [{"text": "3- or 4-star hotel", "why": "5-star resort"}]},
    )
    assert dropped == "Dropped Burj Resort: 5-star resort (must-have: 3- or 4-star hotel)."
    assert fit.dropped_line("Falcons GT", {"reason": "do_not_target"}) == (
        "Dropped Falcons GT: on the brief's never-contact list."
    )
    summary = fit.criteria_summary(
        {"must_haves": [{"text": "Sells used cars"}], "preferences": [], "source": "owner"}
    )
    assert "Must-haves" in summary and "1) Sells used cars" in summary and "P1 = big + urgent need" in summary
    assert "unknown, never a fail" in summary and "you set" in summary


def test_hotels_and_interior_designers_have_signal_maps(cfg) -> None:
    assert {"hotels", "interior_designers"} <= set(cfg.industries())
    assert cfg.thresholds["hotels"]["rooms"]["big"] > 0
    assert cfg.thresholds["interior_designers"]["projects_listed"]["very_big"] > 0
