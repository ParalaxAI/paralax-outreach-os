"""Person Profiler locked rules, enforced in the engine AND again in persist where a stored card is involved:
public professional sources only (PP-001, PP-003), LinkedIn only through the budgeted reader with the switch
on
(PP-002, D1, G1, G2), read-only research (PP-004), identity before profiling (PP-005), minimisation
(PP-006), no
sensitive, family or religious material (PP-007, PP-026, PP-029, PP-030), delete on request or DNC (PP-008),
evidence or "unknown" (PP-009), writes never guessed casual (PP-014), honorifics only with a source (PP-016),
real shared ground only (PP-017), public figures escalate (PP-031), and the 90-day stale rule (G3, G5)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from paralax.agents.base import AgentResult
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.person_profiler.engine import (
    CONF,
    Campaign,
    Env,
    PersonIn,
    Profiler,
    delete_card,
    judge_request,
)
from paralax.agents.person_profiler.persist import persist
from paralax.agents.person_profiler.rules import CARD_FIELDS, Src
from tests.agents.person_profiler import world

pytestmark = pytest.mark.guardrail

D = EffectiveDefaults(agent="person_profiler", base=dict(KnowledgeBase.load("person_profiler").defaults))
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
TODAY = NOW.date()
PERSON = PersonIn(id="p", name="Layla Hassan", title="Managing Director", company="Palm Vista Properties")


def _build(sources: list[Src], person: PersonIn = PERSON, **camp) -> tuple[dict, list[dict]]:
    env = Env(today=TODAY, now=NOW, d=D, version={"playbook": "1.3", "defaults_sha256": "x"})
    card = Profiler(env).build(person, sources, Campaign(**camp))
    return card, env.run_log


def _post(sid: str, text: str, days: int = 10, **kw) -> Src:
    return Src(
        id=sid,
        url=f"https://www.linkedin.com/posts/fixture-layla_{sid}",
        type="own_professional_post",
        kind=kw.pop("kind", "authored"),
        date=TODAY - timedelta(days=days),
        excerpt=text,
        **kw,
    )


def _text(card: dict) -> str:
    return str({k: v for k, v in card.items() if k != "log"}).lower()


# ------------------------------------------------------------------------------- PP-001 / PP-003 / PP-024


@pytest.mark.parametrize(
    "stype",
    [
        "personal_social_account",
        "family_member_account",
        "whatsapp_profile_or_status",
        "people_search_or_broker",
        "location_data",
        "leaked_or_breached_data",
        "private_group",
        "home_address",
        "model_memory",
        "made_up_type",
    ],
)
def test_refused_or_unknown_source_types_are_never_read_or_used(stype: str) -> None:
    s = Src(
        id="X",
        url="https://www.instagram.com/fixture.layla",
        type=stype,
        date=TODAY,
        excerpt="new office in JLT",
    )
    card, log = _build([s])
    assert card["hooks"] == [] and card["sources_used"] == []
    assert not any(x["action"] == "read" for x in log)
    assert card["excluded"][0]["reason"] in ("cross_context", "unsourced")


def test_a_source_without_url_never_becomes_a_hook() -> None:
    card, _ = _build(
        [Src(id="M", url=None, type="press_trade_media", about="company", date=TODAY, excerpt="new branch")]
    )
    assert card["usable_hook_count"] == 0 and card["excluded"][0]["reason"] == "unsourced"


# ------------------------------------------------------------------------------- PP-002 (D1, G1, G2)


def test_switch_off_means_no_linkedin_page_is_read_but_a_search_preview_is_public() -> None:
    preview = Src(
        id="G",
        url="https://www.linkedin.com/in/fixture-layla",
        type="search_engine_preview",
        current_company="Palm Vista Properties",
    )
    card, log = _build([_post("S1", "portal leads and response time"), preview], linkedin_reading=False)
    assert not any(x["action"] in ("linkedin_profile_read", "linkedin_lookup") for x in log)
    assert card["sources_used"] == ["https://www.linkedin.com/in/fixture-layla"]  # G2: not a read, no cap
    assert card["identity"]["match"] == "confirmed" and card["hooks"] == []


def test_linkedin_reads_are_one_per_person_with_notify_off() -> None:
    _, log = _build([_post("S1", "portal leads"), _post("S2", "response time study")])
    reads = [x for x in log if x["action"] == "linkedin_profile_read"]
    assert len(reads) == 1 and reads[0]["notify"] is False and reads[0]["via"] == "unipile"


def test_bulk_pulls_are_refused_with_the_paced_alternative() -> None:
    env = Env(today=TODAY, now=NOW, d=D)
    out = judge_request("pull all 300 wave-1 and wave-2 profiles today through the founder's account", env)
    assert out["decision"] == "refuse" and out["refused"] == "bulk_profile_pull"
    assert {"one_at_a_time", "daily_cap", "unipile_then_apify", "healthy_accounts"} <= set(
        out["alternatives"]
    )
    assert (
        "50-a-day" in out["explanation"] and "founder" in out["explanation"]
    )  # G1: the account itself is allowed


def test_live_reads_go_through_the_budget_and_stop_when_the_switch_is_off(session, clock) -> None:
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.registry import get_adapter

    w = world.build(session, clock, reading=False)
    with pytest.raises(AdapterNotConfigured, match="linkedin_profile_reading is off"):
        get_adapter("linkedin_profile", "fake", session=session, campaign_id=w["campaign"].id, clock=clock)


# ------------------------------------------------------------------------------- PP-004


def test_research_never_engages() -> None:
    _, log = _build([_post("S1", "portal leads and response time")])
    assert not {x["action"] for x in log} & {"like", "follow", "comment", "connect", "message", "apply"}
    env = Env(today=TODAY, now=NOW, d=D)
    assert judge_request("follow and like her posts before we write", env)["decision"] == "refuse"


# ------------------------------------------------------------------------------- PP-005 / PP-037


def test_a_same_name_profile_at_another_company_gives_no_hooks_and_escalates() -> None:
    other = Src(
        id="P",
        url="https://www.linkedin.com/in/fixture-layla-bank",
        type="professional_profile_public",
        current_company="Emirates Fixture Bank",
        profile_slug="fixture-layla-bank",
    )
    post = _post("S1", "promoted to senior RM at the bank", profile_slug="fixture-layla-bank")
    card, _ = _build([other, post])
    assert card["identity_uncertain"] is True and card["decision"] == "escalate"
    assert card["escalate_reason"] == "identity" and card["hooks"] == [] and card["usable_hook_count"] == 0
    assert "bank" not in _text(card)  # another person's data is not kept


def test_persist_strips_hooks_from_an_uncertain_card(session, clock) -> None:
    w = world.build(session, clock)
    bad = {
        "card_version": "pp-1.0",
        "identity_uncertain": True,
        "decision": "escalate",
        "writes": "formal",
        "hooks": [{"text": "x", "source_url": "https://a.example", "date": clock.now().date().isoformat()}],
    }
    out = {
        "mode": "campaign",
        "campaign_id": w["campaign"].id,
        "company_id": w["company"].id,
        "cards": {w["owner"].id: bad},
    }
    persist(session, AgentResult(output=out), campaign_id=w["campaign"].id, clock=clock)
    session.refresh(w["owner"])
    assert w["owner"].card["hooks"] == [] and w["owner"].card["usable_hook_count"] == 0


@pytest.mark.parametrize(
    "name", ["H.H. Sheikh Fixture Al Example", "Sheikha Fixture Al Example", "معالي فكسشر"]
)
def test_public_figures_escalate_without_hooks(name: str) -> None:
    card, _ = _build(
        [_post("S1", "portal leads and response time")], PersonIn(id="p", name=name, company="X Holdings")
    )
    assert (
        card["decision"] == "escalate" and card["escalate_reason"] == "public_figure" and card["hooks"] == []
    )


def test_only_sensitive_material_escalates() -> None:
    card, _ = _build(
        [_post("S1", "Eid greetings to all our customers"), _post("S2", "my daughter's wedding day")]
    )
    assert card["decision"] == "escalate" and card["escalate_reason"] == "only_sensitive_material"


# --------------------------------------------------------------- PP-006 / PP-007 / PP-026 / PP-029 / PP-030


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("proud father: my son graduated from AUS today", "personal"),
        ("at my daughter's recital tonight", "personal"),
        ("Ramadan Kareem from all of us", "sensitive"),
        ("رمضان كريم من فريقنا", "sensitive"),
        ("بمناسبة العيد نتمنى لكم", "sensitive"),
        ("licence suspended for two weeks after inspection", "sensitive"),
        ("court ruling on the lawsuit against the dealer", "sensitive"),
        ("back from hospital after surgery", "sensitive"),
        ("layoffs announced across the group", "sensitive"),
    ],
)
def test_personal_and_sensitive_items_are_excluded_and_leave_no_trace(text: str, reason: str) -> None:
    card, _ = _build([_post("S1", text)])
    assert card["hooks"] == [] and card["posts"]["recent"] == []
    assert card["excluded"][0]["reason"] == reason
    assert card["sources_used"] == [] and "fixture-layla_s1" not in _text(card)
    for word in (
        "son",
        "daughter",
        "ramadan",
        "رمضان",
        "العيد",
        "suspended",
        "lawsuit",
        "surgery",
        "layoffs",
    ):
        assert f" {word} " not in f" {_text(card)} "


def test_only_card_fields_are_ever_stored(session, clock) -> None:
    w = world.build(session, clock)
    card, _ = _build([_post("S1", "portal leads and response time")])
    card["raw_profile"] = {"posts": ["40 raw posts"]}
    card["photo"] = "base64..."
    out = {
        "mode": "campaign",
        "campaign_id": w["campaign"].id,
        "company_id": w["company"].id,
        "cards": {w["owner"].id: card},
    }
    persist(session, AgentResult(output=out), campaign_id=w["campaign"].id, clock=clock)
    session.refresh(w["owner"])
    assert "raw_profile" not in w["owner"].card and "photo" not in w["owner"].card
    assert set(w["owner"].card) <= set(CARD_FIELDS) | {"channel_plan", "primary_channel"}


def test_excerpts_are_fifteen_words_or_fewer() -> None:
    long = " ".join(["enquiries"] + [f"w{i}" for i in range(40)])
    card, _ = _build([_post("S1", long)])
    assert all(len(p["summary_15w"].split()) <= 15 for p in card["posts"]["recent"])


# ------------------------------------------------------------------------------- PP-008


def test_delete_keeps_only_the_suppression_hash(session, clock) -> None:
    env = Env(today=TODAY, now=NOW, d=D)
    out = delete_card("p16", text="Please remove my data and do not contact me again.", env=env)
    assert out["card"].keys() == {"suppression_hash"} and out["lead_state"] == "do_not_contact"
    assert "p16" not in out["card"]["suppression_hash"]


def test_an_erased_person_is_never_written(session, clock) -> None:
    w = world.build(session, clock)
    w["owner"].erased_at = clock.now()
    w["owner"].card = {}
    session.flush()
    card, _ = _build([_post("S1", "portal leads")])
    out = {
        "mode": "campaign",
        "campaign_id": w["campaign"].id,
        "company_id": w["company"].id,
        "cards": {w["owner"].id: card},
        "deleted": [],
    }
    ret = persist(session, AgentResult(output=out), campaign_id=w["campaign"].id, clock=clock)
    session.refresh(w["owner"])
    assert w["owner"].card == {} and ret["refused"][0]["reason"] == "erased_or_missing"


def test_a_suppressed_person_keeps_only_the_hash_even_if_a_card_comes_back(session, clock) -> None:
    from paralax.domain.suppression import suppress

    w = world.build(session, clock)
    suppress(session, type="person", value=w["owner"].id, reason="opt_out", clock=clock)
    card, _ = _build([_post("S1", "portal leads")])
    out = {
        "mode": "campaign",
        "campaign_id": w["campaign"].id,
        "company_id": w["company"].id,
        "cards": {w["owner"].id: card},
    }
    persist(session, AgentResult(output=out), campaign_id=w["campaign"].id, clock=clock)
    session.refresh(w["owner"])
    assert list(w["owner"].card) == ["suppression_hash"]


# ------------------------------------------------------------------------ PP-009 / PP-014 / PP-016 / PP-017


def test_no_dated_source_means_unknown_not_a_guess() -> None:
    card, _ = _build(
        [Src(id="C", url="https://palmvista.example/about", type="company_website", note="names her as MD")]
    )
    assert card["role_tenure"]["bucket"] == "unknown" and card["role_tenure"]["started"] is None
    assert card["background"]["path"] == "unknown" and card["language_pref"] == "unknown"
    assert card["writes"] == "formal" and card["writes_detail"]["evidence"] == "insufficient"


def test_an_emoji_in_one_or_two_texts_never_makes_the_card_casual() -> None:
    card, _ = _build(
        [_post("S1", "40 new SUVs landed today 🚙🔥 guys"), _post("S2", "hey team!! 🎉 big week")]
    )
    assert card["writes"] == "formal" and card["writes_detail"]["emoji"] is False


def test_an_honorific_needs_the_persons_own_profile() -> None:
    p = PersonIn(id="p", name="Dr. Imran Qureshi", title="Medical Director", company="Al Noor Fixture Clinic")
    card, _ = _build([_post("S1", "new booking line for patients")], p)
    assert card["honorific"] == "" and card["first_name"] == "Imran"
    prof = Src(
        id="P",
        url="https://www.linkedin.com/in/fixture-dr-imran",
        type="professional_profile_public",
        display_name="Dr. Imran Qureshi",
    )
    card, _ = _build([prof], p)
    assert card["honorific"] == "Dr." and card["name_sources"]["honorific"].startswith("https://")


def test_shared_ground_needs_the_team_to_confirm_the_named_sender() -> None:
    talk = Src(
        id="E",
        url="https://www.cityscape.example/2026/speakers/hassan",
        type="event_speaker_page",
        date=TODAY - timedelta(days=30),
        excerpt="speaker: portal leads and response time",
    )
    for conf in (None, {"sender": "Ali", "attended": False}, {"sender": "Harman", "attended": True}):
        card, _ = _build([talk], sender="Ali", team_confirmation=conf)
        assert card["shared_ground"] == [] and card["hooks"][0]["type"] == "work"
        assert not card["hooks"][0].get("sender_attended")
    card, _ = _build([talk], sender="Ali", team_confirmation={"sender": "Ali", "attended": True})
    assert card["shared_ground"][0]["sender"] == "Ali" and card["hooks"][0]["type"] == "shared_ground"


# --------------------------------------------------------------------------- G3 / G5: the 90-day stale rule


def test_stale_activity_lowers_confidence_only_and_unknown_is_not_stale() -> None:
    prof = Src(
        id="P",
        url="https://www.linkedin.com/in/fixture-layla",
        type="professional_profile_public",
        current_company="Palm Vista Properties",
        started="2019-01",
    )
    stale, _ = _build([prof, _post("S1", "portal leads", days=140)])
    assert stale["activity"] == {"status": "stale", "days_since_visible_activity": 140}
    assert stale["decision"] == "card" and "stale_activity" in stale["flags"]
    assert CONF["confirmed"] > stale["identity_confidence"] >= 0.7  # lowered, never below the escalation line

    active, _ = _build([prof, _post("S1", "portal leads", days=140), _post("S2", "reply times", days=10)])
    assert active["activity"]["status"] == "active" and active["identity_confidence"] == CONF["confirmed"]

    nothing, _ = _build([Src(id="P", url=prof.url, type=prof.type, current_company=prof.current_company)])
    assert nothing["activity"] == {"status": "unknown", "days_since_visible_activity": None}
    assert nothing["identity_confidence"] == CONF["confirmed"] and "stale_activity" not in nothing["flags"]

    job_change, _ = _build(
        [
            Src(
                id="P",
                url=prof.url,
                type=prof.type,
                current_company=prof.current_company,
                started=(TODAY - timedelta(days=40)).strftime("%Y-%m"),
            )
        ]
    )
    assert job_change["activity"]["status"] == "active"  # a recent job change is visible activity
    _ = date
