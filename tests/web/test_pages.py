from __future__ import annotations

import html
from datetime import timedelta

from sqlalchemy import select

from paralax.db.events import record_event, transition_lead
from paralax.db.models import (
    Alert,
    Campaign,
    CampaignCompany,
    Company,
    Event,
    Heartbeat,
    Job,
    KillSwitch,
    Lead,
    Person,
    Suppression,
)
from tests.web.helpers import post


def _lead(factory, clock) -> str:  # type: ignore[no-untyped-def]
    with factory() as s:
        camp = Campaign(name="Dealers UAE")
        comp = Company(name="شركة النجمة للسيارات", country="AE")
        s.add_all([camp, comp])
        s.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=comp.id)
        person = Person(company_id=comp.id, full_name="Feras Haddad", title="GM")
        s.add_all([cc, person])
        s.flush()
        lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id)
        s.add(lead)
        s.flush()
        record_event(
            s,
            entity_type="company",
            entity_id=comp.id,
            type="company.mapped",
            actor_type="agent",
            actor_id="market_mapper",
            clock=clock,
        )
        clock.advance(minutes=4)
        transition_lead(s, lead, "contacted", actor_type="agent", actor_id="channel_operator", clock=clock)
        clock.advance(minutes=30)
        transition_lead(
            s,
            lead,
            "replied",
            actor_type="agent",
            actor_id="conversation_manager",
            reason="asked for price",
            clock=clock,
        )
        s.commit()
        return lead.id


def test_leads_list_and_timeline_in_order(member_client, factory, clock) -> None:
    lead_id = _lead(factory, clock)
    page = member_client.get("/leads")
    assert page.status_code == 200 and "Feras Haddad" in page.text
    assert 'dir="auto"' in page.text
    assert "Feras Haddad" in member_client.get("/leads?state=replied").text
    assert "Feras Haddad" not in member_client.get("/leads?state=won").text

    text = html.unescape(member_client.get(f"/leads/{lead_id}").text)
    i_mapped = text.index("Company mapped")  # an unknown event type, in plain words
    i_contacted = text.index("Status changed from new to contacted")
    i_replied = text.index("Status changed from contacted to replied (asked for price)")
    assert i_mapped < i_contacted < i_replied
    # 08:00 UTC + 4 min = 12:04 Dubai
    assert "12:04 (Dubai)" in text
    assert "شركة النجمة للسيارات" in text
    assert member_client.get("/leads/nope").status_code == 404


def test_admin_can_record_a_lead_outcome_with_audit_events(admin_client, factory, clock) -> None:
    lead_id = _lead(factory, clock)
    with factory() as s:
        lead = s.get(Lead, lead_id)
        assert lead is not None
        transition_lead(
            s,
            lead,
            "meeting_booked",
            actor_type="user",
            actor_id="owner-test",
            clock=clock,
        )
        s.commit()
    page = admin_client.get(f"/leads/{lead_id}").text
    assert "Record an outcome" in page
    r = post(
        admin_client,
        f"/leads/{lead_id}/outcome",
        {"outcome": "proposal_sent", "note": "Shared after the meeting."},
        page=f"/leads/{lead_id}",
    )
    assert r.status_code == 303
    with factory() as s:
        lead = s.get(Lead, lead_id)
        assert lead.state == "proposal_sent"
        events = list(s.scalars(select(Event).where(Event.entity_id == lead_id).order_by(Event.occurred_at)))
        assert [e.type for e in events[-2:]] == ["lead.state_changed", "proposal.sent"]
        assert events[-1].payload["note"] == "Shared after the meeting."


def test_member_cannot_record_a_lead_outcome(member_client, factory, clock) -> None:
    lead_id = _lead(factory, clock)
    assert "Record an outcome" not in member_client.get(f"/leads/{lead_id}").text
    r = post(
        member_client,
        f"/leads/{lead_id}/outcome",
        {"outcome": "proposal_sent"},
        page=f"/leads/{lead_id}",
    )
    assert r.status_code == 403


def test_outcome_control_refuses_a_step_that_does_not_match_the_lead_state(
    admin_client, factory, clock
) -> None:
    lead_id = _lead(factory, clock)
    page = admin_client.get(f"/leads/{lead_id}").text
    assert "Deal lost" in page and "Deal won" not in page
    r = post(
        admin_client,
        f"/leads/{lead_id}/outcome",
        {"outcome": "deal_won"},
        page=f"/leads/{lead_id}",
    )
    assert r.status_code == 303
    with factory() as s:
        lead = s.get(Lead, lead_id)
        assert lead is not None and lead.state == "replied"
        assert not s.scalars(select(Event).where(Event.type == "deal.won")).all()


def _all_routes(routes):  # type: ignore[no-untyped-def]
    """Flatten app routes (FastAPI may wrap included routers)."""
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from _all_routes(inner.routes)
        elif getattr(r, "path", None):
            yield r.path, set(getattr(r, "methods", None) or set())


def test_suppression_add_and_no_delete_route(member_client, factory, app) -> None:
    r = post(
        member_client,
        "/suppression",
        {"type": "email", "value": "ceo@acme.ae", "reason": "opt_out"},
        page="/suppression",
    )
    assert r.status_code == 303
    page = member_client.get("/suppression").text
    assert "ceo@acme.ae" in page and "opt out" in page  # the reason in plain words
    with factory() as s:
        sup = s.scalars(select(Suppression)).one()
        assert (sup.type, sup.reason, sup.source) == ("email", "opt_out", "dashboard")

    # bad type is refused
    post(member_client, "/suppression", {"type": "fax", "value": "1"}, page="/suppression")
    with factory() as s:
        assert len(s.scalars(select(Suppression)).all()) == 1

    # there is no way to remove an entry: every route touching suppression is GET/POST on /suppression
    found = [(path, methods) for path, methods in _all_routes(app.routes) if "suppress" in path]
    assert found, "suppression routes not found"
    for path, methods in found:
        assert path == "/suppression", path
        assert methods <= {"GET", "POST", "HEAD"}, (path, methods)
    assert member_client.delete("/suppression").status_code in (403, 405)
    r = post(member_client, f"/suppression/{sup.id}/delete", page="/suppression")
    assert r.status_code == 404


def test_open_critical_alert_shows_in_banner(member_client, factory, clock) -> None:
    with factory() as s:
        s.add(
            Alert(
                severity="critical",
                kind="worker_down",
                dedupe_key="worker_down:w1",
                subject="Worker down: w1",
                last_seen_at=clock.now(),
            )
        )
        s.add(
            Alert(severity="info", kind="note", dedupe_key="n", subject="Just info", last_seen_at=clock.now())
        )
        s.commit()
    page = member_client.get("/campaigns").text
    assert "banner-critical" in page and "Worker down: w1" in page
    assert "Just info" not in page  # banner shows warning+ only


def test_alert_ack_and_resolve(member_client, factory, clock, users) -> None:
    with factory() as s:
        a = Alert(
            severity="warning", kind="x", dedupe_key="x", subject="Pool paused", last_seen_at=clock.now()
        )
        s.add(a)
        s.commit()
        aid = a.id
    assert "Pool paused" in member_client.get("/alerts").text
    assert post(member_client, f"/alerts/{aid}/ack", page="/alerts").status_code == 303
    with factory() as s:
        assert s.get(Alert, aid).acknowledged_by == users["member"].id
    assert post(member_client, f"/alerts/{aid}/resolve", page="/alerts").status_code == 303
    with factory() as s:
        assert s.get(Alert, aid).resolved_at is not None
    assert "banner-warning" not in member_client.get("/").text


def _two_heartbeats_and_jobs(factory, clock) -> None:
    with factory() as s:
        s.add(
            Heartbeat(
                process="worker:h:1",
                role="worker",
                version="0.1.0+abc",
                started_at=clock.now(),
                last_beat_at=clock.now() - timedelta(seconds=30),
            )
        )
        s.add(
            Heartbeat(
                process="scheduler:h:2",
                role="scheduler",
                version="0.1.0+abc",
                started_at=clock.now(),
                last_beat_at=clock.now() - timedelta(minutes=10),
            )
        )
        s.add(Job(kind="x", idempotency_key="k1", run_after=clock.now()))
        s.add(Job(kind="x", idempotency_key="k2", run_after=clock.now(), status="dead"))
        s.commit()


def test_health_strip_shows_heartbeats_and_queue(member_client, factory, clock) -> None:
    _two_heartbeats_and_jobs(factory, clock)
    page = member_client.get("/").text
    # simplified system health (owner, 5 Dec 2026): one plain line; versions and the queue only for admins
    assert "Scheduler not responding since" in page and "Worker not responding" not in page
    assert "1 job failed and need a look" in page
    assert "1 background process not responding" in page  # the one-line status on every page


def test_admin_sees_versions_and_queue_under_technical_details(admin_client, factory, clock) -> None:
    _two_heartbeats_and_jobs(factory, clock)
    page = admin_client.get("/").text
    assert "Technical details" in page and "0.1.0+abc" in page
    assert page.count("Not responding") == 1  # only the scheduler (10 min > 120 s)
    import re

    queue = {m[0]: int(m[1]) for m in re.findall(r'<td>([A-Za-z ]+)</td><td class="num">(\d+)</td>', page)}
    assert queue.get("Queued") == 1 and queue.get("Dead") == 1


def test_admin_engages_global_kill_switch(admin_client, factory, users) -> None:
    r = post(admin_client, "/kill-switch/global", {"action": "engage", "reason": "test stop"})
    assert r.status_code == 303
    with factory() as s:
        ks = s.scalars(select(KillSwitch).where(KillSwitch.scope == "global")).one()
        assert ks.engaged and ks.reason == "test stop" and ks.set_by == users["admin"].id
        assert s.scalars(select(Event).where(Event.type == "kill_switch.engaged")).one()
    assert "The emergency stop is on." in admin_client.get("/campaigns").text
    r = post(admin_client, "/kill-switch/global", {"action": "release"})
    with factory() as s:
        assert s.scalars(select(KillSwitch)).one().engaged is False
        assert s.scalars(select(Event).where(Event.type == "kill_switch.released")).one()


def test_member_cannot_engage_kill_switch(member_client, factory) -> None:
    page = member_client.get("/").text
    assert "Engage global kill switch" not in page
    r = post(member_client, "/kill-switch/global", {"action": "engage"})
    assert r.status_code == 403
    with factory() as s:
        assert s.scalars(select(KillSwitch)).all() == []


def test_every_page_renders(member_client, factory, clock) -> None:
    lead_id = _lead(factory, clock)
    for path in (
        "/",
        "/campaigns",
        "/approvals",
        "/leads",
        "/suppression",
        "/alerts",
        f"/leads/{lead_id}",
        "/static/app.css",
    ):
        assert member_client.get(path).status_code == 200, path
    assert member_client.get("/campaigns/nope").status_code == 404
