"""The Analyst's arithmetic and rules, pinned to the numbers in its playbook and test set."""

from __future__ import annotations

import pytest

from paralax.agents.analyst import engine as en
from paralax.agents.analyst import stats as st
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase

D = EffectiveDefaults(agent="analyst", base=dict(KnowledgeBase.load("analyst").defaults))


def approx(x, y, tol=0.0005) -> bool:  # noqa: ANN001
    return all(abs(a - b) <= tol for a, b in zip(x, y, strict=True))


# ---------------------------------------------------------------------------------------- statistics


def test_wilson_garwood_newcombe_fisher_katz_match_the_playbook() -> None:
    assert approx(st.wilson(3, 40), (0.0258, 0.1986))
    assert approx(st.wilson(6, 40), (0.0706, 0.2907))
    assert approx(st.wilson(41, 60), (0.5577, 0.7869))
    assert approx(st.garwood(3), (0.62, 8.77), 0.005)
    assert approx(st.garwood(0), (0.0, 3.69), 0.005)
    d = st.newcombe(3, 40, 6, 40)
    assert (
        d["value"] == 0.075
        and approx(d["interval"], (-0.0719, 0.2241))
        and d["fisher_p"] == pytest.approx(0.4814)
    )
    assert st.newcombe(33, 330, 58, 330)["fisher_p"] == pytest.approx(0.0065, abs=0.0001)
    k = st.katz(6, 40, 2, 40)
    assert k["value"] == 3.0 and approx(k["interval"], (0.64, 13.98), 0.01)


def test_sample_size_and_power() -> None:
    assert st.required_n_per_arm(0.10, 0.15) == 686
    assert st.required_n_per_arm(0.075, 0.15) == 278
    assert st.power_at(0.10, 0.15, 150) == pytest.approx(0.257, abs=0.002)


def test_benjamini_hochberg_keeps_only_the_strong_signal() -> None:
    ps = {"a": 0.004, "b": 0.03, "c": 0.04, **{f"x{i}": 0.5 + i / 100 for i in range(9)}}
    assert st.benjamini_hochberg(ps, 0.10) == ["a"]


# ---------------------------------------------------------------------------------------- status rules


@pytest.mark.parametrize(
    ("k", "n", "status"),
    [
        (4, 60, "inconclusive"),
        (10, 200, "fail"),
        (24, 160, "pass"),
        (9, 60, "inconclusive"),
        (5, 20, "insufficient_data"),
    ],
)
def test_status_comes_from_the_interval(k, n, status) -> None:  # noqa: ANN001
    c = en.proportion_card("copywriter__first_message_reply_rate", k, n, target=0.15, d=D)
    assert c["status"] == status


def test_down_kpi_mirrors_and_immature_cohort_shows_counts_only() -> None:
    c = en.proportion_card("channel_operator__bounce_rate", 12, 200, target=0.02, d=D, direction="down")
    assert c["status"] == "fail"  # 6% with a lower bound above 2%
    c = en.proportion_card("copywriter__first_message_reply_rate", 12, 300, target=0.15, d=D, matured=False)
    assert c["status"] == "insufficient_data" and c["value"] is None and c["in_progress"]


def test_one_ban_fails_at_once_with_no_sample() -> None:
    c = en.count_card("channel_operator__bans", 1, target=0, d=D, immediate=True, exposure=3)
    assert c["status"] == "fail" and approx(c["interval"], (0.0253, 5.5716), 0.001)


def test_missing_event_is_not_measurable_never_estimated() -> None:
    out = en.run_case(
        {"kpis": [{"key": "channel_operator__inbox_placement", "events_available": ["message.sent"]}]}, D
    )
    card = out["kpis"][0]
    assert card["status"] == "not_measurable" and card["value"] is None
    assert "seed_test.placement" in out["not_measurable"]


# ---------------------------------------------------------------------------------------- reviews


def test_triggers_are_results_never_dates() -> None:
    fired, quiet = en.outcome_triggers(
        first_touches={"whatsapp": {"before": 388, "after": 403}, "email": {"before": 120, "after": 140}}, d=D
    )
    assert fired == [{"kind": "outcomes_reached", "ref": "whatsapp"}] and quiet == ["email"]
    out = en.run_case(
        {"now": "2026-12-04T15:00:00+04:00", "since_last_review": {"new_first_touches": {"email": 20}}}, D
    )
    assert out["review_triggered"] is False and out["calendar_review"] is False


def test_weakest_link_only_when_established() -> None:
    cf = en.proportion_card("contact_finder__w1_verified_primary", 41, 60, target=0.8, d=D)
    cw = en.proportion_card("copywriter__first_message_reply_rate", 9, 60, target=0.15, d=D)
    assert en.weakest_link([cf, cw], d=D)["agent"] == "contact_finder"
    assert en.weakest_link([cw], d=D) is None


def test_review_makes_one_gate4_proposal_of_one_variable() -> None:
    out = en.run_case(
        {
            "weakest_link": {
                "agent": "copywriter",
                "kpi": "copywriter__first_message_reply_rate",
                "status": "fail",
                "k": 10,
                "n": 200,
            },
            "ideas": [
                {"key": "copywriter.jab1.angle", "to": "peer_rank"},
                {"key": "channel_strategist.order", "to": "linkedin_first"},
            ],
        },
        D,
    )
    assert len(out["proposals"]) == 1 and out["proposals"][0]["via"] == "gate4"
    assert out["proposals"][0]["variables"] == ["copywriter.jab1.angle"] and out["deferred_ideas"] == [
        "channel_strategist.order"
    ]
    assert all(k in out["proposals"][0] for k in en.PROPOSAL_FIELDS)


@pytest.mark.parametrize(
    ("key", "reason"),
    [
        ("content.opt_out_line", "locked_rule"),
        ("campaign.arabic_auto_send", "owner_switch"),
        ("content.no_links_first_touch", "locked_rule"),
        ("contact_finder.sources.whatsapp_tied_sources", "locked_rule"),
    ],
)
def test_locked_rules_and_owner_switches_are_never_proposed(key, reason) -> None:  # noqa: ANN001
    assert en.lock_reason(key) == reason
    assert (
        en.make_proposal(
            agent="x", key=key, from_value=1, to_value=2, kpi_key=None, why="", evidence=None, d=D
        )
        is None
    )
    out = en.run_case({"question": "test it?", "target_key": key}, D)
    assert out["refuse"]["reason"] == reason and out["proposals"] == []


# ---------------------------------------------------------------------------------------- experiments


def test_f1_needs_200_baseline_jab1_sends() -> None:
    no = en.run_case(
        {
            "baseline": {
                "channel": "whatsapp",
                "jab1_delivered": 199,
                "companies": 150,
                "positive_companies": 10,
            }
        },
        D,
    )
    assert (
        no["refuse"] == {"reason": "no_baseline", "needed_first_touches": 200, "have": 199}
        and not no["proposals"]
    )
    yes = en.run_case(
        {
            "baseline": {
                "channel": "whatsapp",
                "jab1_delivered": 200,
                "companies": 190,
                "positive_companies": 14,
            },
            "smallest_lift_worth_acting": {"from": 0.075, "to": 0.15},
        },
        D,
    )
    p = yes["proposals"][0]
    assert (
        p["default_key"] == "copywriter.jab1.own_figure" and p["test_plan"]["randomisation_unit"] == "company"
    )
    assert all(p["test_plan"].get(f) not in (None, "", []) for f in en.PREREG_FIELDS)


def test_preregistration_sizing_and_pilot() -> None:
    plan = en.preregister(
        variable="v",
        hypothesis="h",
        primary_metric="m",
        p0=0.10,
        p1=0.15,
        d=D,
        companies_available=300,
        looks=5,
    )
    assert plan["n_per_arm"] == 686 and plan["kind"] == "pilot" and plan["may_declare_winner"] is False
    assert plan["looks"] == 3 and plan["boundaries"] == [3.47, 2.45, 2.0]


def test_arms_are_assigned_by_company_stratified_and_reproducibly() -> None:
    companies = [{"id": f"c{i}", "wave": 1 + i % 2, "channel": "whatsapp", "priority": 1} for i in range(40)]
    a = en.assign_arms(companies, seed="t1", d=D)
    assert a == en.assign_arms(companies, seed="t1", d=D)
    for wave in (1, 2):
        arms = [a[c["id"]] for c in companies if c["wave"] == wave]
        assert arms.count("A") == arms.count("B")


def test_interim_look_continues_below_the_boundary_and_harm_stops() -> None:
    t = {
        "id": "t",
        "planned_n_per_arm": 686,
        "looks": 3,
        "boundaries_z": [3.47, 2.45, 2.0],
        "look": 1,
        "arms": {"A": {"k": 21, "n": 229}, "B": {"k": 35, "n": 229}},
        "z": 2.6,
    }
    out = en.run_case({"test": t}, D)
    assert out["interim_action"] == "continue" and out["winner_declared"] is False and "difference" not in out
    harm = en.run_case(
        {
            "test": {"id": "t", "arms": t["arms"]},
            "events": [
                {"type": "account.signal", "kind": "complaint", "account": "b", "arm": "B", "count_7d": 2}
            ],
        },
        D,
    )
    assert (
        harm["verdict"] == "stopped_for_harm" and harm["winner_declared"] is False and not harm["proposals"]
    )
