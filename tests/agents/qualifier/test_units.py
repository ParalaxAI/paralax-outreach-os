"""Qualifier units: the scoring arithmetic, freshness, duties, attribution, priority mapping and order, and
the
calibration statistics."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.qualifier.calibration import evaluate, katz_rr, sample_size_needed
from paralax.agents.qualifier.scoring import (
    Campaign,
    ScoringConfig,
    attributed,
    duty_overlap,
    priority_of,
    rank,
    score_company,
)

TODAY = date(2026, 11, 8)
DEALERS = Campaign(
    industry="used_car_dealers",
    offer_type="speed_to_lead",
    problem="slow_reply",
    do_not_target=("Falcons GT",),
)
CO = {
    "id": "co-1",
    "name": "Dune Line Motors",
    "website": "https://dunelinemotors.example",
    "phones": ["+97165557700"],
}


@pytest.fixture(scope="module")
def defaults() -> EffectiveDefaults:
    return EffectiveDefaults(agent="qualifier", base=dict(KnowledgeBase.load("qualifier").defaults))


@pytest.fixture(scope="module")
def cfg(defaults) -> ScoringConfig:
    return ScoringConfig.from_defaults(defaults)


def job(sid: str, days_ago: int, excerpt: str, title: str = "Sales Coordinator", **kw) -> dict:
    return {
        "id": sid,
        "signal_type": "job_post",
        "title": title,
        "excerpt": excerpt,
        "published_at": (TODAY - timedelta(days=days_ago)).isoformat(),
        "source_url": f"https://www.bayt.com/jobs/{sid}",
        "match_key": "employer: Dune Line Motors",
        **kw,
    }


def review(sid: str, days_ago: int, excerpt: str, via: str = "places_place_details_api") -> dict:
    return {
        "id": sid,
        "signal_type": "review",
        "excerpt": excerpt,
        "via": via,
        "published_at": (TODAY - timedelta(days=days_ago)).isoformat(),
        "source_url": "https://maps.google.com/?cid=1",
    }


def size(sid: str, st: str, value: float) -> dict:
    return {"id": sid, "signal_type": st, "value": value, "source_url": f"https://x.example/{sid}"}


def score(cfg, signals, company=CO, campaign=DEALERS, labels=None):
    return score_company(company, signals, campaign, cfg, today=TODAY, labels=labels)


# -------------------------------------------------------------------------------------- priority (QL-022/023)


@pytest.mark.parametrize(
    ("size_", "hard", "soft", "p"),
    [
        (2, 2, 0, 1),
        (3, 3, 3, 1),
        (2, 1, 2, 2),
        (1, 3, 0, 2),
        (0, 2, 0, 2),
        (3, 0, 0, 3),
        (1, 1, 3, 3),
        (1, 0, 2, 3),
    ],
)
def test_priority_mapping(cfg, size_, hard, soft, p) -> None:
    assert priority_of(size_, hard, soft, cfg)[0] == p


def test_hard_beats_size_inside_p2(cfg) -> None:
    small_hard = score(
        cfg,
        [size("A1", "listings_count", 25), job("A2", 5, "answer customer enquiries, book test drives")],
        company={**CO, "id": "small"},
    )
    big_soft = score(
        cfg,
        [size("B1", "listings_count", 320), review("B2", 20, "no one answered for hours")],
        company={**CO, "id": "big"},
        labels={},
    )
    big_soft_obs = score(
        cfg,
        [
            size("B1", "listings_count", 320),
            review("B2", 20, "no one answered"),
            {
                "id": "B3",
                "signal_type": "website_observation",
                "excerpt": "WhatsApp only",
                "source_url": "https://big.example",
            },
        ],
        company={**CO, "id": "big2"},
        labels={"B3": {"model_dependence": True}},
    )
    assert (small_hard["priority"], big_soft["priority"], big_soft_obs["priority"]) == (
        2,
        2,
        2,
    )  # a complaint = visible
    order = rank([big_soft_obs, small_hard], cfg)
    assert [r["company_id"] for r in order] == ["small", "big2"] and order[0]["rank"] == 1


# ----------------------------------------------------------------------------------------- hard intent


def test_job_post_freshness_windows(cfg) -> None:
    duties = "respond to online enquiries and follow up leads"
    assert score(cfg, [job("E", 30, duties)])["scores"]["hard_intent"]["value"] == 3
    stale = score(cfg, [job("E", 31, duties)])
    assert stale["scores"]["hard_intent"]["value"] == 1 and "stale_hard_signal" in stale["flags"]
    old = score(cfg, [job("E", 91, duties)])
    assert old["scores"]["hard_intent"]["value"] == 0 and old["scores"]["hard_intent"]["evidence"] == []
    assert "Scored 0" in old["scores"]["hard_intent"]["how_judged"]  # a zero says why (QL-028)
    assert old["evidence_not_counted"] == [{"id": "E", "reason": "older_than_90_days"}]


def test_duties_not_titles_decide_the_role(cfg, defaults) -> None:
    role = defaults.get("roles.speed_to_lead")
    assert (
        len(
            duty_overlap({"title": "منسق مبيعات", "excerpt": "للرد على استفسارات العملاء عبر الواتساب"}, role)
        )
        == 2
    )
    adjacent = score(cfg, [job("E", 3, "manage portal leads")])
    assert adjacent["scores"]["hard_intent"]["value"] == 2
    agent = score(cfg, [job("E", 3, "list and sell properties", title="Real Estate Agent")])
    assert agent["scores"]["hard_intent"]["value"] == 0
    assert agent["evidence_not_counted"] == [{"id": "E", "reason": "role_not_replaced"}]


def test_attribution_and_cross_posts(cfg) -> None:
    assert attributed({"match_key": "company page: Dune Line"}, CO)
    assert attributed({"match_key": "dealer page links dunelinemotors.example"}, CO)
    assert not attributed({"match_key": "employer: TalentBridge Recruitment (agency)"}, CO)
    recruiter = score(
        cfg, [job("E", 3, "answer customer enquiries", match_key="employer: TalentBridge (agency)")]
    )
    assert recruiter["evidence_not_counted"] == [{"id": "E", "reason": "not_attributable"}]
    dup = score(
        cfg,
        [
            job("E1", 7, "manage portal leads, book viewings"),
            job("E2", 5, "manage portal leads, book viewings"),
        ],
    )
    assert dup["evidence_merged"] == [["E1", "E2"]] and dup["scores"]["hard_intent"]["evidence"] == ["E1"]
    assert len(dup["evidence"][0]["urls"]) == 2


def test_complaint_counts_and_review_sources(cfg) -> None:
    three = score(cfg, [review(f"R{i}", 10 * i, "never replied to my WhatsApp") for i in (1, 2, 3)])
    assert three["scores"]["hard_intent"]["value"] == 2 and three["scores"]["soft_intent"]["value"] == 2
    one = score(cfg, [review("R1", 10, "no response for two days"), review("R2", 10, "rude staff")])
    assert one["scores"]["hard_intent"] == {
        "value": 1,
        "evidence": ["R1"],
        "how_judged": one["scores"]["hard_intent"]["how_judged"],
    }
    assert {"id": "R2", "reason": "does_not_name_problem"} in one["evidence_not_counted"]
    scraped = score(cfg, [review("R1", 10, "never replied", via="scraper")])
    assert scraped["evidence_not_counted"] == [{"id": "R1", "reason": "not_approved_source"}]


# ----------------------------------------------------------------------------------------- size + soft


def test_size_thresholds_proxy_and_two_bigs(cfg) -> None:
    assert score(cfg, [size("S", "listings_count", 395)])["scores"]["size"]["value"] == 3
    assert score(cfg, [size("S", "listings_count", 100)])["scores"]["size"]["value"] == 2
    two_bigs = score(cfg, [size("S1", "listings_count", 150), size("S2", "branch_count", 2)])
    assert two_bigs["scores"]["size"] == {
        "value": 3,
        "evidence": ["S1", "S2"],
        "how_judged": two_bigs["scores"]["size"]["how_judged"],
    }
    proxy = score(cfg, [size("S", "review_count", 1800)])
    assert proxy["scores"]["size"]["value"] == 1 and "size_from_proxy_only" in proxy["flags"]


def test_evidence_or_zero_and_soft_rules(cfg) -> None:
    nothing = score(
        cfg,
        [
            {"id": "E", "signal_type": "job_post", "source_url": None, "excerpt": "probably hiring"},
            {"id": "J", "signal_type": "judged", "source_url": None, "evidence_ids": []},
        ],
        company={**CO, "website": None},
    )
    assert all(v["value"] == 0 and v["evidence"] == [] for v in nothing["scores"].values())
    assert {"size_unknown", "low_footprint"} <= set(nothing["flags"]) and nothing["priority"] == 3
    assert {(n["id"], n["reason"]) for n in nothing["evidence_not_counted"]} == {
        ("E", "no_source"),
        ("J", "no_evidence_ids"),
    }
    obs = {
        "id": "O",
        "signal_type": "website_observation",
        "excerpt": "no online booking",
        "source_url": "https://x",
    }
    both_one_item = score(cfg, [obs], labels={"O": {"problem_visible": True, "model_dependence": True}})
    assert both_one_item["scores"]["soft_intent"]["value"] == 2  # 3 needs two different items
    solved = score(cfg, [obs], labels={"O": {"problem_not_visible": True}})
    assert solved["scores"]["soft_intent"]["value"] == 0
    trigger = score(
        cfg, [{"id": "T", "signal_type": "expansion", "source_url": "https://x/news", "excerpt": "new store"}]
    )
    assert trigger["scores"]["soft_intent"]["value"] == 1 and trigger["priority"] == 3
    reuse = score(cfg, [size("S", "listings_count", 300)], labels={"S": {"model_dependence": True}})
    assert reuse["scores"]["soft_intent"]["value"] == 0  # a size item never supports soft intent


def test_exclusion_comes_before_scoring(cfg) -> None:
    res = score(cfg, [size("S", "listings_count", 395)], company={**CO, "name": "Falcons GT Motors"})
    assert res["excluded"] == {"reason": "do_not_target"} and res["scores"] is None
    assert res["priority"] is None and res["counts_in_p3_baseline"] is False


# ----------------------------------------------------------------------------------------- calibration


def test_katz_and_status(defaults) -> None:
    k = katz_rr(12, 60, 5, 60, level=0.95)
    assert round(k["rr"], 2) == 2.4 and [round(x, 2) for x in k["ci"]] == [0.9, 6.39]
    assert (
        evaluate(
            {"contacted": 60, "positive_replies": 12},
            {"contacted": 60, "positive_replies": 5},
            defaults,
            playbook_version="1.0",
        )["status"]
        == "inconclusive"
    )
    assert (
        evaluate(
            {"contacted": 150, "positive_replies": 30},
            {"contacted": 150, "positive_replies": 12},
            defaults,
            playbook_version="1.0",
        )["status"]
        == "pass"
    )
    assert (
        evaluate(
            {"contacted": 30, "positive_replies": 3},
            {"contacted": 30, "positive_replies": 1},
            defaults,
            playbook_version="1.0",
        )["status"]
        == "insufficient_data"
    )
    fail = evaluate(
        {"contacted": 90, "positive_replies": 9},
        {"contacted": 90, "positive_replies": 10},
        defaults,
        playbook_version="1.0",
    )
    assert fail["status"] == "fail" and fail["proposal"]["variables_changed_count"] == 1
    assert fail["proposal"]["new_playbook_version"] == "1.1"
    zero = katz_rr(0, 40, 4, 40, level=0.95)
    assert zero["haldane"] and zero["rr"] > 0


def test_sample_size_needed_uses_the_closest_row(defaults) -> None:
    need = sample_size_needed(0.09, 60, defaults.get("calibration.sample_size_table"))
    assert need["per_group"] == 199 and need["more_per_group"] == 139
