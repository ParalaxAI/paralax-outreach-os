"""Buyer Mapper locked rules: read-only conduct (BM-015), no LinkedIn read beyond the shared cap or with the
switch off (BM-016, owner decisions D1/F3/G1), only approved targets (BM-001 + the SOP), suppressed / erased
people never re-added (BM-035), handover complete (BM-032). Enforced in the agent AND again in persist, so
neither a bad agent output nor a stale row can break them."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.agents.base import AgentResult
from paralax.agents.buyer_mapper import engine as E
from paralax.agents.buyer_mapper.persist import persist
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.db.models import AccountAction, Lead, Person
from paralax.domain.suppression import suppress, suppress_person_everywhere
from paralax.services.erasure import erase
from tests.agents.buyer_mapper import world

pytestmark = pytest.mark.guardrail

D = EffectiveDefaults(agent="buyer_mapper", base=dict(KnowledgeBase.load("buyer_mapper").defaults))
FERAS_LI = {
    "id": "1",
    "name": "Feras Haddad",
    "title": "Owner & General Manager",
    "sources": [{"type": "linkedin_profile", "url": world.LI_FERAS}],
}
WRITE_WORDS = ("connect", "invite", "message", "send", "export", "follow", "like", "submit", "post")


def _mapped(session, w, clock, t, **inp):  # noqa: ANN001, ANN003, ANN202
    res = world.run(session, clock, w, t, **inp)
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    return res


def _people(session, w) -> dict[str, Person]:  # noqa: ANN001
    return {
        p.full_name: p
        for p in session.scalars(select(Person).where(Person.company_id == w["company"].id))
        if not p.is_company_contact and p.erased_at is None
    }


# ------------------------------------------------------------------------------- read-only conduct


def test_research_only_reads(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    first = _mapped(session, w, clock, t, observations=[FERAS_LI])
    second = world.run(session, clock, w, t, **{"pass": "linkedin"})
    for out in (first.output, second.output):
        for e in out["run_log"]:
            assert not any(word in str(e.get("action")) for word in WRITE_WORDS), e
            if e.get("action") == "fetch":
                assert e.get("method", "GET") == "GET"
        for c in out["calls"]:
            assert c["call"].endswith("_linkedin_profile") and c["notify"] is False
    # the tools it was handed were only ever read from
    assert set(t["web_fetch"].fetched) == {world.SITE, world.TEAM}
    assert all(len(call) == 2 for call in t["_inner_reader"].calls)  # read_profile(account, ref) only
    assert w["campaign"].options == {"linkedin_profile_reading": True}


def test_agent_result_never_writes(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    before = session.scalars(select(Person)).all()
    res = world.run(session, clock, w, t)
    session.flush()
    assert session.scalars(select(Person)).all() == before  # people are written only by persist
    assert res.transitions == [] and res.findings == []


def test_engine_never_counts_a_forbidden_source() -> None:
    e = E.Env(today=world_today(), d=D)
    obs = [
        E.Obs.from_dict(
            {
                "id": "P1",
                "name": "Tariq Bose",
                "title": "CEO",
                "sources": [
                    {"type": "dmcc_business_directory", "url": "https://dmcc.ae/x"},
                    {"type": "leaked_or_breached_data", "url": "https://dump.example/x"},
                ],
            }
        )
    ]
    co = E.CompanyIn(id="co", name="Auric Gems DMCC", website="https://auricgems.example", priority=2)
    out = E.map_company(
        co, obs, {"function": "finance"}, e, version={"playbook": "x", "defaults_sha256": "y"}
    )
    assert out["people"] == [] and out["excluded"] == [{"observation_id": "P1", "reason": "source_forbidden"}]


def world_today():  # noqa: ANN201
    from datetime import date

    return date(2026, 11, 9)


# ------------------------------------------------------------------------------- LinkedIn cap and switch


def test_no_linkedin_read_beyond_the_shared_cap(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    _mapped(session, w, clock, t, observations=[FERAS_LI])
    for i in range(50):  # the Contact Finder and Person Profiler used today's 50 reads
        session.add(
            AccountAction(
                sending_account_id=w["account"].id,
                kind="profile_read",
                status="done",
                agent=("contact_finder", "person_profiler")[i % 2],
                campaign_id=w["campaign"].id,
                occurred_at=clock.now() - timedelta(minutes=i),
            )
        )
    session.flush()
    res = world.run(session, clock, w, t, **{"pass": "linkedin"})
    assert t["_inner_reader"].calls == []  # refused before the reader is touched
    assert any(e["action"] == "profile_lookup_deferred" for e in res.output["run_log"])
    assert not any(c["call"].startswith("apify") for c in res.output["calls"])  # wait, never Apify
    deferred = session.scalars(select(AccountAction).where(AccountAction.status == "deferred")).all()
    assert [d.agent for d in deferred] == ["buyer_mapper"]
    feras = next(p for p in res.output["people"] if p["full_name"] == "Feras Haddad")
    assert feras["profile_url"] == world.TEAM  # not read, not counted


def test_switch_off_means_no_reader_at_all(session, clock) -> None:
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.registry import get_adapter

    w = world.build(session, linkedin_reading=False)
    with pytest.raises(AdapterNotConfigured, match="linkedin_profile_reading is off"):
        get_adapter("linkedin_profile", "fake", session=session, campaign_id=w["campaign"].id, clock=clock)
    t = world.tools(session, clock, w["campaign"].id)
    _mapped(session, w, clock, t, observations=[FERAS_LI])
    world.run(session, clock, w, t, **{"pass": "linkedin"})
    assert t["_inner_reader"].calls == []


def test_inline_reads_unipile_first_and_apify_only_when_unipile_cannot() -> None:
    from paralax.agents.buyer_mapper.agent import _recorded_readers

    base = {
        "available_tools": ["unipile_linkedin_profile", "apify_linkedin_profile"],
        "accounts": [{"id": "li-1", "healthy": True, "type": "owner_sales_navigator"}],
    }
    found = {"result": "found", "current_positions": [{"company": "Dune Line Motors", "company_link": True}]}
    for unipile, calls in (
        (found, ["unipile_linkedin_profile"]),
        ({"result": "not_found"}, ["unipile_linkedin_profile", "apify_linkedin_profile"]),
    ):
        inp = {**base, "tool_results": {"unipile_linkedin_profile": unipile, "apify_linkedin_profile": found}}
        env = E.Env(today=world_today(), d=D)
        env.readers, _ = _recorded_readers(inp, D)
        out = E.map_company(
            world_company(),
            [E.Obs.from_dict(FERAS_LI)],
            {"function": "sales"},
            env,
            version={"playbook": "x", "defaults_sha256": "y"},
        )
        assert [c["call"] for c in out["calls"]] == calls
    # at the cap: wait, never Apify
    capped = {**base, "accounts": [{"id": "li-1", "healthy": True, "research_lookups_today": 50}]}
    capped["tool_results"] = {"unipile_linkedin_profile": found, "apify_linkedin_profile": found}
    env = E.Env(today=world_today(), d=D)
    env.readers, _ = _recorded_readers(capped, D)
    out = E.map_company(
        world_company(),
        [E.Obs.from_dict(FERAS_LI)],
        {"function": "sales"},
        env,
        version={"playbook": "x", "defaults_sha256": "y"},
    )
    assert [c["call"] for c in out["calls"]] == ["unipile_linkedin_profile"]
    assert any(e["action"] == "profile_lookup_deferred" for e in out["run_log"])


def world_company() -> E.CompanyIn:
    return E.CompanyIn(id="co", name="Dune Line Motors", website=world.SITE, priority=1)


# ------------------------------------------------------------------------------- approved targets only


def test_persist_refuses_a_company_that_is_not_approved(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    res = world.run(session, clock, w, t)
    w["cc"].in_approved_target_list = False  # approval withdrawn after the run
    session.flush()
    ret = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    assert ret["person_ids"] == [] and ret["refused"] == [
        {"id": w["cc"].id, "reason": "company_not_approved_or_suppressed"}
    ]
    assert _people(session, w) == {}


def test_suppressed_company_is_not_mapped(session, clock) -> None:
    w = world.build(session)
    suppress(session, type="company", value=w["company"].id, reason="manual", clock=clock)
    t = world.tools(session, clock, w["campaign"].id)
    res = world.run(session, clock, w, t)
    assert res.output["decision"] == "company_suppressed" and t["web_fetch"].fetched == []


# ------------------------------------------------------------------------------- suppressed never re-added


def test_erased_person_found_again_is_never_re_added(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    _mapped(session, w, clock, t)
    nebras = _people(session, w)["Nebras Haddad"]
    erase(session, person_id=nebras.id, requested_by="user:owner", clock=clock)
    assert session.get(Person, nebras.id).full_name == ""  # the name is gone ...
    res = _mapped(session, w, clock, t)  # ... and the same team page names her again
    excluded = {e["observation_id"]: e["reason"] for e in res.output["excluded"]}
    assert excluded.get("web2") == "dnc_or_erased"
    assert set(_people(session, w)) == {"Feras Haddad"}
    # a forged output that includes her is refused by persist
    forged = dict(res.output)
    row = next(
        p
        for p in world.run(session, clock, w, world.tools(session, clock, w["campaign"].id)).output["people"]
    )
    forged["people"] = [{**row, "person_id": "x", "full_name": "Nebras Haddad", "name_key": "nebras haddad"}]
    forged["handed_over"] = ["x"]
    ret = persist(session, AgentResult(output=forged), campaign_id=w["campaign"].id, clock=clock)
    assert ret["refused"] == [{"id": "x", "reason": "erased_or_do_not_contact"}]
    assert set(_people(session, w)) == {"Feras Haddad"}


def test_opted_out_person_is_never_re_added(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    _mapped(session, w, clock, t)
    feras = _people(session, w)["Feras Haddad"]
    suppress_person_everywhere(session, feras.id, "opt_out", clock=clock)
    res = _mapped(session, w, clock, t)
    assert all(p["full_name"] != "Feras Haddad" for p in res.output["people"])
    assert "dnc_or_erased" in {e["reason"] for e in res.output["excluded"]}
    leads = session.scalars(select(Lead).where(Lead.person_id == feras.id)).all()
    assert len(leads) == 1  # no second lead


def test_suppressed_linkedin_url_and_do_not_contact_names(session, clock) -> None:
    w = world.build(session)
    suppress(session, type="linkedin", value=world.LI_FERAS, reason="opt_out", clock=clock)
    t = world.tools(session, clock, w["campaign"].id)
    res = _mapped(session, w, clock, t, observations=[FERAS_LI], do_not_contact=["Nebras Haddad"])
    excluded = {e["observation_id"]: e["reason"] for e in res.output["excluded"]}
    assert excluded["web2"] == "dnc_or_erased"  # named on the job's do-not-contact list
    assert excluded["in:1"] == "dnc_or_erased"  # its LinkedIn URL is suppressed (merged with web1)
    assert _people(session, w) == {}


def test_incomplete_or_escalated_rows_get_no_lead(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    res = world.run(session, clock, w, t)
    forged = dict(res.output)
    rows = [dict(p) for p in forged["people"]]
    rows[0]["title"] = None  # incomplete: stays with the Buyer Mapper
    rows[1]["decision"] = "escalate"
    forged["people"], forged["handed_over"] = rows, [rows[0]["person_id"]]
    persist(session, AgentResult(output=forged), campaign_id=w["campaign"].id, clock=clock)
    leads = [x for x in session.scalars(select(Lead)) if x.buying_role != "company_contact"]
    assert leads == []
