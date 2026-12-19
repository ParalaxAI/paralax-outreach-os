"""End-to-end service boundaries for the six separately delivered additions."""

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from paralax.adapters.impl._common import NULL_METER
from paralax.adapters.impl.explee_workflow import validate_filters
from paralax.core.config import Settings
from paralax.db.models import (
    Approval,
    Campaign,
    ContactPoint,
    ImportRowAudit,
    ProjectProfileVersion,
)
from paralax.domain.suppression import is_suppressed, suppress
from paralax.services.prospect_exclusions import add_exclusion, exclusion_reason
from paralax.services.workflow_addons import (
    accept_refresh,
    approve_filters,
    owned_operation,
    queue_operation,
    retarget,
    run_operation,
)
from paralax.services.workflow_imports import parse_csv
from tests.unit.test_workflow_creator import make_draft


@pytest.fixture
def setup(session, clock):
    from paralax.services.campaign_creator import submit_creation

    user, draft = make_draft(session, clock)
    ids = submit_creation(
        session,
        draft,
        user=user,
        revision=draft.revision,
        selected=[0],
        goal_number="10",
        goal_metric="meetings",
        goal_date="2027-01-01",
        channel="email",
        budget="25",
        sender_name="Owner",
        clock=clock,
    )
    campaign = session.get_one(Campaign, ids[0])
    ctx = SimpleNamespace(session=session, clock=clock, settings=Settings(paralax_env="test"))
    return user, campaign, ctx


def operation(setup, *, kind, payload, key="request"):
    user, campaign, ctx = setup
    return queue_operation(
        ctx.session,
        project_id=campaign.project_id,
        campaign_id=campaign.id,
        user=user,
        kind=kind,
        payload=payload,
        request_key=key,
        clock=ctx.clock,
    )


def drive(ctx, row, **kwargs):
    return run_operation(ctx, SimpleNamespace(payload={"operation_id": row.id}), **kwargs)


FILTERS = {
    "company_filters": {"definition": "clinics", "geo_include": ["AE"]},
    "people_filters": {"job_titles": ["Director"]},
}


def approved_plan(setup):
    user, _, ctx = setup
    row = operation(setup, kind="filters", payload={"query": "Clinic directors in UAE"})
    row.status = "ready"
    approve_filters(ctx.session, row, user=user, revision=row.revision, filters=FILTERS)
    return row


def test_request_replay_returns_same_task_and_changed_payload_is_rejected(setup):
    row = operation(setup, kind="filters", payload={"query": "clinics"})
    assert operation(setup, kind="filters", payload={"query": "clinics"}).id == row.id
    with pytest.raises(ValueError, match="different input"):
        operation(setup, kind="filters", payload={"query": "hotels"})


def test_filter_preview_is_free_of_search_and_needs_explicit_review(setup):
    class Parser:
        def parse_filters(self, query):
            return FILTERS

    user, _, ctx = setup
    row = operation(setup, kind="filters", payload={"query": "clinics"})
    drive(ctx, row, adapter=Parser())
    assert row.status == "ready"
    with pytest.raises(ValueError, match="approve"):
        operation(setup, kind="enrich", payload={"filter_operation_id": row.id})
    approve_filters(ctx.session, row, user=user, revision=row.revision, filters=FILTERS)
    assert row.status == "approved"


@pytest.mark.parametrize(
    "filters",
    [
        {"company_filters": {"typo": True}, "people_filters": {}},
        {"company_filters": {}, "people_filters": {"criteria": ["Expensive extra AI scoring"]}},
    ],
)
def test_invalid_or_extra_paid_filters_fail_before_external_lookup(filters):
    with pytest.raises(ValueError):
        validate_filters(filters)


def test_foreign_filter_geography_cannot_be_approved(setup):
    user, _, ctx = setup
    row = operation(setup, kind="filters", payload={"query": "clinics"})
    row.status = "ready"
    with pytest.raises(ValueError, match="countries"):
        approve_filters(
            ctx.session,
            row,
            user=user,
            revision=row.revision,
            filters={"company_filters": {"geo_include": ["US"]}, "people_filters": {}},
        )


def test_refresh_only_selected_fields_and_campaign_remains_pinned(setup):
    user, campaign, ctx = setup
    old_id = campaign.profile_id
    row = operation(setup, kind="refresh", payload={})
    row.result = {
        "base_profile_id": old_id,
        "draft": {
            "name": "A new company label",
            "offer": "Refreshed owner-approved offer",
            "description": "A changed description",
            "geography": "UAE",
            "sources": [],
        },
    }
    row.status = "ready"
    previous = ctx.session.get_one(ProjectProfileVersion, old_id)
    profile = accept_refresh(
        ctx.session, row, user=user, revision=row.revision, fields=["offer"], edits={}, clock=ctx.clock
    )
    assert profile.content["offer"] == "Refreshed owner-approved offer"
    assert profile.content["name"] == previous.content["name"]
    assert campaign.profile_id == old_id
    assert previous.content["offer"] != profile.content["offer"]


def test_stale_profile_draft_cannot_overwrite_a_new_approval(setup):
    user, campaign, ctx = setup
    row = operation(setup, kind="refresh", payload={})
    row.result = {"base_profile_id": "superseded", "draft": {}}
    row.status = "ready"
    with pytest.raises(ValueError, match="changed"):
        accept_refresh(
            ctx.session, row, user=user, revision=row.revision, fields=["offer"], edits={}, clock=ctx.clock
        )
    assert ctx.session.get_one(Campaign, campaign.id).profile_id == campaign.profile_id


def test_exclusion_archive_cannot_remove_a_dnc_suppression(setup):
    _, campaign, ctx = setup
    row = add_exclusion(ctx.session, campaign.project_id, kind="domain", value="blocked.example", label="CRM")
    assert exclusion_reason(ctx.session, campaign.id, domain="blocked.example") == "excluded_from_lookup"
    suppress(ctx.session, type="domain", value="blocked.example", reason="STOP", clock=ctx.clock)
    row.active = False
    assert exclusion_reason(ctx.session, campaign.id, domain="blocked.example") == "do_not_contact"
    assert is_suppressed(ctx.session, email_domains=["blocked.example"])


def test_background_search_filters_owned_candidates_then_polls_without_resubmission(setup):
    _, campaign, ctx = setup
    plan = approved_plan(setup)
    add_exclusion(ctx.session, campaign.project_id, kind="domain", value="owned.example", label="CRM")

    class Adapter:
        name, meter = "fake", NULL_METER
        submitted = []
        polls = 0

        def search_people(self, *args, **kwargs):
            return {
                "people": [
                    {
                        "first_name": "Jane",
                        "last_name": "Smith",
                        "company_domain": domain,
                        "company_geo": "AE",
                    }
                    for domain in ("owned.example", "new.example")
                ]
            }

        def submit_batch(self, contacts, **kwargs):
            self.submitted.append(contacts)
            return "task-1"

        def poll_batch(self, task_id, **kwargs):
            self.polls += 1
            return {
                "meta": {"status": "completed", "credits_charged": 1.5},
                "contacts": [
                    {
                        "first_name": "Jane",
                        "last_name": "Smith",
                        "company_domain": "new.example",
                        "email": "jane@new.example",
                    }
                ],
            }

    adapter = Adapter()
    row = operation(
        setup,
        kind="enrich",
        payload={
            "filter_operation_id": plan.id,
            "max_contacts": 1,
            "scan_limit": 3,
            "preset": "basic",
            "confirm_paid": True,
        },
        key="enrich",
    )
    for _ in range(8):
        drive(ctx, row, adapter=adapter)
    assert row.status == "completed", row.error
    assert len(adapter.submitted) == 1 and len(adapter.submitted[0]) == 1
    assert adapter.submitted[0][0]["company_domain"] == "new.example"
    assert adapter.polls == 1
    assert row.result["contacts"][0]["verification"] == "unverified"
    assert not ctx.session.scalar(select(ContactPoint.id))


def test_every_import_row_has_an_outcome_without_verifying_or_starting_outreach(setup):
    _, campaign, ctx = setup
    suppress(ctx.session, type="email", value="stop@stop.example", reason="STOP", clock=ctx.clock)
    value = (
        "first_name,last_name,company_domain,email,client_ref\n"
        "Jane,Smith,new.example,jane@new.example,one\n"
        "Jane,Smith,new.example,jane@new.example,two\n"
        "No,Email,bad.example,broken,three\n"
        "Stop,Person,stop.example,stop@stop.example,four\n"
        ",,missing.example,,five\n"
    )
    row = operation(setup, kind="import", payload={"csv": value})
    drive(ctx, row)
    assert row.status == "completed", row.error
    audits = list(
        ctx.session.scalars(
            select(ImportRowAudit)
            .where(ImportRowAudit.operation_id == row.id)
            .order_by(ImportRowAudit.row_index)
        )
    )
    assert len(audits) == 5
    assert [a.reason for a in audits] == [
        "",
        "duplicate_in_file",
        "invalid_email",
        "do_not_contact",
        "missing_fields",
    ]
    assert ctx.session.scalar(select(ContactPoint)).verification == "unverified"
    assert campaign.status == "brief_pending"
    drive(ctx, row)
    assert ctx.session.scalar(select(func.count()).select_from(ImportRowAudit)) == 5


def test_retarget_archives_no_history_and_requires_new_brief_approval(setup):
    user, campaign, ctx = setup
    old_brief, old_profile = campaign.approved_brief_id, campaign.profile_id
    child = retarget(
        ctx.session,
        campaign,
        user=user,
        edits={"buyer_role": "Operations director"},
        request_key="retarget",
        clock=ctx.clock,
    )
    assert child.id != campaign.id and child.status == "brief_pending"
    assert child.profile_id == old_profile and campaign.approved_brief_id == old_brief
    assert campaign.options["retargeted_by"] == child.id
    assert child.options["auto_target_list_in_testing"] is False
    assert ctx.session.scalar(select(Approval).where(Approval.campaign_id == child.id)).status == "pending"
    assert (
        retarget(
            ctx.session,
            campaign,
            user=user,
            edits={"buyer_role": "Operations director"},
            request_key="retarget",
            clock=ctx.clock,
        ).id
        == child.id
    )
    with pytest.raises(ValueError, match="different targeting"):
        retarget(
            ctx.session,
            campaign,
            user=user,
            edits={"buyer_role": "Other role"},
            request_key="retarget",
            clock=ctx.clock,
        )


def test_erasure_scrubs_new_operation_payloads_and_keeps_anonymous_audit(setup):
    from paralax.services.erasure import erase

    _, _, ctx = setup
    row = operation(
        setup,
        kind="import",
        payload={
            "csv": (
                "first_name,last_name,company_domain,email,client_ref\n"
                "Jane,Smith,new.example,jane@new.example,person-Jane\n"
            )
        },
    )
    drive(ctx, row)
    erase(ctx.session, email="jane@new.example", requested_by="owner", clock=ctx.clock)
    assert row.payload == {} and row.result["privacy_archived"] is True
    audit = ctx.session.scalar(select(ImportRowAudit))
    assert audit.client_ref == "" and audit.reason == "erased" and audit.outcome == "imported"


def test_other_owner_cannot_read_an_operation(setup):
    from paralax.web.auth import create_user

    _, _, ctx = setup
    row = operation(setup, kind="filters", payload={"query": "clinics"})
    other = create_user(ctx.session, "Other", "other@example.test", "a-strong-test-password", role="member")
    ctx.session.flush()
    with pytest.raises(LookupError):
        owned_operation(ctx.session, row.id, other)


def test_csv_missing_column_does_not_silently_discard_input_rows():
    with pytest.raises(ValueError, match="CSV needs"):
        parse_csv("email\na@example.com\n")


def test_partial_final_search_page_preserves_offset_and_scan_cap(setup):
    _, _, ctx = setup
    plan = approved_plan(setup)

    class Adapter:
        name = "fake"
        seen = []

        def search_people(self, filters, *, page, limit, intent_key):
            self.seen.append(((page - 1) * limit, limit))
            return {"people": [{} for _ in range(limit)]}

    adapter = Adapter()
    row = operation(
        setup,
        kind="enrich",
        payload={
            "filter_operation_id": plan.id,
            "max_contacts": 1,
            "scan_limit": 152,
            "preset": "basic",
            "confirm_paid": True,
        },
        key="page-boundary",
    )
    for _ in range(4):
        drive(ctx, row, adapter=adapter)
    assert adapter.seen == [(0, 100), (100, 50), (150, 2)]
    assert row.result["scanned"] == 152 and row.status == "completed"


def test_phone_erasure_also_scrubs_email_import_operation_for_the_matched_person(setup):
    from paralax.services.erasure import erase

    _, _, ctx = setup
    row = operation(
        setup,
        kind="import",
        payload={
            "csv": (
                "first_name,last_name,company_domain,email\nJane,Smith,clinic.example,jane@clinic.example\n"
            )
        },
    )
    drive(ctx, row)
    person_id = ctx.session.scalar(select(ImportRowAudit.person_id))
    ctx.session.add(
        ContactPoint(
            person_id=person_id,
            channel="phone",
            value_normalized="+971501112233",
            source="owner",
            collected_at=ctx.clock.now(),
        )
    )
    ctx.session.flush()
    erase(ctx.session, phone="+971501112233", requested_by="owner", clock=ctx.clock)
    assert row.payload == {} and row.result["privacy_archived"] is True


def test_background_acquisition_skips_owned_unverified_email_before_purchasing_it_again(setup):
    _, campaign, ctx = setup
    row = operation(
        setup,
        kind="import",
        payload={
            "csv": (
                "first_name,last_name,company_domain,email\nJane,Smith,clinic.example,jane@clinic.example\n"
            )
        },
    )
    drive(ctx, row)
    person_id = ctx.session.scalar(select(ImportRowAudit.person_id))
    assert (
        exclusion_reason(ctx.session, campaign.id, person_id=person_id, domain="clinic.example")
        == "already_owned_contact"
    )
    # The existing Contact Finder retains its own unverified-source verification/fallback policy.
    assert (
        exclusion_reason(
            ctx.session, campaign.id, person_id=person_id, domain="clinic.example", include_unverified=False
        )
        == ""
    )


def test_import_after_brief_approval_enters_existing_research_without_a_send(setup):
    from paralax.db.models import CampaignCompany, Job
    from paralax.orchestrator.pipeline import start_imported_research
    from paralax.services.campaigns import decide_approval

    user, campaign, ctx = setup
    approval = ctx.session.scalar(select(Approval).where(Approval.campaign_id == campaign.id))
    decide_approval(ctx.session, approval.id, user=user, decision="approved", clock=ctx.clock)
    assert campaign.approved_brief_id
    row = operation(
        setup,
        kind="import",
        payload={
            "csv": (
                "first_name,last_name,company_domain,email\nJane,Smith,clinic.example,jane@clinic.example\n"
            )
        },
    )
    drive(ctx, row)
    assert row.status == "completed", row.error
    assert row.result["research_queued"] == 1
    cc = ctx.session.scalar(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign.id))
    assert cc.industry_id and cc.scores["source"] == "owner_import"
    assert start_imported_research(ctx.session, campaign.id, ctx.clock) == 1
    jobs = list(ctx.session.scalars(select(Job).where(Job.campaign_id == campaign.id)))
    assert sum(j.kind == "agent.proxy_researcher" for j in jobs) == 1
    assert not any(j.kind == "message.send" for j in jobs)
    assert ctx.session.scalar(select(ContactPoint)).verification == "unverified"
