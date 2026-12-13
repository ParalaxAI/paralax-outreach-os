"""Pure Contact Finder rules: names, numbers, email mapping, patterns, the bake-off maths, LinkedIn (G3)."""

from __future__ import annotations

from datetime import UTC, datetime

from paralax.agents.contact_finder.bakeoff import bakeoff, credit_batches, validate_plan, wilson
from paralax.agents.contact_finder.engine import Candidate, CompanyInfo, Env, Finder, PersonInfo
from paralax.agents.contact_finder.names import company_name_match, full_name_match, name_key
from paralax.agents.contact_finder.rules import (
    Source,
    classify_phone,
    classify_source_string,
    data_regime,
    infer_known_pattern,
    map_verifier,
    name_parts,
)
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase

D = EffectiveDefaults(agent="contact_finder", base=dict(KnowledgeBase.load("contact_finder").defaults))
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)


def test_name_keys_drop_honorifics_and_fold_variants() -> None:
    assert name_key("Dr Sana Malik") == ["sana", "malik"]
    assert name_key("Mohd Al-Sayed")[0] == "muhammad"
    assert full_name_match("Sana Malik", full_name="Dr Sana Malik")
    assert full_name_match("محمد السيد", full_name="Muhammad Al-Sayed", name_ar="محمد السيد")
    assert not full_name_match("Ahmed", full_name="Ahmed Rahimi")  # given name only
    assert not full_name_match("Priya", full_name="Tariq Bose")
    assert not full_name_match("محمد السيد", full_name="Muhammad Al-Sayed")  # scripts never compared
    assert company_name_match("Dune Line Motors", "Dune Line Motors LLC") or company_name_match(
        "Dune Line Motors", "Dune Line Motors"
    )


def test_number_types() -> None:
    assert classify_phone("050 123 0004", D).whatsapp_candidate
    assert classify_phone("050 123 0004", D).e164 == "+971501230004"
    fixed = classify_phone("+97143334444", D)
    assert fixed.kind == "fixed" and not fixed.whatsapp_candidate
    assert classify_phone("800 1234", D).kind == "toll_free"
    sc = classify_phone("600 555 0101", D)
    assert sc.kind == "shared_cost" and sc.e164 == "" and not sc.whatsapp_candidate
    assert classify_phone("12", D).kind == "invalid"


def test_source_strings_are_classified() -> None:
    dom = "dunelinemotors.example"
    assert classify_source_string("https://dunelinemotors.example/contact", company_domain=dom).type == (
        "company_website"
    )
    assert classify_source_string(
        "https://www.google.com/maps/place/?q=place_id:x", company_domain=dom
    ).type == ("google_listing")
    assert (
        classify_source_string("https://www.dubicars.com/dealers/x", company_domain=dom).type
        == "public_listing"
    )
    assert classify_source_string("vendor:lusha:req-1", company_domain=dom) == Source(
        type="vendor", vendor="lusha", request_id="req-1"
    )
    assert classify_source_string("https://other.example/x", company_domain=dom).type == "unknown"
    assert classify_source_string("", company_domain=dom).type == ""


def test_verifier_mapping_matches_the_adapters() -> None:
    assert map_verifier("zerobounce", "catch-all") == "catch_all"
    assert map_verifier("zerobounce", "do_not_mail", "global_suppression") == "invalid"
    assert map_verifier("zerobounce", "do_not_mail", "role_based") == "role"
    assert map_verifier("neverbounce", "catchall") == "catch_all"
    assert map_verifier("neverbounce", "disposable") == "disposable"


def test_patterns_and_own_spelling() -> None:
    assert infer_known_pattern(["fatima.zahra@x.example", "ravi.menon@x.example"]) == "first.last"
    assert infer_known_pattern(["fatima@x.example"]) is None
    assert name_parts("Muhammad Al-Sayed", "mohd-alsayed") == ("mohd", "alsayed")


def test_regime() -> None:
    assert data_regime("DIFC")[0] == "difc"
    assert data_regime("", "Gate Building, DIFC, Dubai") == ("difc", "address_hint")
    assert data_regime("")[0] == "uae_pdpl"


def test_bakeoff_maths() -> None:
    assert wilson(13, 20) == (0.433, 0.819)
    out = bakeoff(
        {
            "sample": {"n": 20},
            "tools": {
                "a": {
                    "returned": 20,
                    "verified": 16,
                    "credits_used": 20,
                    "plan_usd": 50,
                    "plan_credits": 100,
                },
                "b": {"returned": 15, "verified": 9, "credits_used": 15, "plan_usd": 50, "plan_credits": 100},
            },
        },
        D,
    )
    assert out["result"] == "winner_by_sop_rule" and out["winner"] == "a"
    plan = validate_plan({"sample": {"n": 20, "arabic_names": 6, "groups": 4, "owner_led": 4}}, D)
    assert plan["plan_valid"] is True and plan["credits_spent"] == 0
    assert credit_batches({"batches": [{"n": 50, "verified": 20}]}, D)["batch_decision"] == "continue"
    assert credit_batches({"batches": [{"n": 60, "verified": 30}]}, D)["oversized_batches"] == [0]


def _li_finder(profile: dict) -> tuple[Finder, PersonInfo, Candidate]:
    env = Env(now=NOW, d=D, li_readers=[("unipile", lambda url: profile)])
    p = PersonInfo(id="p", full_name="Omar Haddad", primary_channel="linkedin", company=CompanyInfo(name="X"))
    c = Candidate(
        id="C1",
        channel="linkedin",
        value="https://www.linkedin.com/in/x",
        source=Source(type="linkedin", url="https://www.linkedin.com/in/x"),
        collected_at=NOW,
    )
    return Finder(env), p, c


def test_linkedin_g3_an_old_job_change_is_stale_and_nothing_visible_is_unknown() -> None:
    f, p, c = _li_finder({"current_positions": [{"company_id_match": True}], "job_started": "2019-03-01"})
    r = f.run_person(p, [c])[0]
    assert (r["verification"], r["activity"], r["reason"]) == ("verified", "stale", "stale_over_90_days")
    assert r["confidence"] <= 0.5  # G5: stale lowers confidence only, the contact stays
    f, p, c = _li_finder({"current_positions": [{"company_id_match": True}], "posts": []})
    r = f.run_person(p, [c])[0]
    assert (r["verification"], r["activity"]) == ("verified", "unknown")
    f, p, c = _li_finder(
        {
            "current_positions": [{"company_id_match": True}],
            "job_started": "2026-10-01",
            "provider_id": "ACoAAfixture",
        }
    )
    r = f.run_person(p, [c])[0]
    assert (r["verification"], r["activity"], r["provider_ref"]) == ("verified", "active", "ACoAAfixture")


def test_whatsapp_number_with_no_checker_is_not_verified() -> None:
    env = Env(now=NOW, d=D)
    p = PersonInfo(id="cc", is_company_contact=True, primary_channel="whatsapp", channel_plan=["whatsapp"])
    c = Candidate(
        id="n",
        channel="whatsapp",
        value="+971501110000",
        source=Source(type="company_website", url="https://x.example"),
        collected_at=NOW,
    )
    r = Finder(env).run_person(p, [c])[0]
    assert (r["verification"], r["reason"]) == ("unverified", "wa_check_unavailable")


def test_recorded_linkedin_reads_stop_at_the_accounts_read_limit() -> None:
    """Campaign limits (owner, 12 Dec 2026): the reading account's profile reads a day come from its limits
    (``limits.profile_reads_per_day``), 50 when unset."""
    import pytest

    from paralax.agents.contact_finder.engine import LIRefused
    from paralax.agents.contact_finder.inline import _Recorded

    url = "https://www.linkedin.com/in/someone"

    def read(acct: dict) -> object:
        return _Recorded({"accounts": [acct]}, [], NOW).reader("unipile")(url)

    assert read({"id": "li-1", "research_lookups_today": 20}) is None  # read, nothing recorded
    with pytest.raises(LIRefused):
        read({"id": "li-1", "research_lookups_today": 50})
    with pytest.raises(LIRefused):
        read({"id": "li-1", "research_lookups_today": 20, "limits": {"profile_reads_per_day": 20}})
