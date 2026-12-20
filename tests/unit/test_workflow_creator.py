from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from paralax.adapters.capabilities.web_fetch import Page
from paralax.db.models import Approval, Campaign, Job, SiteSnapshot, WorkflowBudget
from paralax.orchestrator.errors import Permanent
from paralax.services.campaign_creator import generate_creation, save_draft, start_creation, submit_creation
from paralax.services.site_snapshots import canonical_url, snapshot_site
from paralax.services.workflow_budget import reserve, settle
from paralax.services.workflow_results import campaign_outcomes
from paralax.web.auth import create_user


def owner(session):
    user = create_user(session, "Owner", "owner@example.test", "test-password-123", role="admin")
    session.flush()
    return user


def make_draft(session, clock):
    user = owner(session)
    row = start_creation(
        session,
        user=user,
        inputs={
            "mode": "manual",
            "business": "An inquiry assistant",
            "customer": "Clinic managers",
            "geography": "UAE",
        },
        clock=clock,
    )
    generate_creation(session, row, clock=clock)
    draft = {
        **row.draft,
        "name": "Inquiry assistant",
        "segments": [
            {
                **row.draft["segments"][0],
                "problem": "Clinic managers lose leads when manual follow-up is delayed",
            }
        ],
    }
    save_draft(session, row, revision=row.revision, draft=draft)
    return user, row


def test_submission_preserves_gate_one_and_is_idempotent(session, clock):
    user, row = make_draft(session, clock)
    args = dict(
        user=user,
        revision=row.revision,
        selected=[0],
        goal_number="10",
        goal_metric="meetings",
        goal_date="2027-01-01",
        channel="email",
        budget="25",
        sender_name="Owner",
        clock=clock,
    )
    ids = submit_creation(session, row, **args)
    assert submit_creation(session, row, **args) == ids
    assert session.scalar(select(func.count()).select_from(Campaign)) == 1
    assert session.get(Campaign, ids[0]).status == "brief_pending"
    assert session.scalar(select(Approval).where(Approval.campaign_id == ids[0])).status == "pending"
    assert not session.scalar(select(Job).where(Job.kind == "research.start"))


def test_stale_and_invalid_drafts_cannot_create_campaign(session, clock):
    user, row = make_draft(session, clock)
    with pytest.raises(ValueError, match="changed"):
        save_draft(session, row, revision=row.revision - 1, draft=row.draft)
    with pytest.raises(ValueError):
        submit_creation(
            session,
            row,
            user=user,
            revision=row.revision,
            selected=[0],
            goal_number="",
            goal_date="",
            goal_metric="meetings",
            channel="email",
            budget="0",
            sender_name="Owner",
            clock=clock,
        )
    assert session.scalar(select(func.count()).select_from(Campaign)) == 0


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://169.254.169.254/",
        "ftp://example.com",
        "http://user:password@example.com",
        "http://example.com:8000",
    ],
)
def test_creator_rejects_private_or_credential_urls(url):
    with pytest.raises(ValueError):
        canonical_url(url)


def test_snapshots_reuse_fresh_and_record_challenge_without_more_pages(session, clock):
    class Fetcher:
        calls = 0

        def fetch(self, url):
            self.calls += 1
            return Page(url=url, final_url=url, status=200, text="We sell supplies", fetched_at=clock.now())

    fetcher = Fetcher()
    first = snapshot_site(session, "example.com", clock=clock, fetcher=fetcher)
    second = snapshot_site(session, "example.com", clock=clock, fetcher=fetcher)
    assert first[0].id == second[0].id
    assert fetcher.calls == 1
    first[0].expires_at = clock.now() - timedelta(seconds=1)
    snapshot_site(session, "example.com", clock=clock, fetcher=fetcher)
    assert fetcher.calls == 2
    assert session.scalar(select(func.count()).select_from(SiteSnapshot)) == 2


def test_budget_reserves_all_scopes_atomically_and_settles_once(session):
    session.add_all(
        [
            WorkflowBudget(scope="campaign:x", limit_usd=Decimal("1")),
            WorkflowBudget(scope="month", limit_usd=Decimal("0.2")),
        ]
    )
    session.flush()
    with pytest.raises(Permanent):
        reserve(session, request_key="too-big", scopes=["campaign:x", "month"], ceiling="0.3")
    session.expire_all()
    assert session.get(WorkflowBudget, "campaign:x").committed_usd == 0
    row = reserve(session, request_key="one", scopes=["campaign:x", "month"], ceiling="0.1")
    assert reserve(session, request_key="one", scopes=["campaign:x", "month"], ceiling="0.1").id == row.id
    settle(session, row, "0.05")
    settle(session, row, "0.05")
    session.expire_all()
    assert session.get(WorkflowBudget, "month").committed_usd == Decimal("0.05")


def test_empty_outcomes_are_unknown_not_zero_cost_per_reply(session, clock):
    result = campaign_outcomes(session, "no-campaign", clock=clock)
    assert result["cost_per_interested"] is None
    assert result["meetings_per_100"] is None
