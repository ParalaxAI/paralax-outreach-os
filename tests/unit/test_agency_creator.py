"""Agency target briefs describe many prospects without requiring or fetching a website."""

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from paralax.agents.market_mapper.agent import brief_from_model
from paralax.db.models import Approval, Brief, Campaign, ClientProject, Job, ProjectProfileVersion
from paralax.services.campaign_creator import (
    generate_creation,
    prepare_creation,
    start_creation,
    submit_creation,
)
from tests.unit.test_workflow_creator import owner


def inputs(**edits):
    return {
        "mode": "agency",
        "agency_name": "Our Agency",
        "offer": "An AI enquiry and follow-up assistant",
        "agency_description": "We build automation for service businesses",
        "audience": "Dental clinics",
        "buyer_role": "Owner or clinic manager",
        "geography": "Dubai and Abu Dhabi",
        "countries": ["AE"],
        "problem": "Dental clinics lose enquiries because manual follow-up is delayed",
        "inclusion": "Multiple locations\nAccepts WhatsApp enquiries",
        "exclusion": "Hospital chains",
        **edits,
    }


def submit(session, row, user, clock):
    return submit_creation(
        session,
        row,
        user=user,
        revision=row.revision,
        selected=[0],
        goal_number="10",
        goal_metric="meetings booked",
        goal_date="2027-01-01",
        channel="email",
        budget="20",
        sender_name="Agency owner",
        clock=clock,
    )


def test_target_intake_prepares_owner_criteria_without_fetch_or_model(session, clock):
    user = owner(session)
    row = start_creation(session, user=user, inputs=inputs(), clock=clock)

    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError("An audience draft must not fetch a site or invoke a model")

    generate_creation(session, row, clock=clock, fetcher=Forbidden(), llm=Forbidden())
    assert row.status == "ready" and row.inputs["website"] == ""
    assert len(row.draft["segments"]) == 1
    segment = row.draft["segments"][0]
    assert segment["name"] == "Dental clinics" and segment["buyer_role"] == "Owner or clinic manager"
    assert segment["inclusion"] == ["Multiple locations", "Accepts WhatsApp enquiries"]
    assert segment["exclusion"] == ["Hospital chains"]
    ids = submit(session, row, user, clock)
    campaign = session.get_one(Campaign, ids[0])
    brief = session.scalar(select(Brief).where(Brief.campaign_id == campaign.id))
    targeting = brief_from_model(brief)["limits"]["targeting"]
    assert targeting["audience"] == "Dental clinics" and targeting["countries"] == ["AE"]
    assert targeting["inclusion"] == segment["inclusion"] and targeting["buyer_role"] == segment["buyer_role"]
    assert campaign.target_countries == ["AE"] and campaign.segment["name"] == "Dental clinics"
    assert session.scalar(select(Approval).where(Approval.campaign_id == campaign.id)).status == "pending"
    assert not session.scalar(select(Job).where(Job.kind.in_(["research.start", "message.send"])))
    profile = session.get_one(ProjectProfileVersion, campaign.profile_id)
    assert "segments" not in profile.content and "customer" not in profile.content
    assert profile.content["geography"] == "" and profile.content["name"] == "Our Agency"


def test_repeated_campaigns_reuse_agency_and_keep_targeting_separate(session, clock):
    user = owner(session)
    first = start_creation(session, user=user, inputs=inputs(), clock=clock)
    generate_creation(session, first, clock=clock)
    first_id = submit(session, first, user, clock)[0]
    original = session.get_one(Campaign, first_id)
    second = start_creation(
        session,
        user=user,
        inputs=inputs(
            project_id=first.project_id,
            agency_name="",
            offer="",
            audience="Independent hotels",
            buyer_role="Hotel general managers",
            geography="Abu Dhabi",
            request_key="second",
        ),
        clock=clock,
    )
    generate_creation(session, second, clock=clock)
    second_id = submit(session, second, user, clock)[0]
    assert second.project_id == first.project_id
    assert session.scalar(select(func.count()).select_from(ClientProject)) == 1
    assert session.scalar(select(func.count()).select_from(Campaign)) == 2
    assert original.segment["name"] == "Dental clinics"
    assert session.get_one(Campaign, second_id).segment["name"] == "Independent hotels"
    assert original.profile_id != session.get_one(Campaign, second_id).profile_id


@pytest.mark.parametrize(
    "edits",
    [
        {"audience": ""},
        {"countries": ["not-a-country"]},
        {"countries": []},
        {"buyer_role": ""},
        {"website": "prospect.example"},
        {"inclusion": "x" * 301},
    ],
)
def test_invalid_target_brief_is_rejected_before_project_creation(session, clock, edits):
    user = owner(session)
    with pytest.raises(ValueError):
        start_creation(session, user=user, inputs=inputs(**edits), clock=clock)
    assert session.scalar(select(func.count()).select_from(ClientProject)) == 0


def test_agency_request_replay_refuses_different_targeting(session, clock):
    user = owner(session)
    value = inputs(request_key="same-request")
    first = start_creation(session, user=user, inputs=value, clock=clock)
    assert start_creation(session, user=user, inputs=value, clock=clock).id == first.id
    with pytest.raises(ValueError, match="different"):
        start_creation(session, user=user, inputs={**value, "audience": "Hotels"}, clock=clock)


def test_target_prepare_handler_is_local_and_does_not_start_research(session, clock):
    user = owner(session)
    row = start_creation(session, user=user, inputs=inputs(), clock=clock)
    context = SimpleNamespace(session=session, clock=clock)
    result = prepare_creation(context, SimpleNamespace(payload={"creation_id": row.id}))
    assert result["status"] == "ready" and row.draft["warnings"] == []


def test_target_criteria_are_part_of_the_existing_brief_approval_hash(session, clock):
    from paralax.services.campaigns import StaleApproval, decide_approval

    user = owner(session)
    row = start_creation(session, user=user, inputs=inputs(), clock=clock)
    generate_creation(session, row, clock=clock)
    campaign_id = submit(session, row, user, clock)[0]
    brief = session.scalar(select(Brief).where(Brief.campaign_id == campaign_id))
    approval = session.scalar(select(Approval).where(Approval.campaign_id == campaign_id))
    brief.limits = {**brief.limits, "targeting": {**brief.limits["targeting"], "buyer_role": "CEO"}}
    session.flush()
    with pytest.raises(StaleApproval):
        decide_approval(session, approval.id, user=user, decision="approved", clock=clock)
    assert session.get_one(Campaign, campaign_id).approved_brief_id is None


def test_retargeting_updates_the_target_snapshot_and_requires_new_approval(session, clock):
    from paralax.services.workflow_addons import retarget

    user = owner(session)
    row = start_creation(session, user=user, inputs=inputs(), clock=clock)
    generate_creation(session, row, clock=clock)
    campaign_id = submit(session, row, user, clock)[0]
    original = session.get_one(Campaign, campaign_id)
    replacement = retarget(
        session,
        original,
        user=user,
        edits={"buyer_role": "Operations director"},
        request_key="changed-role",
        clock=clock,
    )
    brief = session.scalar(select(Brief).where(Brief.campaign_id == replacement.id))
    assert brief.limits["targeting"]["buyer_role"] == "Operations director"
    assert brief.limits["targeting"]["audience"] == "Dental clinics"
    assert replacement.approved_brief_id is None
    assert session.scalar(select(Approval).where(Approval.campaign_id == replacement.id)).status == "pending"


def test_creator_defaults_to_audience_intake_without_a_website(session, clock):
    user = owner(session)
    value = inputs()
    value.pop("mode")
    row = start_creation(session, user=user, inputs=value, clock=clock)
    assert row.inputs["mode"] == "agency" and row.inputs["website"] == ""


def test_foreign_agency_profile_is_not_usable_by_another_member(session, clock):
    from paralax.web.auth import create_user

    user = owner(session)
    first = start_creation(session, user=user, inputs=inputs(), clock=clock)
    generate_creation(session, first, clock=clock)
    submit(session, first, user, clock)
    other = create_user(session, "Other", "other-agency@example.test", "test-password-123", role="member")
    with pytest.raises(ValueError, match="your active"):
        start_creation(session, user=other, inputs=inputs(project_id=first.project_id), clock=clock)


def test_stale_agency_profile_cannot_be_overwritten_by_an_old_campaign_draft(session, clock):
    user = owner(session)
    first = start_creation(session, user=user, inputs=inputs(), clock=clock)
    generate_creation(session, first, clock=clock)
    submit(session, first, user, clock)
    later = start_creation(session, user=user, inputs=inputs(project_id=first.project_id), clock=clock)
    generate_creation(session, later, clock=clock)
    profile = session.get_one(ProjectProfileVersion, first.profile_id)
    session.add(
        ProjectProfileVersion(
            project_id=first.project_id,
            version=profile.version + 1,
            content={**profile.content, "offer": "An updated agency offer"},
            content_hash="new-approved-version",
            approved_at=clock.now(),
        )
    )
    session.flush()
    with pytest.raises(ValueError, match="profile changed"):
        submit(session, later, user, clock)
    assert session.scalar(select(func.count()).select_from(Campaign)) == 1


def test_legacy_brief_edit_preserves_agency_targeting_in_the_next_approval(session, clock):
    from paralax.services.campaigns import submit_brief

    user = owner(session)
    row = start_creation(session, user=user, inputs=inputs(), clock=clock)
    generate_creation(session, row, clock=clock)
    campaign_id = submit(session, row, user, clock)[0]
    campaign = session.get_one(Campaign, campaign_id)
    original = session.scalar(select(Brief).where(Brief.campaign_id == campaign_id))
    revised = submit_brief(
        session,
        campaign,
        direction=original.direction,
        offer=original.offer,
        geography="Dubai",
        goal_number=15,
        goal_metric=original.goal_metric,
        goal_date=original.goal_date,
        limits={"channels": ["email"], "budget": "30"},
        sender_name=original.sender_name,
        sender_company=original.sender_company,
        user_id=user.id,
        clock=clock,
    )
    assert revised.limits["targeting"]["audience"] == "Dental clinics"
    assert revised.limits["targeting"]["inclusion"] == original.limits["targeting"]["inclusion"]
    assert revised.limits["targeting"]["geography"] == "Dubai"
    assert original.limits["targeting"]["geography"] == "Dubai and Abu Dhabi"
    assert revised.version == original.version + 1 and revised.approved_at is None
