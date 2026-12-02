"""Person Profiler live path: a company's leads profiled in one job from the Buyer Mapper's sources, stored
findings and one budgeted LinkedIn read; persisted onto ``Person.card`` without touching other agents' keys;
accepted by the Copywriter's handover check; counted by the KPI. Plus the job handler entry point."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from paralax.agents.base import apply_result
from paralax.agents.person_profiler.acceptance import card_needs_recheck, check_card_handover
from paralax.agents.person_profiler.kpis import wave1_usable_hooks_share
from paralax.agents.person_profiler.persist import persist
from paralax.agents.person_profiler.rules import CARD_FIELDS
from paralax.db.models import AccountAction, Event, HumanTask, Lead, Person
from paralax.orchestrator.linkedin_budget import PROFILE_READ_DAILY_CAP
from tests.agents.person_profiler import world


def _reads(session) -> int:
    return int(
        session.scalar(
            select(func.count(AccountAction.id)).where(
                AccountAction.kind == "profile_read", AccountAction.status == "done"
            )
        )
        or 0
    )


def test_company_run_builds_distinct_sourced_cards_and_persists_them(session, clock) -> None:
    w = world.build(session, clock)
    li, fake = world.reader(session, clock, w)
    res = world.run(session, clock, w, {"linkedin_profile": li})
    out = res.output
    assert out["decision"] == "profiled"
    owner, manager = out["cards"][w["owner"].id], out["cards"][w["manager"].id]

    # one budgeted read, for the person with a profile URL, counted against the account (PP-002)
    assert len(fake.calls) == 1 and fake.calls[0][1] == world.OWNER_URL
    assert _reads(session) == 1
    lookups = [x for x in out["run_log"] if x["action"] == "linkedin_lookup"]
    assert lookups and all(x["notify"] is False for x in lookups)

    # owner: his own post leads, the company moment second; the son's graduation and Ramadan never appear
    assert owner["decision"] == "card" and owner["identity"]["match"] == "confirmed"
    assert owner["hooks"][0]["source_url"].endswith("_weekend") and owner["hooks"][0]["level"] == "person"
    assert any(h["source_url"] == world.PRESS and h["type"] == "company_moment" for h in owner["hooks"])
    assert owner["usable_hook_count"] >= 2 and "low_public_footprint" not in owner["flags"]
    reasons = {x["source"]: x["reason"] for x in owner["excluded"]}  # LI1..LI3 = the profile's posts in order
    assert reasons == {"LI2": "personal", "LI3": "sensitive"}
    blob = str(owner).lower()  # not even the excluded posts' URLs stay on the card (PP-006)
    assert "ramadan" not in blob and "graduat" not in blob and "_grad" not in blob and " son " not in blob
    assert owner["role_tenure"]["bucket"] == "long" and owner["background"]["path"] == "finance"
    assert all("mystery" not in str(h) and "4 hours" not in h["text"] for h in owner["hooks"])

    # the manager's lead hook is her own post, not the owner's (PP-033)
    assert manager["hooks"][0]["source_url"].endswith("_training")
    assert manager["hooks"][0]["source_url"] != owner["hooks"][0]["source_url"]
    assert out["company_moment_rank1_count"] <= 1

    applied = apply_result(session, res, agent="person_profiler", clock=clock)
    assert len(applied["decision_log_ids"]) == 2
    saved = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    assert sorted(saved["cards"]) == sorted([w["owner"].id, w["manager"].id])
    session.refresh(w["owner"])
    card = w["owner"].card
    assert card["channel_plan"] == ["whatsapp", "email"] and card["primary_channel"] == "whatsapp"  # kept
    assert set(card) - {"channel_plan", "primary_channel"} <= set(CARD_FIELDS)
    assert card["writes"] in ("formal", "casual") and card["hooks"][0]["rank"] == 1
    session.refresh(w["manager"])
    assert w["manager"].card["sources"]  # the Buyer Mapper's sightings stay where they were
    assert session.scalar(select(func.count(Event.id)).where(Event.type == "person_profiler.card_built")) == 2

    # the Copywriter's handover check accepts the owner's card; the KPI counts it
    assert check_card_handover(session, w["owner"].id, clock=clock) is True
    kpi = wave1_usable_hooks_share(session, w["campaign"].id)
    assert kpi["people"] == 1 and kpi["with_min_hooks"] == 1 and kpi["wilson_95"][1] == 1.0
    assert card_needs_recheck(card, now=clock.now()) is False
    assert card_needs_recheck(card, now=clock.now() + timedelta(days=15)) is True


def test_switch_off_means_no_linkedin_reading_at_all(session, clock) -> None:
    w = world.build(session, clock, reading=False)
    li, fake = world.reader(session, clock, w)
    out = world.run(session, clock, w, {"linkedin_profile": li}).output
    assert fake.calls == [] and _reads(session) == 0
    assert any(
        x["action"] == "not_read" and x.get("reason") == "linkedin_profile_reading_off"
        for x in out["run_log"]
    )
    manager = out["cards"][w["manager"].id]
    assert all(
        "linkedin.com" not in u for u in manager["sources_used"]
    )  # her recorded post is not read either
    assert out["cards"][w["owner"].id]["decision"] == "card"  # built from the public web only


def test_cap_reached_waits_and_never_falls_back_to_apify(session, clock) -> None:
    w = world.build(session, clock)
    for _ in range(PROFILE_READ_DAILY_CAP):
        session.add(
            AccountAction(
                sending_account_id=w["account"].id,
                kind="profile_read",
                status="done",
                agent="buyer_mapper",
                campaign_id=w["campaign"].id,
                occurred_at=clock.now(),
            )
        )
    session.flush()
    li, fake = world.reader(session, clock, w)
    out = world.run(session, clock, w, {"linkedin_profile": li}).output
    assert fake.calls == []
    assert out["deferred"] == [{"person_id": w["owner"].id, "reason": "daily_read_cap_reached"}]
    assert not any(x.get("via") == "apify" for x in out["run_log"])
    assert out["cards"][w["owner"].id]["decision"] == "card"  # public sources still give a card


def test_suppressed_and_erased_people_are_never_profiled(session, clock) -> None:
    from paralax.domain.suppression import suppress

    w = world.build(session, clock)
    w["owner"].card = {
        **w["owner"].card,
        "card_version": "pp-1.0",
        "hooks": [{"text": "x"}],
        "writes": "formal",
    }
    suppress(session, type="person", value=w["owner"].id, reason="opt_out", clock=clock)
    w["manager"].erased_at = clock.now()
    session.flush()
    li, fake = world.reader(session, clock, w)
    res = world.run(session, clock, w, {"linkedin_profile": li})
    assert res.output["cards"] == {} and fake.calls == []
    assert res.output["deleted"] == [w["owner"].id]
    assert {"lead_id": w["lead_m"].id, "reason": "erased"} in res.output["skipped"]
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    session.refresh(w["owner"])
    assert list(w["owner"].card) == ["suppression_hash"]


def test_company_not_on_the_approved_list_is_refused(session, clock) -> None:
    w = world.build(session, clock, approved=False)
    li, fake = world.reader(session, clock, w)
    out = world.run(session, clock, w, {"linkedin_profile": li}).output
    assert out["decision"] == "not_on_approved_target_list" and out["cards"] == {} and fake.calls == []


def test_deletion_request_deletes_the_card_and_moves_the_lead_to_do_not_contact(session, clock) -> None:
    w = world.build(session, clock)
    li, _ = world.reader(session, clock, w)
    first = world.run(session, clock, w, {"linkedin_profile": li})
    persist(session, first, campaign_id=w["campaign"].id, clock=clock)
    res = world.run(
        session,
        clock,
        w,
        {},
        lead_id=w["lead_o"].id,
        event={
            "type": "reply",
            "channel": "linkedin",
            "text": "Please remove my data and do not contact me again.",
        },
    )
    assert res.output["decision"] == "delete" and res.output["escalate_reason"] == "data_subject_request"
    assert res.transitions == [
        (w["lead_o"].id, "do_not_contact", "person_profiler: deletion request (PP-008)")
    ]
    apply_result(session, res, agent="person_profiler", clock=clock)
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    session.refresh(w["owner"])
    assert list(w["owner"].card) == ["suppression_hash"]
    assert session.get(Lead, w["lead_o"].id).state == "do_not_contact"
    from paralax.domain.suppression import is_suppressed

    assert is_suppressed(session, person_id=w["owner"].id)


def test_fresh_cards_are_not_rebuilt_and_a_job_change_closes_the_card(session, clock) -> None:
    w = world.build(session, clock)
    li, fake = world.reader(session, clock, w)
    res = world.run(session, clock, w, {"linkedin_profile": li})
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)

    again = world.run(session, clock, w, {"linkedin_profile": li}).output
    assert again["cards"] == {} and len(fake.calls) == 1
    assert {x["reason"] for x in again["skipped"]} == {"card_fresh"}

    # first touch due: the card is older than 14 days (PP-035); a Monday (LinkedIn reads are weekday-only)
    clock.advance(days=21)
    moved = {world.OWNER_URL: world.owner_profile(clock, company="Blue Coast Homes")}
    li2, fake2 = world.reader(session, clock, w, moved)
    res2 = world.run(session, clock, w, {"linkedin_profile": li2}, lead_id=w["lead_o"].id)
    card = res2.output["cards"][w["owner"].id]
    assert card["decision"] == "escalate" and card["escalate_reason"] == "identity" and card["hooks"] == []
    assert {"recheck", "close_card", "notify_buyer_mapper"} <= set(res2.output["actions"])
    assert res2.human_tasks and res2.human_tasks[0]["kind"] == "manual_review"
    apply_result(session, res2, agent="person_profiler", clock=clock)
    persist(session, res2, campaign_id=w["campaign"].id, clock=clock)
    assert (
        session.scalar(select(func.count(Event.id)).where(Event.type == "person_profiler.person_moved")) == 1
    )
    assert session.scalar(select(func.count(HumanTask.id))) == 1
    session.refresh(w["owner"])
    assert w["owner"].card["identity_uncertain"] is True and w["owner"].card["hooks"] == []


def test_single_lead_refresh_keeps_colleague_cards_and_differs_from_their_lead_hook(session, clock) -> None:
    from paralax.db.models import Finding

    w = world.build(session, clock)
    w["owner"].profile_url = ""  # no LinkedIn: the owner's only hook is the company moment
    moment = session.scalars(select(Finding).where(Finding.kind == "hook")).one()
    moment.text = "Dune Line Motors says weekend enquiries doubled after the second showroom opened"
    src = [dict(x) for x in w["manager"].card["sources"]]
    src[1]["excerpt"] = "training two new sales staff"  # less relevant than the company moment
    w["manager"].card = {"sources": src}
    session.flush()
    res = world.run(session, clock, w, {}, lead_id=w["lead_o"].id)
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    session.refresh(w["owner"])
    owner_lead = w["owner"].card["hooks"][0]
    assert owner_lead["type"] == "company_moment"

    # the manager is profiled alone: on relevance the company moment would lead for her too; it already leads
    # for the owner, so her own post leads instead (PP-033), and the owner's stored card is not changed
    res2 = world.run(session, clock, w, {}, lead_id=w["lead_m"].id)
    card = res2.output["cards"][w["manager"].id]
    assert list(res2.output["cards"]) == [w["manager"].id]
    assert (
        card["hooks"][0]["source_url"].endswith("_training")
        and "colleagues" in card["hooks"][0]["hook_reason"]
    )
    assert card["hooks"][1]["source_url"] == owner_lead["source_url"]
    assert any(x["action"] == "lead_hook_swapped" for x in res2.output["run_log"])


def test_job_handler_dry_run_is_the_documented_entry_point(session, clock) -> None:
    from paralax.agents.registry import agent_job_handler
    from paralax.orchestrator.queue import enqueue

    w = world.build(session, clock)
    li, _ = world.reader(session, clock, w)
    handler = agent_job_handler(
        "person_profiler", adapters_factory=lambda jctx, job: {"linkedin_profile": li}
    )
    job = enqueue(
        session,
        kind="agent.person_profiler",
        payload={"mode": "dry_run", "input": {"campaign_company_id": w["cc"].id}},
        idempotency_key="pp-dry",
        campaign_id=w["campaign"].id,
        clock=clock,
    )

    class J:
        pass

    jctx = J()
    jctx.session, jctx.clock, jctx.settings = session, clock, None
    out = handler(jctx, job)
    assert out["mode"] == "dry_run" and set(out["output"]["cards"]) == {w["owner"].id, w["manager"].id}
    session.refresh(w["owner"])
    assert "hooks" not in (w["owner"].card or {})  # a dry run writes nothing
    agent_job_handler("person_profiler")
    _ = Person
