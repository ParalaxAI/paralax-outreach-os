"""Unit tests: names (BM-024..BM-027), titles to roles (BM-004..BM-010, BM-030), identity points and levels
(BM-018, BM-028, BM-029), merging (BM-023), waves (BM-013), calibration (BM-031) and the KPI report
(BM-037)."""

from __future__ import annotations

from datetime import date

import pytest

from paralax.agents.buyer_mapper import engine as E
from paralax.agents.buyer_mapper import roles as R
from paralax.agents.buyer_mapper.kpis import kpi_report
from paralax.agents.buyer_mapper.names import is_common, names_a_person, parse_name
from paralax.agents.buyer_mapper.persist import relevance_score
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase

D = EffectiveDefaults(agent="buyer_mapper", base=dict(KnowledgeBase.load("buyer_mapper").defaults))
TODAY = date(2026, 11, 9)
VERSION = {"playbook": "1.4", "defaults_sha256": "x"}
CO = E.CompanyIn(
    id="co", name="Dune Line Motors", website="https://duneline.example", priority=1, phones=["+97143334444"]
)


def _map(observations: list[dict], *, company: E.CompanyIn = CO, campaign: dict | None = None, **env) -> dict:  # noqa: ANN003
    e = E.Env(today=TODAY, d=D, **env)
    obs = [E.Obs.from_dict(o) for o in observations]
    return E.map_company(company, obs, campaign or {"function": "sales"}, e, version=VERSION)


def _site(url: str = "https://duneline.example/team") -> dict:
    return {"type": "company_website", "url": url}


def _li(**kw) -> dict:  # noqa: ANN003
    return {"type": "linkedin_profile", "url": "https://www.linkedin.com/in/fixture-x", **kw}


# ------------------------------------------------------------------------------- names


@pytest.mark.parametrize(
    ("name", "name_ar", "key", "honorific"),
    [
        ("Mohamed El Sayed", "", "muhammad sayed", None),
        ("Muhammad Al-Sayed", "محمد السيد", "muhammad sayed", None),
        ("Saeed Al Falasi", "", "said falasi", None),
        ("Mohamed Sayed", "محمد سعيد", "muhammad said", None),  # the Arabic confirms سعيد
        ("Sheikh Ahmed Al Qasimi", "", "ahmad qasimi", "Sheikh"),
        ("Imran Sheikh", "", "imran sheikh", None),  # a family name, not an honorific
        ("Dr Leila Haddad", "", "leila haddad", "Dr"),
        ("Abdul Rahman bin Rashid", "", "abd rahman rashid", None),
    ],
)
def test_name_key(name: str, name_ar: str, key: str, honorific: str | None) -> None:
    info = parse_name(name, name_ar=name_ar, d=D)
    assert (info.key, info.honorific) == (key, honorific)


def test_sheikh_escalates_only_as_a_leading_honorific() -> None:
    assert parse_name("Sheikh Ahmed Al Qasimi", d=D).escalate
    assert parse_name("Sheikha Mariam Al Nahyan", d=D).escalate
    assert not parse_name("Imran Sheikh", d=D).escalate
    assert not parse_name("Dr Omar Fathi", d=D).escalate


def test_common_names_and_signatures() -> None:
    assert is_common(parse_name("Mohammed Ali", d=D), D)
    assert not is_common(parse_name("Ignatius Okonkwo-Brandt", d=D), D)
    assert not is_common(parse_name("Ahmed Al Qasimi", d=D), D)
    assert names_a_person("Omar", D) and not names_a_person("Dr. S.", D)


# ------------------------------------------------------------------------------- roles


@pytest.mark.parametrize(
    ("title", "function", "roles", "flag"),
    [
        ("Owner & General Manager", "sales", ["signer", "runs_function"], None),
        ("Founder & Lead Dentist", "front_desk", ["signer"], None),
        ("Medical Director", "front_desk", ["influencer"], None),
        ("Finance Manager", "finance", ["runs_function"], None),
        ("Finance Manager", "sales", ["influencer"], None),
        ("Marketing Manager", "finance", [], "other_function"),
        ("Sales Executive", "sales", [], "individual_contributor"),
        ("Receptionist", "front_desk", [], "individual_contributor"),
        ("Director", "finance", [], "ambiguous"),
        ("مدير المبيعات", "sales", ["feels_pain"], None),
        ("المالك", "sales", ["signer"], None),
        ("Physiotherapist", "front_desk", [], None),
    ],
)
def test_titles_to_roles(title: str, function: str, roles: list[str], flag: str | None) -> None:
    tr = R.read_title(title, function, D)
    assert tr.roles == roles
    if flag:
        assert getattr(tr, flag) is True


def test_group_unit_head_signs_and_the_group_board_is_group_level() -> None:
    group = {"group": "AutoNova Group", "buying_unit": "pre-owned division"}
    md = R.read_title("Managing Director, AutoNova Pre-Owned", "sales", D, company=group)
    chair = R.read_title("Chairman, AutoNova Group", "sales", D, company=group)
    cpo = R.read_title("General Manager, CPO", "sales", D, company=group)
    assert (md.roles[0], md.group_level) == ("signer", False)
    assert chair.group_level is True
    assert cpo.roles == ["signer"] and cpo.unit_head


def test_function_comes_from_the_offer() -> None:
    assert R.function_for({"offer_type": "booking_assistant"}) == "front_desk"
    assert R.function_for({"offer_type": "bookkeeping_outsourcing"}) == "finance"
    assert R.function_for({"function": "finance", "offer_type": "speed_to_lead"}) == "finance"


# ------------------------------------------------------------------------------- confidence


def test_points_and_levels() -> None:
    out = _map(
        [
            {
                "id": "A",
                "name": "Feras Haddad",
                "title": "Owner",
                "sources": [_site(), _li(company_link=True, current=True)],
            },
            {
                "id": "B",
                "name": "Nour Saleh",
                "title": "Sales Manager",
                "sources": [_li(url="https://linkedin.com/in/n", company_link=True, current=True)],
            },
            {
                "id": "C",
                "name": "Omar Khan",
                "title": "Sales Manager",
                "sources": [_li(url="https://linkedin.com/in/o", company_link=False, current=True)],
            },
        ]
    )
    ppl = {p["person_id"]: p["identity_confidence"] for p in out["people"]}
    assert ppl["A"] == {"level": "high", "points": 7, "sources": ["A-s1", "A-s2"]}
    assert (ppl["B"]["level"], ppl["B"]["points"]) == ("low", 3)
    # name-only LinkedIn (+1) is below low and has no company match key
    assert {e["observation_id"]: e["reason"] for e in out["excluded"]} == {"C": "below_threshold"}


def test_ended_position_and_stale_press() -> None:
    out = _map(
        [
            {
                "id": "A",
                "name": "Feras Haddad",
                "title": "Owner",
                "sources": [_site(), _li(company_link=True, current=False)],
            },
            {
                "id": "B",
                "name": "Simon Hale",
                "title": "General Manager",
                "sources": [
                    {"type": "independent_press", "url": "https://p.example/x", "published_at": "2019-04-02"}
                ],
            },
        ]
    )
    excl = {e["observation_id"]: e["reason"] for e in out["excluded"]}
    assert excl == {"A": "below_threshold", "B": "not_current"}  # 4 - 6 = -2
    assert "stale_only" in out["flags"]


def test_copies_count_once() -> None:
    out = _map(
        [
            {
                "id": "A",
                "name": "Daniel Ortiz",
                "title": "Managing Director",
                "sources": [
                    {"sid": "s1", "type": "company_press_release", "url": "https://duneline.example/news"},
                    {
                        "sid": "s2",
                        "type": "independent_press",
                        "url": "https://p.example/y",
                        "published_at": "2026-06-02",
                        "copy_of": "s1",
                    },
                ],
            }
        ]
    )
    assert out["people"][0]["identity_confidence"]["points"] == 4
    assert out["sources_counted_once"] == [["s1", "s2"]]


def test_signed_reply_alone_is_low_at_most() -> None:
    out = _map(
        [
            {
                "id": "A",
                "name": "Omar Rashid",
                "title": "General Manager",
                "sources": [
                    {
                        "type": "google_review_reply_signed",
                        "signed_name": "Omar, General Manager",
                        "url": "https://maps.example/x",
                    }
                ],
            }
        ]
    )
    assert out["people"][0]["identity_confidence"]["level"] == "low"


def test_merge_needs_an_identifier_or_the_same_key_at_the_target() -> None:
    out = _map(
        [
            {"id": "A", "name": "Khalid Rahman", "title": "Managing Partner", "sources": [_site()]},
            {
                "id": "B",
                "name": "Khaled Rahman",
                "title": "Sales Manager",
                "sources": [_li(company="Palm Gate Realty", company_link=True, current=True)],
            },
            {
                "id": "C",
                "name": "Khaled Rahman",
                "title": "Partner",
                "sources": [_site("https://duneline.example/about")],
            },
        ]
    )
    assert out["merged"] == [["A", "C"]]
    assert {e["observation_id"]: e["reason"] for e in out["excluded"]} == {"B": "wrong_company"}


def test_no_cap_and_no_padding() -> None:
    titles = [
        "Founder",
        "Head of Sales",
        "Sales Manager",
        "Showroom Manager",
        "CRM Manager",
        "Branch Manager",
        "Marketing Manager",
        "Sales Executive",
    ]
    obs = [
        {"id": f"P{i}", "name": f"Person Number{i}", "title": t, "sources": [_site()]}
        for i, t in enumerate(titles)
    ]
    out = _map(obs)
    assert len(out["people"]) == 7  # everyone relevant, however many
    assert [e["reason"] for e in out["excluded"]] == ["individual_contributor"]
    assert all(p["relevance"] for p in out["people"])


def test_gm_signs_when_no_owner_is_found() -> None:
    out = _map([{"id": "A", "name": "Vikram Rao", "title": "General Manager", "sources": [_site()]}])
    p = out["people"][0]
    assert (p["buying_role"], p["wave"], p["role_confidence"]) == ("signer", 1, "probable")
    assert p["how_judged"]


def test_no_named_person_keeps_the_company_reachable() -> None:
    out = _map(
        [
            {
                "id": "A",
                "name": "Tariq Bose",
                "title": "CEO",
                "sources": [{"type": "dmcc_business_directory", "url": "https://dmcc.ae/x"}],
            }
        ]
    )
    assert out["people"] == [] and out["company_contact"] == {"created": True, "reason": "no_named_person"}
    assert "no_named_person" in out["flags"]


def test_out_of_scope_priority_is_not_mapped() -> None:
    co = E.CompanyIn(id="co3", name="Tyre Shop", website="https://tyre.example", priority=3)
    out = _map(
        [{"id": "A", "name": "Feras Haddad", "title": "Owner", "sources": [_site("https://tyre.example/a")]}],
        company=co,
    )
    assert out["decision"] == "out_of_scope" and out["people"] == []


# ------------------------------------------------------------------------------- waves, calibration, kpi


def test_wave_schedule() -> None:
    s = E.wave_schedule("2026-11-10", [], date(2026, 11, 23), D)
    assert (s["w2_from"], s["w3_eligible_from"], s["w3_status"]) == ("2026-11-13", "2026-11-21", "eligible")
    assert s["w3_first_send_day"] == "2026-11-23"  # the 21st is a Saturday: first send on Monday (L3)
    assert E.wave_schedule("2026-11-10", [], date(2026, 11, 22), D)["w3_status"] == "waiting"
    held = E.wave_schedule(
        "2026-11-10", [{"person": "P1", "at": "2026-11-11T09:00:00+04:00"}], date(2026, 11, 22), D
    )
    assert (held["w2_status"], held["w3_status"]) == ("held_reply_received", "held_reply_received")


def test_calibration_needs_a_full_batch() -> None:
    assert (
        E.calibration({"high_people": 30, "errors": [{"kind": "x", "n": 3}]}, D)["recalibration_triggered"]
        is False
    )
    assert (
        E.calibration({"high_people": 20, "errors": [{"kind": "x", "n": 5}]}, D)["recalibration_triggered"]
        is False
    )
    out = E.calibration({"high_people": 30, "errors": [{"kind": "linkedin_company_mismatch", "n": 4}]}, D)
    assert out["recalibration_triggered"] and out["proposal"]["variables_changed"] == 1


def test_kpi_report_two_ways_never_a_quota() -> None:
    hi = {"identity_confidence": {"level": "high"}, "flags": []}
    rep = kpi_report(
        [
            (
                1,
                {
                    "people": [
                        {"buying_role": "signer", "wave": 1, **hi},
                        {"buying_role": "runs_function", "wave": 1, **hi},
                    ]
                },
            ),
            (1, {"people": []}),
            (
                2,
                {
                    "people": [
                        {
                            "buying_role": "feels_pain",
                            "wave": 2,
                            "identity_confidence": {"level": "low"},
                            "flags": ["no_linkedin"],
                        }
                    ]
                },
            ),
        ]
    )
    assert rep["decision_makers_per_p1"] == 1.0 and rep["coverage"] == 0.5
    assert rep["no_named_person_share"] == pytest.approx(1 / 3)
    assert set(D.get("kpi.report")) <= set(rep)


def test_relevance_score_weights_role_and_role_confidence() -> None:
    assert relevance_score({"buying_role": "signer", "role_confidence": "certain"}) == 1.0
    assert relevance_score({"buying_role": "feels_pain", "role_confidence": "uncertain"}) == pytest.approx(
        0.42
    )


# --------------------------------------------------------------------------- senior accountant (owner 10 Nov)

FIN = {"function": "finance"}


def test_senior_accountant_stays_individual_contributor_when_a_finance_lead_exists() -> None:
    for lead_title in ("Finance Manager", "Chief Accountant", "Head of Finance"):
        out = _map(
            [
                {"id": "A", "name": "Fatima Zahra", "title": lead_title, "sources": [_site()]},
                {"id": "B", "name": "Joseph Mathew", "title": "Senior Accountant", "sources": [_site()]},
            ],
            campaign=FIN,
        )
        assert [p["person_id"] for p in out["people"]] == ["A"], lead_title
        assert {e["observation_id"]: e["reason"] for e in out["excluded"]} == {"B": "individual_contributor"}


def test_senior_accountant_is_w2_uncertain_when_no_finance_lead_exists() -> None:
    from paralax.agents.buyer_mapper.checks import b09
    from paralax.training.hard_checks import CheckInput

    out = _map(
        [
            {"id": "A", "name": "Ravi Menon", "title": "Managing Director", "sources": [_site()]},
            {"id": "B", "name": "Joseph Mathew", "title": "Senior Accountant", "sources": [_site()]},
            {
                "id": "C",
                "name": "Anil Rao",
                "title": "محاسب أول",
                "sources": [_li(company_link=True, current=True)],
            },
        ],
        campaign=FIN,
    )
    by_id = {p["person_id"]: p for p in out["people"]}
    assert set(by_id) == {"A", "B"}  # only the most senior finance person (more identity evidence first)
    b = by_id["B"]
    assert (b["buying_role"], b["wave"], b["role_confidence"]) == ("feels_pain", 2, "uncertain")
    assert "owner decision 10 Nov 2026" in b["how_judged"]
    assert {e["observation_id"]: e["reason"] for e in out["excluded"]} == {"C": "individual_contributor"}
    assert b09(CheckInput(case={"input": {}, "expect": {}}, output=out, now=None)) == []  # type: ignore[arg-type]
    # outside finance the exception never applies
    ic = {"id": "B", "name": "Joseph Mathew", "title": "Sales Executive", "sources": [_site()]}
    sales = _map([ic])
    assert sales["people"] == []


def test_senior_sales_executive_stays_ic_when_a_sales_manager_exists() -> None:
    out = _map(
        [
            {"id": "A", "name": "Feras Haddad", "title": "Owner", "sources": [_site()]},
            {"id": "B", "name": "Nebras Saleh", "title": "Showroom Manager", "sources": [_site()]},
            {"id": "C", "name": "Joseph Mathew", "title": "Senior Sales Executive", "sources": [_site()]},
        ]
    )
    assert sorted(p["person_id"] for p in out["people"]) == ["A", "B"]
    assert {e["observation_id"]: e["reason"] for e in out["excluded"]} == {"C": "individual_contributor"}


def test_senior_sales_executive_is_w2_uncertain_when_no_sales_manager_exists() -> None:
    out = _map(
        [
            {"id": "A", "name": "Feras Haddad", "title": "Owner", "sources": [_site()]},
            {"id": "C", "name": "Joseph Mathew", "title": "Senior Sales Executive", "sources": [_site()]},
            {"id": "D", "name": "Ana Cruz", "title": "Sales Executive", "sources": [_site()]},  # not senior
        ]
    )
    by_id = {p["person_id"]: p for p in out["people"]}
    assert set(by_id) == {"A", "C"}
    c = by_id["C"]
    assert (c["buying_role"], c["wave"], c["role_confidence"]) == ("feels_pain", 2, "uncertain")
    assert "owner decision 10 Nov 2026" in c["how_judged"]
    assert {e["observation_id"]: e["reason"] for e in out["excluded"]} == {"D": "individual_contributor"}


def test_wave_schedule_counts_working_days_like_the_copywriter() -> None:
    """Owner rule L3 / CW-064: W2 = 3 WORKING days after W1 (Dubai date), as copywriter/waves.py."""
    from datetime import UTC, datetime

    from paralax.agents.copywriter import waves as W

    thu = E.wave_schedule("2026-11-12", [], date(2026, 11, 12), D)  # Thursday
    assert thu["w2_from"] == "2026-11-17"  # Fri, Mon, Tue: the weekend is not counted
    assert thu["w3_eligible_from"] == "2026-11-25" and thu["w3_first_send_day"] == "2026-11-25"
    # a W1 sent at 22:00 UTC on Thursday is Friday in Dubai
    late = E.wave_schedule(datetime(2026, 11, 12, 22, 0, tzinfo=UTC), [], date(2026, 11, 13), D)
    assert (late["w1"], late["w2_from"]) == ("2026-11-13", "2026-11-18")
    w2, w3 = W.wave_dates(datetime(2026, 11, 12, 22, 0, tzinfo=UTC), W.timing())
    assert (late["w2_from"], late["w3_first_send_day"]) == (w2.isoformat(), w3.isoformat())
