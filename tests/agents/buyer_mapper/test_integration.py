"""Live path: an approved dealer's own team page -> mapped people -> Person + Lead rows for the Contact
Finder; LinkedIn profiles are read in a follow-up pass, once the leads exist, through the budgeted reader."""

from __future__ import annotations

from sqlalchemy import select

from paralax.agents.buyer_mapper.acceptance import check_lead_handover, lead_handover_failures
from paralax.agents.buyer_mapper.kpis import campaign_kpis
from paralax.agents.buyer_mapper.persist import after_hook, enqueue_contact_finder, persist
from paralax.db.models import AccountAction, ContactPoint, HumanTask, Job, Lead, Person
from paralax.llm import FakeLLM
from tests.agents.buyer_mapper import world

FERAS_LI = {
    "id": "1",
    "name": "Feras Haddad",
    "title": "Owner & General Manager",
    "sources": [{"type": "linkedin_profile", "url": world.LI_FERAS}],
}


def _named_leads(session, w) -> dict[str, Lead]:  # noqa: ANN001
    out = {}
    for lead in session.scalars(select(Lead).where(Lead.campaign_company_id == w["cc"].id)):
        p = session.get(Person, lead.person_id)
        if not p.is_company_contact:
            out[p.full_name] = lead
    return out


def test_team_page_people_become_people_and_leads(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    res = world.run(session, clock, w, t)
    out = res.output
    assert out["decision"] == "map" and out["function"] == "sales"
    by_name = {p["full_name"]: p for p in out["people"]}
    assert set(by_name) == {"Feras Haddad", "Nebras Haddad"}  # the executive is excluded, the ghost dropped
    assert by_name["Feras Haddad"]["buying_role"] == "signer" and by_name["Feras Haddad"]["also_roles"] == [
        "runs_function"
    ]
    assert by_name["Nebras Haddad"]["wave"] == 2
    assert {e["reason"] for e in out["excluded"]} == {"individual_contributor"}
    assert "1 not on the page dropped" in " ".join(out["notes"])
    assert t["web_fetch"].fetched == [world.SITE, world.TEAM]

    ret = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    assert ret["created_people"] == 2 and ret["created_leads"] == 2
    leads = _named_leads(session, w)
    feras = leads["Feras Haddad"]
    assert (feras.buying_role, feras.wave, feras.relevance, feras.state) == ("signer", 1, 1.0, "new")
    assert (leads["Nebras Haddad"].buying_role, leads["Nebras Haddad"].wave) == ("feels_pain", 2)
    person = session.get(Person, feras.person_id)
    assert person.title == "Owner & General Manager" and person.profile_url == world.TEAM
    bm = person.card["buyer_map"]
    assert bm["relevance"] and bm["identity_confidence"]["level"] == "medium" and bm["sources"]
    for lead in leads.values():
        assert lead_handover_failures(session, lead.id) == []
        assert check_lead_handover(session, lead.id, clock=clock)
    # idempotent: a second run updates, never duplicates
    again = persist(session, world.run(session, clock, w, t), campaign_id=w["campaign"].id, clock=clock)
    assert again["created_people"] == 0 and again["created_leads"] == 0 and again["updated"] == 2
    kpi = campaign_kpis(session, w["campaign"].id)
    assert kpi["coverage"] == 1.0 and kpi["decision_makers_per_p1"] == 1.0


def test_linkedin_profile_is_read_in_the_follow_up_pass(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    first = world.run(session, clock, w, t, observations=[FERAS_LI])
    assert first.output["linkedin_followup"] == ["in:1"]  # no lead yet: no read
    assert t["_inner_reader"].calls == []

    class J:
        pass

    jctx, job = J(), J()
    jctx.session, jctx.clock = session, clock
    job.campaign_id, job.id = w["campaign"].id, "job-1"
    hook = after_hook(jctx, job, first, {})
    assert hook["follow_up"] == ["linkedin_pass"]
    queued = session.scalars(select(Job).where(Job.kind == "agent.buyer_mapper")).all()
    assert [j.payload["input"]["pass"] for j in queued] == ["linkedin"]

    second = world.run(session, clock, w, t, **queued[0].payload["input"])
    feras = next(p for p in second.output["people"] if p["full_name"] == "Feras Haddad")
    assert feras["identity_confidence"]["level"] == "high" and feras["profile_url"] == world.LI_FERAS
    assert len(t["_inner_reader"].calls) == 1  # one quiet lookup, through the pool account
    assert t["_inner_reader"].calls[0][0] in (w["account"].provider_account_ref, w["account"].id)
    reads = session.scalars(select(AccountAction).where(AccountAction.kind == "profile_read")).all()
    assert [(r.agent, r.status) for r in reads] == [("buyer_mapper", "done")]
    assert all(c["notify"] is False for c in second.output["calls"])

    persist(session, second, campaign_id=w["campaign"].id, clock=clock)
    person = session.scalars(select(Person).where(Person.full_name == "Feras Haddad")).one()
    assert person.profile_url == "linkedin.com/in/fixture-feras"
    cp = session.scalars(select(ContactPoint).where(ContactPoint.person_id == person.id)).one()
    assert (cp.channel, cp.verification, cp.source) == ("linkedin", "unverified", world.LI_FERAS)
    # the third run reads nothing again: what the read established is kept
    third = world.run(session, clock, w, t, **{"pass": "linkedin"})
    assert third.output["calls"] == [] and len(t["_inner_reader"].calls) == 1


def test_only_the_approved_target_list_is_mapped(session, clock) -> None:
    w = world.build(session, approved=False)
    t = world.tools(session, clock, w["campaign"].id)
    out = world.run(session, clock, w, t).output
    assert out["decision"] == "not_on_approved_target_list" and out["people"] == []
    assert t["web_fetch"].fetched == []


def test_switch_off_reads_no_linkedin(session, clock) -> None:
    w = world.build(session, linkedin_reading=False)
    t = world.tools(session, clock, w["campaign"].id)
    first = world.run(session, clock, w, t, observations=[FERAS_LI])
    persist(session, first, campaign_id=w["campaign"].id, clock=clock)
    second = world.run(session, clock, w, t, **{"pass": "linkedin"})
    assert t["_inner_reader"].calls == [] and second.output["calls"] == []
    assert any(e.get("reason") == "switch_off" for e in second.output["run_log"])
    feras = next(p for p in second.output["people"] if p["full_name"] == "Feras Haddad")
    assert feras["profile_url"] == world.TEAM and "no_linkedin" in feras["flags"]
    assert w["campaign"].options == {"linkedin_profile_reading": False}  # never changed by the agent


def test_sheikh_is_escalated_with_no_lead(session, clock) -> None:
    w = world.build(session)
    pages = {
        world.SITE: world.HOME_HTML,
        world.TEAM: "<p>Sheikh Ahmed Al Qasimi, Chairman</p><p>Nour Haddad, Head of Sales</p>",
    }
    llm = FakeLLM(
        {
            "buyer_mapper.extract_people": {
                "people": [
                    {"name": "Sheikh Ahmed Al Qasimi", "title": "Chairman", "source_url": world.TEAM},
                    {"name": "Nour Haddad", "title": "Head of Sales", "source_url": world.TEAM},
                ]
            }
        }
    )
    t = world.tools(session, clock, w["campaign"].id, pages=pages)
    res = world.run(session, clock, w, t, llm=llm)
    assert res.output["decision"] == "escalate"
    ret = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    assert len(ret["escalated"]) == 1 and ret["created_leads"] == 1
    assert set(_named_leads(session, w)) == {"Nour Haddad"}
    task = session.scalars(select(HumanTask)).one()
    assert task.kind == "manual_review" and ret["escalated"][0] in task.reason
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    assert len(session.scalars(select(HumanTask)).all()) == 1  # not raised twice
    # a human clears it: the next map hands the chairman over
    sheikh = session.get(Person, ret["escalated"][0])
    sheikh.card = {**sheikh.card, "buyer_map": {**sheikh.card["buyer_map"], "escalation_cleared": True}}
    session.flush()
    again = world.run(session, clock, w, t, llm=FakeLLM({"buyer_mapper.extract_people": {"people": []}}))
    persist(session, again, campaign_id=w["campaign"].id, clock=clock)
    assert set(_named_leads(session, w)) == {"Nour Haddad", "Sheikh Ahmed Al Qasimi"}


def test_nobody_named_keeps_the_company_contact(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id, pages={world.SITE: "<p>Welcome</p>"})
    res = world.run(session, clock, w, t, llm=FakeLLM({"buyer_mapper.extract_people": {"people": []}}))
    assert res.output["company_contact"] == {"created": True, "reason": "no_named_person"}
    ret = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    lead = session.get(Lead, ret["company_contact_lead_id"])
    assert lead.buying_role == "company_contact" and session.get(Person, lead.person_id).is_company_contact


def test_without_a_model_the_site_is_skipped_not_guessed(session, clock) -> None:
    w = world.build(session)
    t = world.tools(session, clock, w["campaign"].id)
    res = world.run(session, clock, w, t, llm=FakeLLM(label="no-key"))
    assert res.output["people"] == [] and "people extraction unavailable (no model)" in res.output["notes"]


def test_function_from_the_brief(session, clock) -> None:
    from paralax.db.models import Brief

    w = world.build(session)
    brief = session.get(Brief, w["campaign"].approved_brief_id)
    brief.offer = "Outsourced bookkeeping and VAT returns"
    session.flush()
    t = world.tools(session, clock, w["campaign"].id)
    assert world.run(session, clock, w, t).output["function"] == "finance"
    assert world.run(session, clock, w, t, offer_type="booking_assistant").output["function"] == "front_desk"


def test_contact_finder_can_be_queued_next(session, clock) -> None:
    w = world.build(session)
    job = enqueue_contact_finder(
        session, campaign_company_id=w["cc"].id, campaign_id=w["campaign"].id, clock=clock, key="bm-1"
    )
    assert job.kind == "agent.contact_finder" and job.payload == {
        "input": {"campaign_company_id": w["cc"].id}
    }
    same = enqueue_contact_finder(
        session, campaign_company_id=w["cc"].id, campaign_id=w["campaign"].id, clock=clock, key="bm-1"
    )
    assert same.id == job.id  # idempotent on the key
