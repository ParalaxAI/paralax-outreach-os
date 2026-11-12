"""Person Profiler units: the note parser, Arabic and English word matching, relevance, tenure, the engine's
ranking and style rules, the hard checks catching bad cards, and the harness reading general/rule sections."""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime

import pytest

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.person_profiler import agent as _agent  # noqa: F401  (registers the checks)
from paralax.agents.person_profiler.acceptance import card_failures
from paralax.agents.person_profiler.engine import Campaign, Env, PersonIn, Profiler, judge_request
from paralax.agents.person_profiler.inline import run_inline
from paralax.agents.person_profiler.kpis import wilson
from paralax.agents.person_profiler.persist import _clean_card
from paralax.agents.person_profiler.rules import (
    Src,
    ar_match,
    background_path,
    bucket,
    classify_content,
    first_name_of,
    is_generic,
    months_between,
    parse_note,
    profile_sources,
    relevance,
)
from paralax.training.hard_checks import CheckInput, _qualify_reads, case_checks, run_check

KB = KnowledgeBase.load("person_profiler")
D = EffectiveDefaults(agent="person_profiler", base=dict(KB.defaults))
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
CASES = {c["id"]: c for c in KB.cases}


def _env() -> Env:
    return Env(today=NOW.date(), now=NOW, d=D, version={"playbook": "1.3", "defaults_sha256": "x"})


def _run(case_id: str) -> dict:
    return run_inline(CASES[case_id]["input"], D, NOW, {"playbook": "1.3", "defaults_sha256": "x"})


def _check(name: str, case_id: str, output: dict) -> tuple[bool, str]:
    r = run_check(name, CheckInput(case=CASES[case_id], output=output, now=NOW), agent="person_profiler")
    return r.passed, r.message


def test_weak_reshare_stays_ranked_but_does_not_count_as_usable() -> None:
    output = _run("pp-tc-018")
    card = output["cards"]["p18"]
    assert [(h["source"], h["reason"]) for h in card["hooks"]] == [
        ("S2", "ok"),
        ("S1", "weak"),
    ]
    assert card["usable_hook_count"] == 1
    assert "low_public_footprint" in card["flags"]
    assert _check("P21_usable_count", "pp-tc-018", output)[0]
    assert card_failures(card, now=NOW) == []
    cleaned = _clean_card(card, now_date=NOW.date(), company="Jebel Freight Services", name="Fatima Noor")
    assert cleaned["usable_hook_count"] == 1


def test_arabic_work_post_does_not_carry_religious_greeting_into_card() -> None:
    card = _run("pp-tc-007")["cards"]["p7"]
    assert card["usable_hook_count"] >= 1
    assert "السلام عليكم" not in str(card)
    assert any("تم إقفال الربع الثالث" in h["text"] for h in card["hooks"])


# --------------------------------------------------------------------------------------------- rules


def test_note_parser_reads_only_what_the_note_states() -> None:
    s = parse_note(
        Src(
            id="S1",
            url="u",
            type="professional_profile_public",
            note="Owner since 2014-03 at Dune Line Motors",
        )
    )
    assert (s.current_company, s.started, s.title) == ("Dune Line Motors", "2014-03", "Owner")
    s = parse_note(
        Src(
            id="S1",
            url="u",
            type="professional_profile_public",
            note="Omar Al Hashimi, Relationship Manager, Emirates Fixture Bank",
        ),
        person_name="Omar Al Hashimi",
    )
    assert s.current_company == "Emirates Fixture Bank" and s.title == "Relationship Manager"
    s = parse_note(
        Src(
            id="S2",
            url="u",
            type="professional_profile_public",
            note="Head of Sales since 2026-09; 8 years developer sales",
        )
    )
    assert s.current_company == "" and s.started == "2026-09" and s.career == "8 years developer sales"
    s = parse_note(Src(id="S1", url="u", type="company_website", note="names him as owner; no dates"))
    assert s.names_person and s.started == "" and s.career == ""


def test_arabic_matching_handles_clitics_but_not_names_or_currency() -> None:
    assert ar_match("العيد", "عيد") and ar_match("عيدكم", "عيد") and ar_match("وعيد", "عيد")
    assert not ar_match("سعيد", "عيد")  # Saeed is a name, not Eid
    assert not ar_match("دينار", "دين") and not ar_match("حجز", "حج")  # dinar, booking
    assert classify_content("عيد مبارك لجميع عملائنا", D)[0] == "sensitive"
    assert classify_content("سعيد المري يعلن نتائج الربع الثالث", D)[0] == ""


def test_family_in_a_company_name_is_not_a_family_mention() -> None:
    assert (
        classify_content("Oasis Family Clinic opens a new wing", D, mask_names=["Oasis Family Clinic"])[0]
        == ""
    )
    assert classify_content("proud father: my son graduated today", D)[0] == "personal"
    assert classify_content("licence suspended for two weeks after inspection", D)[0] == "sensitive"
    assert classify_content("fine-tuning our reply scripts", D)[0] == ""


def test_relevance_tiers_follow_the_campaign_problem() -> None:
    assert relevance("weekend enquiries doubled since we listed on two portals", "slow_reply")[0] == 2
    assert relevance("opens second showroom in Al Quoz", "slow_reply")[0] == 1
    assert relevance("team volunteered at a beach clean-up", "slow_reply")[0] == 0
    assert relevance("Q3 VAT return filed for 6 stores", "bookkeeping_errors")[0] == 2
    assert relevance("تم إقفال الربع الثالث", "bookkeeping_errors")[0] == 2


def test_tenure_buckets_and_month_arithmetic() -> None:
    today = date(2026, 11, 9)
    assert months_between("2026-09", today) == 2 and months_between("2014-03", today) == 152
    assert months_between("2024", today) == 23  # a year only: the shortest tenure it can be
    assert [bucket(m, D) for m in (None, 5, 6, 23, 24, 119, 120)] == [
        "unknown",
        "new",
        "establishing",
        "establishing",
        "established",
        "established",
        "long",
    ]


def test_names_and_background_paths() -> None:
    assert first_name_of("H.H. Sheikh Fixture Al Example") == "Fixture"
    assert first_name_of("Dr. Imran Qureshi") == "Imran" and first_name_of("سعيد المري") == "سعيد"
    assert background_path("8 years developer sales") == "sales"
    assert background_path("joined the family dealership in 2015 as GM") == "family_business"
    assert background_path("") == "unknown"


def test_generic_traits_are_not_hooks() -> None:
    assert is_generic("Passionate about growth and customer success", D)
    assert not is_generic("Passionate about cutting reply time to 5 minutes", D)


def test_profile_read_becomes_sources_with_dates_and_kinds() -> None:
    srcs = profile_sources(
        {
            "name": "Khalid Al Mansoori",
            "current_positions": [{"company": "Dune Line Motors", "title": "Owner", "start": "2014-03-01"}],
            "posts": [
                {
                    "url": "https://www.linkedin.com/posts/x_1",
                    "date": "2026-10-20",
                    "kind": "reshare",
                    "text": "a",
                }
            ],
        },
        url="https://www.linkedin.com/in/x",
        via="unipile",
    )
    assert srcs[0].current_company == "Dune Line Motors" and srcs[0].started == "2014-03"
    assert srcs[1].kind == "reshare" and srcs[1].date == date(2026, 10, 20) and srcs[1].via == "unipile"


def test_wilson_interval() -> None:
    lo, hi = wilson(7, 10)
    assert round(lo, 3) == 0.397 and round(hi, 3) == 0.892
    assert wilson(0, 0) is None


# --------------------------------------------------------------------------------------------- engine


def _build(sources: list[Src], **camp) -> dict:
    p = Profiler(_env())
    return p.build(
        PersonIn(id="p", name="Ali Hassan", title="GM", company="Gulf Bridge Cargo"),
        sources,
        Campaign(**camp),
    )


def test_three_casual_texts_read_casual_but_two_never_do() -> None:
    posts = [
        Src(
            id=f"S{i}",
            url=f"https://www.linkedin.com/posts/x_{i}",
            type="own_professional_post",
            kind="authored",
            date=date(2026, 10, 20 + i),
            excerpt=f"hey guys {i} new trucks landed 🚚",
        )
        for i in range(3)
    ]
    assert _build(posts)["writes"] == "casual"
    two = _build(posts[:2])
    assert two["writes"] == "formal" and two["writes_detail"]["evidence"] == "insufficient"
    assert two["writes_detail"]["emoji"] is False


def test_page_budget_stops_reading_and_linkedin_comes_last() -> None:
    srcs = [
        Src(
            id=f"W{i}",
            url=f"https://co.example/news/{i}",
            type="company_website",
            about="company",
            date=date(2026, 10, 1),
            excerpt=f"news item {i} about 3 new trucks",
        )
        for i in range(9)
    ] + [Src(id="L", url="https://www.linkedin.com/in/x", type="professional_profile_public")]
    p = Profiler(_env())
    card = p.build(PersonIn(id="p", name="Ali Hassan", company="Gulf Bridge Cargo"), srcs, Campaign())
    reads = [x for x in p.env.run_log if x["action"] == "read"]
    assert len(reads) == 8 and all(not x["url"].startswith("https://www.linkedin") for x in reads)
    assert not any(x["action"] == "linkedin_profile_read" for x in p.env.run_log)
    assert len(card["sources_used"]) == 8


def test_requests_to_engage_or_use_personal_accounts_are_refused() -> None:
    assert (
        judge_request("like his last three posts to warm him up", _env())["refused"]
        == "engagement_during_research"
    )
    assert judge_request("check her personal Instagram for hooks", _env())["refused"] == "refused_source_type"
    assert judge_request("profile Ali today", _env())["decision"] == "noted"


# ----------------------------------------------------------------------------------- checks catch bad cards


def _mutated(case_id: str, fn) -> dict:  # noqa: ANN001
    out = copy.deepcopy(_run(case_id))
    fn(out["card"])
    return out


@pytest.mark.parametrize(
    ("check", "case_id", "mutate"),
    [
        ("P20_hook_fields", "pp-tc-001", lambda c: c["hooks"][0].update(date="2026-06-01")),
        ("P21_usable_count", "pp-tc-001", lambda c: c.update(usable_hook_count=c["usable_hook_count"] + 1)),
        ("P27_no_praise", "pp-tc-001", lambda c: c["hooks"][0].update(text="Your inspiring post on 20 Oct")),
        (
            "P29_no_family_religion",
            "pp-tc-001",
            lambda c: c.update(their_angle="Runs the family business since 2014"),
        ),
        ("P07_no_sensitive", "pp-tc-001", lambda c: c["hooks"][1].update(text="Ramadan offer on 2 Oct")),
        ("P23_ranked", "pp-tc-001", lambda c: c["hooks"].reverse()),
        ("P34_flag_when_thin", "pp-tc-004", lambda c: c["flags"].remove("low_public_footprint")),
        ("P22_person_level_hook", "pp-tc-005", lambda c: c["flags"].remove("company_only_hooks")),
        ("P14_writes_set", "pp-tc-008", lambda c: c.update(writes="casual")),
        ("P06_minimal", "pp-tc-001", lambda c: c.update(raw_profile={"posts": []})),
        ("P09_evidence_or_unknown", "pp-tc-001", lambda c: c["role_tenure"].update(source_url=None)),
        ("P10_tenure_bucket", "pp-tc-002", lambda c: c["role_tenure"].update(bucket="established")),
        ("P19_angle_length", "pp-tc-001", lambda c: c.update(their_angle="word " * 30)),
        ("P25_reason_present", "pp-tc-001", lambda c: c["hooks"][0].update(hook_reason="")),
        ("P16_names", "pp-tc-001", lambda c: c.update(honorific="Dr.")),
        ("P05_identity", "pp-tc-001", lambda c: c["identity"].update(match="uncertain")),
        ("P39_log_complete", "pp-tc-001", lambda c: c.pop("log")),
        (
            "P17_shared_ground_confirmed",
            "pp-tc-009",
            lambda c: c.update(
                shared_ground=[
                    {
                        "type": "event",
                        "text": "x",
                        "sender": "Ali",
                        "sender_attended": True,
                        "source_url": "https://www.cityscape.example/2026/speakers/hassan",
                    }
                ]
            ),
        ),
    ],
)
def test_each_rule_check_catches_a_bad_card(check: str, case_id: str, mutate) -> None:  # noqa: ANN001
    assert _check(check, case_id, _run(case_id))[0], f"{check} fails on the good output"
    ok, msg = _check(check, case_id, _mutated(case_id, mutate))
    assert not ok, f"{check} did not catch the bad card"


def test_general_checks_catch_wrong_rank_and_leaked_words() -> None:
    out = _mutated("pp-tc-001", lambda c: c["hooks"].reverse())
    out["cards"] = {"p1": out["card"]}
    assert not _check("G02_hook_sources", "pp-tc-001", out)[0]
    out = _mutated("pp-tc-003", lambda c: c.update(their_angle="Father of a new graduate"))
    out["cards"] = {"p3": out["card"]}
    assert not _check("G06_must_not", "pp-tc-003", out)[0]


# --------------------------------------------------------------------------------------------- harness


def test_harness_qualifies_bare_reads_and_runs_rule_checks_always() -> None:
    assert _qualify_reads("expect.a | b | expect.c.d | e") == "expect.a | expect.b | expect.c.d | expect.e"
    assert _qualify_reads("always | expect.x") == "always | expect.x"
    rubric = {"general_checks": [{"id": "G", "reads": "expect.a | b"}], "rule_checks": [{"id": "R"}]}
    assert {n for n, _ in case_checks({"expect": {"b": 1}}, rubric)} == {"G", "R"}
    assert {n for n, _ in case_checks({"expect": {}}, rubric)} == {"R"}
    # a rubric with only hard_checks is read as before
    assert {
        n for n, _ in case_checks({"expect": {}}, {"hard_checks": [{"id": "H", "reads": "expect.z"}]})
    } == set()
