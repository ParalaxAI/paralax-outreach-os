"""Source-backed opportunities, owned workspace records and editing without send/approval shortcuts."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.adapters.capabilities.web_fetch import Page
from paralax.core.config import Settings
from paralax.db.models import (
    Approval,
    Campaign,
    ClientProject,
    Finding,
    Job,
    Message,
    MessageBatch,
    ProjectProfileVersion,
    SendAttempt,
)
from paralax.services import market_strategy as strategy
from paralax.services.campaign_workspace import owned_campaign, view
from paralax.services.workspace_drafts import draft_hash, edit_draft
from tests.guardrails.builders import build_world
from tests.unit.test_workflow_creator import owner


class Model:
    def complete_json(self, task, *, schema, **kwargs):
        assert task == "brief_drafter"
        return schema.model_validate(
            {
                "name": "Agency",
                "description": "Agency context",
                "offer": "Automation",
                "geography": "Dubai",
                "segments": [
                    {
                        "name": "Dental clinics",
                        "buyer_role": "Owner",
                        "problem": "Dental clinics lose enquiries because manual follow-up is delayed",
                        "rationale": "Owner-provided automation offer is relevant to this hypothesis",
                        "source_ids": ["owner_input"],
                        "inclusion": ["Multiple locations"],
                        "exclusion": [],
                    }
                ],
            }
        )


def agency(session, clock):
    user = owner(session)
    project = strategy.create_agency(
        session,
        user=user,
        name="Our agency",
        offer="Enquiry automation",
        description="Agency context",
        request_key="agency",
        clock=clock,
    )
    return user, project


def research(session, clock, user, project, **extra):
    return strategy.request_strategy(
        session,
        project_id=project.id,
        user=user,
        request_key="research",
        values={"category": "Automation", "geography": "Dubai", "countries": ["AE"], **extra},
        clock=clock,
    )


def test_agency_setup_replay_and_strategy_to_existing_gate_one_draft(session, clock):
    user, project = agency(session, clock)
    assert (
        strategy.create_agency(
            session,
            user=user,
            name="Our agency",
            offer="Enquiry automation",
            description="Agency context",
            request_key="agency",
            clock=clock,
        ).id
        == project.id
    )
    row = research(session, clock, user, project)
    ctx = SimpleNamespace(session=session, clock=clock, settings=Settings(paralax_env="test"))
    strategy.prepare_strategy(ctx, SimpleNamespace(payload={"operation_id": row.id}), llm=Model())
    assert row.status == "ready" and row.result["cards"][0]["name"] == "Dental clinics"
    creation = strategy.choose_opportunity(
        session, row, user=user, index=0, revision=row.revision, request_key="choose", clock=clock
    )
    assert creation.inputs["mode"] == "agency" and creation.inputs["audience"] == "Dental clinics"
    assert not session.scalar(select(Campaign)) and not session.scalar(select(Approval))
    assert not session.scalar(select(Job).where(Job.kind == "message.send"))
    assert (
        strategy.choose_opportunity(
            session, row, user=user, index=0, revision=row.revision, request_key="choose", clock=clock
        ).id
        == creation.id
    )


def test_competitor_sources_are_bounded_cached_and_not_silently_confirmed(session, clock):
    user, project = agency(session, clock)
    row = research(session, clock, user, project, competitors="competitor.example")

    class Fetch:
        calls = 0

        def fetch(self, url):
            self.calls += 1
            return Page(
                url=url,
                final_url=url,
                status=200,
                text="Public automation service description",
                fetched_at=clock.now(),
            )

    fetch = Fetch()
    ctx = SimpleNamespace(session=session, clock=clock, settings=Settings(paralax_env="test"))
    strategy.prepare_strategy(
        ctx, SimpleNamespace(payload={"operation_id": row.id}), llm=Model(), fetcher=fetch
    )
    item = row.result["competitors"][0]
    assert item["status"] == "ok" and item["confirmed"] is False and fetch.calls == 1
    assert session.get_one(Finding, item["finding_id"]).source_url == "https://competitor.example/"
    strategy.prepare_strategy(
        ctx, SimpleNamespace(payload={"operation_id": row.id}), llm=Model(), fetcher=fetch
    )
    assert fetch.calls == 1


def test_manual_card_and_stale_profile_are_safe(session, clock):
    user, project = agency(session, clock)
    row = research(session, clock, user, project)
    row.status, row.result = "ready", {"cards": [], "sources": [{"id": "owner_input", "url": ""}]}
    strategy.save_manual_card(
        session,
        row,
        user=user,
        revision=row.revision,
        values={
            "name": "Hotels",
            "buyer_role": "Manager",
            "problem": "Hotels lose enquiries when manual replies are delayed",
            "rationale": "Owner-proposed hypothesis",
            "inclusion": "Independent properties",
        },
    )
    assert len(row.result["cards"]) == 1
    profile = session.get_one(ProjectProfileVersion, row.payload["profile_id"])
    session.add(
        ProjectProfileVersion(
            project_id=project.id,
            version=profile.version + 1,
            content=profile.content,
            content_hash="new",
            approved_at=clock.now(),
        )
    )
    session.flush()
    with pytest.raises(ValueError, match="profile changed"):
        strategy.choose_opportunity(
            session, row, user=user, index=0, revision=row.revision, request_key="choose", clock=clock
        )


def editable_world(session, clock):
    w = build_world(session, clock, channel="email")
    user = owner(session)
    project = ClientProject(name="Our agency", owner_user_id=user.id, status="active")
    session.add(project)
    session.flush()
    w.campaign.owner_user_id, w.campaign.project_id = user.id, project.id
    w.batch.status, w.message.status = "drafting", "draft"
    return w, user


def test_workspace_links_company_person_message_and_hides_erased_people(session, clock):
    w, user = editable_world(session, clock)
    assert owned_campaign(session, w.campaign.id, user).id == w.campaign.id
    company = view(session, w.campaign, tab="companies", company_id=w.company.id)
    assert company["companies"][0][1].id == w.company.id
    people = view(session, w.campaign, tab="people", company_id=w.company.id)
    assert people["people"][0][1].id == w.person.id
    messages = view(session, w.campaign, tab="messages", lead_id=w.lead.id)
    assert messages["selected"][0].id == w.message.id
    assert any(item["finding"] is not None for item in messages["claims"])
    w.person.erased_at = clock.now()
    session.flush()
    with pytest.raises(LookupError):
        view(session, w.campaign, tab="messages", message_id=w.message.id)


def test_workspace_edit_creates_fresh_approval_without_send_and_preserves_lineage(session, clock):
    w, user = editable_world(session, clock)
    original_playbook = w.message.playbook_version_id
    base = draft_hash(w.message)
    row = edit_draft(
        session,
        campaign_id=w.campaign.id,
        message_id=w.message.id,
        user=user,
        subject=w.message.subject,
        body=w.message.body + "\n",
        base_hash=base,
        request_key="edit",
        clock=clock,
    )
    approval = session.get_one(Approval, row.result["approval_id"])
    assert approval.status == "pending" and w.batch.status == "sample_pending"
    assert w.message.id in [item["message_id"] for item in approval.snapshot["messages"]]
    assert w.message.playbook_version_id == original_playbook and len(w.claims) == 2
    assert not session.scalar(select(Job).where(Job.kind == "message.send"))
    assert (
        edit_draft(
            session,
            campaign_id=w.campaign.id,
            message_id=w.message.id,
            user=user,
            subject=w.message.subject,
            body=w.message.body,
            base_hash=base,
            request_key="edit",
            clock=clock,
        ).id
        == row.id
    )


@pytest.mark.parametrize("reason", ["released", "attempted", "stale"])
def test_workspace_refuses_unsafe_or_stale_edits(session, clock, reason):
    w, user = editable_world(session, clock)
    base = draft_hash(w.message)
    if reason == "released":
        w.batch.status = "released"
    elif reason == "attempted":
        session.add(SendAttempt(message_id=w.message.id, idempotency_key="old", attempted_at=clock.now()))
        session.flush()
    else:
        base = "stale"
    with pytest.raises(ValueError):
        edit_draft(
            session,
            campaign_id=w.campaign.id,
            message_id=w.message.id,
            user=user,
            subject="Changed",
            body="Changed body",
            base_hash=base,
            request_key="blocked",
            clock=clock,
        )


def test_multiple_manual_edits_remain_in_the_final_sample(session, clock):
    w, user = editable_world(session, clock)
    messages = [w.message]
    for i in range(30):
        msg = Message(
            lead_id=w.lead.id,
            batch_id=w.batch.id,
            channel="email",
            subject=f"Draft {i}",
            body="Owner draft for review",
            status="draft",
        )
        session.add(msg)
        messages.append(msg)
    session.flush()
    first = edit_draft(
        session,
        campaign_id=w.campaign.id,
        message_id=messages[-1].id,
        user=user,
        subject="First edit",
        body="First revised draft",
        base_hash=draft_hash(messages[-1]),
        request_key="one",
        clock=clock,
    )
    second = edit_draft(
        session,
        campaign_id=w.campaign.id,
        message_id=messages[-2].id,
        user=user,
        subject="Second edit",
        body="Second revised draft",
        base_hash=draft_hash(messages[-2]),
        request_key="two",
        clock=clock,
    )
    approval = session.get_one(Approval, second.result["approval_id"])
    ids = {m["message_id"] for m in approval.snapshot["messages"]}
    assert {messages[-1].id, messages[-2].id} <= ids
    assert session.get_one(Approval, first.result["approval_id"]).status == "changes_requested"


def test_edit_revision_and_sample_snapshot_follow_person_erasure(session, clock):
    from paralax.services.erasure import erase

    w, user = editable_world(session, clock)
    row = edit_draft(
        session,
        campaign_id=w.campaign.id,
        message_id=w.message.id,
        user=user,
        subject="Draft for Feras",
        body="Hi Feras, please review this draft.",
        base_hash=draft_hash(w.message),
        request_key="private-edit",
        clock=clock,
    )
    approval = session.get_one(Approval, row.result["approval_id"])
    erase(session, person_id=w.person.id, requested_by=user.id, clock=clock)
    assert row.payload == {} and row.result["privacy_archived"] is True
    assert all(
        item["body"] == "[Erased]" for item in approval.snapshot["messages"] if item["lead_id"] == w.lead.id
    )


def test_unqualified_strategy_keeps_sources_and_manual_cards_without_model_guesses(
    session, clock, monkeypatch
):
    monkeypatch.setattr("paralax.training.harness.is_qualified", lambda *a, **kw: False)
    user, project = agency(session, clock)
    row = research(session, clock, user, project)
    ctx = SimpleNamespace(session=session, clock=clock, settings=Settings(paralax_env="test"))
    strategy.prepare_strategy(ctx, SimpleNamespace(payload={"operation_id": row.id}))
    assert row.status == "ready" and row.result["cards"] == []
    assert "qualifying model" in row.result["warnings"][0]


def test_blocked_competitor_is_recorded_without_retrying_another_reader(session, clock):
    from paralax.adapters.impl.web_fetch_scrapling import BotCheck

    user, project = agency(session, clock)
    row = research(session, clock, user, project, competitors="blocked.example")

    class Blocked:
        calls = 0

        def fetch(self, url):
            self.calls += 1
            raise BotCheck("challenge")

    reader = Blocked()
    strategy.prepare_strategy(
        SimpleNamespace(session=session, clock=clock, settings=Settings(paralax_env="test")),
        SimpleNamespace(payload={"operation_id": row.id}),
        llm=Model(),
        fetcher=reader,
    )
    assert reader.calls == 1 and row.result["competitors"][0]["status"] == "blocked"
    assert not row.result["competitors"][0].get("finding_id")


def test_model_cannot_invent_a_source_reference(session, clock):
    class Invented(Model):
        def complete_json(self, *args, **kwargs):
            result = super().complete_json(*args, **kwargs)
            result.segments[0].source_ids = ["invented-finding"]
            return result

    user, project = agency(session, clock)
    row = research(session, clock, user, project)
    strategy.prepare_strategy(
        SimpleNamespace(session=session, clock=clock, settings=Settings(paralax_env="test")),
        SimpleNamespace(payload={"operation_id": row.id}),
        llm=Invented(),
    )
    assert row.result["cards"] == [] and "invalid" in row.result["warnings"][0]


def test_postgres_old_approval_waits_for_edit_and_cannot_release_revised_text(factory, engine, clock):
    if engine.dialect.name != "postgresql":
        pytest.skip("Concurrent approval/edit serialization uses production row locks")
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import event

    from paralax.db.models import User
    from paralax.services.batches import request_sample_approval
    from paralax.services.campaigns import ApprovalAlreadyDecided, decide_approval

    with factory() as session:
        world, user = editable_world(session, clock)
        old = request_sample_approval(session, world.batch, requested_by=user.id, clock=clock)
        ids = world.campaign.id, world.message.id, user.id, old.id, world.batch.id
        session.commit()
    edited, release, attempted = threading.Event(), threading.Event(), threading.Event()
    identity = {}

    def observe(conn, cursor, statement, params, context, many):
        if (
            threading.get_ident() == identity.get("approver")
            and "FOR UPDATE" in statement
            and "campaigns" in statement
        ):
            attempted.set()

    event.listen(engine, "before_cursor_execute", observe)

    def change():
        with factory() as session:
            user = session.get_one(User, ids[2])
            msg = session.get_one(Message, ids[1])
            row = edit_draft(
                session,
                campaign_id=ids[0],
                message_id=ids[1],
                user=user,
                subject=msg.subject,
                body=msg.body + "\nRevised wording.",
                base_hash=draft_hash(msg),
                request_key="concurrent",
                clock=clock,
            )
            edited.set()
            assert release.wait(10)
            session.commit()
            return row.result["approval_id"]

    def approve_old():
        identity["approver"] = threading.get_ident()
        with factory() as session:
            user = session.get_one(User, ids[2])
            try:
                decide_approval(session, ids[3], user=user, decision="approved", clock=clock)
            except ApprovalAlreadyDecided:
                session.rollback()
                return "refused"
            raise AssertionError("Old approval unexpectedly accepted revised text")

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            edit_future = pool.submit(change)
            assert edited.wait(10)
            approve_future = pool.submit(approve_old)
            try:
                assert attempted.wait(10)
            finally:
                release.set()
            new_id = edit_future.result(timeout=15)
            assert approve_future.result(timeout=15) == "refused"
        with factory() as session:
            batch = session.get_one(MessageBatch, ids[4])
            assert batch.status == "sample_pending" and batch.sample_approval_id == new_id
            assert session.get_one(Approval, new_id).status == "pending"
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", observe)
