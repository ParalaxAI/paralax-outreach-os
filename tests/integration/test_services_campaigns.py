from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.db.events import record_event, transition_lead
from paralax.db.models import (
    Approval,
    Campaign,
    CampaignCompany,
    Company,
    Event,
    Job,
    Lead,
    Message,
    NumberAllowlist,
    Person,
)
from paralax.services.campaigns import (
    ApprovalAlreadyDecided,
    StaleApproval,
    brief_hash,
    create_campaign,
    decide_approval,
    lead_timeline,
    submit_brief,
)
from paralax.web.auth import create_user
from tests.web.fakes import install_fakes

GOOD = {
    "direction": "Dealers lose leads because WhatsApp enquiries wait hours for a reply",
    "offer": "WhatsApp lead-handling system: first reply in under 2 minutes, 24 hours a day",
    "offer_price_hint": "from AED 2,000 / month",
    "geography": "UAE",
    "goal_number": "10",
    "goal_metric": "meetings booked",
    "goal_date": "2026-12-15",
    "limits": {
        "budget": "500",
        "channels": ["email"],
        "languages": ["en"],
        "do_not_target": "Acme\n\nfoo.ae",
    },
}


@pytest.fixture
def fakes(monkeypatch):
    return install_fakes(monkeypatch)


@pytest.fixture
def user(session):
    return create_user(session, "Ada", "ada@paralax.test", "password-123", role="admin")


@pytest.fixture
def campaign(session, user, clock):
    return create_campaign(session, name="Dealers UAE", owner_user_id=user.id, clock=clock)


def _events(session, type_):  # type: ignore[no-untyped-def]
    return session.scalars(select(Event).where(Event.type == type_)).all()


def test_create_campaign_defaults(session, campaign) -> None:
    assert campaign.status == "draft"
    assert campaign.timezone == "Asia/Dubai"
    assert campaign.target_countries == ["AE"]
    assert len(_events(session, "campaign.created")) == 1


def test_invalid_brief_is_returned(session, campaign, user, clock) -> None:
    brief = submit_brief(
        session,
        campaign,
        **{**GOOD, "direction": "Car dealers", "goal_date": ""},
        user_id=user.id,
        clock=clock,
    )
    assert campaign.status == "brief_returned"
    assert brief.validation["ok"] is False
    assert len(brief.validation["reasons"]) >= 2
    assert session.scalars(select(Approval)).all() == []
    ev = _events(session, "brief.returned")
    assert len(ev) == 1 and ev[0].payload["reasons"] == brief.validation["reasons"]


def test_valid_brief_creates_pending_approval(session, campaign, user, clock) -> None:
    brief = submit_brief(session, campaign, **GOOD, user_id=user.id, clock=clock)
    assert brief.version == 1
    assert brief.goal_number == 10.0
    assert brief.limits == {
        "budget": 500.0,
        "channels_allowed": ["email"],
        "languages": ["en"],
        "do_not_target": ["Acme", "foo.ae"],
    }
    assert brief.content_hash == brief_hash(brief) and len(brief.content_hash) == 64
    assert campaign.status == "brief_pending"
    approval = session.scalars(select(Approval)).one()
    assert (approval.kind, approval.status, approval.subject_id) == ("brief", "pending", brief.id)
    assert approval.snapshot_hash == brief.content_hash
    assert approval.snapshot["direction"] == GOOD["direction"]
    assert len(_events(session, "brief.submitted")) == 1


def test_new_version_supersedes_pending(session, campaign, user, clock) -> None:
    b1 = submit_brief(session, campaign, **GOOD, user_id=user.id, clock=clock)
    b2 = submit_brief(session, campaign, **{**GOOD, "goal_number": "12"}, user_id=user.id, clock=clock)
    assert (b1.version, b2.version) == (1, 2)
    assert b1.content_hash != b2.content_hash
    statuses = {a.subject_id: a.status for a in session.scalars(select(Approval)).all()}
    assert statuses == {b1.id: "superseded", b2.id: "pending"}


def test_approve_activates_builds_allowlist_and_enqueues_once(session, campaign, user, clock, fakes) -> None:
    brief = submit_brief(session, campaign, **GOOD, user_id=user.id, clock=clock)
    approval = session.scalars(select(Approval)).one()
    decide_approval(session, approval.id, user=user, decision="approved", notes="good", clock=clock)
    assert approval.status == "approved" and approval.decided_by == user.id
    assert campaign.status == "active" and campaign.approved_brief_id == brief.id
    assert brief.approved_at == clock.now()
    rows = session.scalars(select(NumberAllowlist).where(NumberAllowlist.campaign_id == campaign.id)).all()
    assert sorted((r.value, r.unit) for r in rows) == [(2.0, "minutes"), (24.0, "hours")]
    assert all(r.brief_id == brief.id for r in rows)

    # approving again is a no-op: no second enqueue, no second event
    decide_approval(session, approval.id, user=user, decision="approved", clock=clock)
    assert len(fakes.enqueued) == 1
    assert fakes.enqueued[0] == {
        "kind": "research.start",
        "idempotency_key": f"research.start:{brief.id}",
        "campaign_id": campaign.id,
    }
    assert len(session.scalars(select(Job)).all()) == 1
    assert len(_events(session, "approval.decided")) == 1
    with pytest.raises(ApprovalAlreadyDecided):
        decide_approval(session, approval.id, user=user, decision="rejected", clock=clock)


def test_reapproval_replaces_allowlist(session, campaign, user, clock, fakes) -> None:
    submit_brief(session, campaign, **GOOD, user_id=user.id, clock=clock)
    decide_approval(
        session, session.scalars(select(Approval)).one().id, user=user, decision="approved", clock=clock
    )
    b2 = submit_brief(session, campaign, **{**GOOD, "goal_number": "20"}, user_id=user.id, clock=clock)
    fakes.allow_items = fakes.allow_items[:1]
    pending = session.scalars(select(Approval).where(Approval.status == "pending")).one()
    decide_approval(session, pending.id, user=user, decision="approved", clock=clock)
    rows = session.scalars(select(NumberAllowlist)).all()
    assert [(r.brief_id, r.value) for r in rows] == [(b2.id, 2.0)]
    assert len(fakes.enqueued) == 2


def test_stale_snapshot_refuses_approval(session, campaign, user, clock, fakes) -> None:
    brief = submit_brief(session, campaign, **GOOD, user_id=user.id, clock=clock)
    approval = session.scalars(select(Approval)).one()
    brief.offer = "Something else entirely, now with 99% fewer lost leads"
    session.flush()
    with pytest.raises(StaleApproval):
        decide_approval(session, approval.id, user=user, decision="approved", clock=clock)
    assert approval.status == "pending"
    assert campaign.status == "brief_pending"
    assert fakes.enqueued == []


def test_unknown_subject_type_fails_closed(session, user, clock) -> None:
    a = Approval(kind="target_list", subject_type="target_list", subject_id="x", snapshot_hash="abc")
    session.add(a)
    session.flush()
    with pytest.raises(StaleApproval):
        decide_approval(session, a.id, user=user, decision="approved", clock=clock)
    decide_approval(session, a.id, user=user, decision="rejected", clock=clock)
    assert a.status == "rejected"


@pytest.mark.parametrize("decision", ["rejected", "changes_requested"])
def test_reject_returns_brief(session, campaign, user, clock, fakes, decision) -> None:
    submit_brief(session, campaign, **GOOD, user_id=user.id, clock=clock)
    approval = session.scalars(select(Approval)).one()
    decide_approval(session, approval.id, user=user, decision=decision, notes="tighten it", clock=clock)
    assert approval.status == decision and approval.notes == "tighten it"
    assert campaign.status == "brief_returned"
    assert fakes.enqueued == []
    ev = _events(session, "approval.decided")[0]
    assert ev.payload["decision"] == decision and ev.actor_id == user.id


def test_lead_timeline_orders_lead_message_and_company_events(session, clock) -> None:
    camp = Campaign(name="t")
    comp = Company(name="Acme Motors", country="AE")
    session.add_all([camp, comp])
    session.flush()
    cc = CampaignCompany(campaign_id=camp.id, company_id=comp.id)
    person = Person(company_id=comp.id, full_name="Feras")
    session.add_all([cc, person])
    session.flush()
    lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id)
    other_lead_person = Person(company_id=comp.id, full_name="Other")
    session.add_all([lead, other_lead_person])
    session.flush()
    msg = Message(lead_id=lead.id, channel="email", body="hi")
    session.add(msg)
    session.flush()

    def ev(entity_type, entity_id, type_):  # type: ignore[no-untyped-def]
        record_event(
            session,
            entity_type=entity_type,
            entity_id=entity_id,
            type=type_,
            actor_type="system",
            campaign_id=camp.id,
            clock=clock,
        )
        clock.advance(minutes=5)

    ev("company", comp.id, "company.mapped")
    ev("campaign_company", cc.id, "company.qualified")
    transition_lead(session, lead, "contacted", actor_type="agent", actor_id="channel_operator", clock=clock)
    clock.advance(minutes=5)
    ev("message", msg.id, "message.sent")
    ev("lead", "some-other-lead", "lead.state_changed")  # not ours
    session.flush()

    items = lead_timeline(session, lead.id)
    assert [i.type for i in items] == [
        "company.mapped",
        "company.qualified",
        "lead.state_changed",
        "message.sent",
    ]
    assert [i.at for i in items] == sorted(i.at for i in items)
    assert items[2].summary == "new → contacted"
    assert lead_timeline(session, "missing") == []
