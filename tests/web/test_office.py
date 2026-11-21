"""The Home office: agents as employees grouped into teams, live desk status, the half-page employee panel."""

from __future__ import annotations

import json
import re
from datetime import timedelta

from paralax.db.models import Approval, Decision, Event, HumanTask, Job
from paralax.services import agent_catalog, office


def _job(s, clock, kind, status, key, **kw):  # type: ignore[no-untyped-def]
    s.add(
        Job(kind=kind, status=status, idempotency_key=key, run_after=kw.pop("run_after", clock.now()), **kw)
    )


def _desks(client) -> dict[str, dict]:  # type: ignore[no-untyped-def]
    r = client.get("/office/state.json")
    assert r.status_code == 200
    return {d["name"]: d for d in r.json()["desks"]}


# ------------------------------------------------------------------------------------------ structure


def test_every_agent_sits_in_exactly_one_team_with_a_unique_name() -> None:
    assert sorted(office.ALL_AGENTS) == sorted(agent_catalog.ORDER)
    assert len(office.ALL_AGENTS) == len(set(office.ALL_AGENTS)) == 12
    assert [t.key for t in office.TEAMS] == ["manager", "leadgen", "outreach"]
    assert office.TEAMS[0].agents == ("analyst",)
    assert set(office.FIRST_NAMES) == set(office.WORK_WORDS) == set(office.ALL_AGENTS)
    assert len(set(office.FIRST_NAMES.values())) == 12


def test_work_is_attributed_to_the_right_desk() -> None:
    assert office.desk_for_job("agent.qualifier") == "qualifier"
    assert office.desk_for_job("agent.unknown_thing") is None
    assert office.desk_for_job("message.send") == "channel_operator"
    assert office.desk_for_job("inbox.poll") == "conversation_manager"
    assert office.desk_for_job("pipeline.research_check") == "analyst"
    assert office.desk_for_job("pipeline.draft_first_touches") == "channel_strategist"
    assert office.desk_for_job("retention.run") is None
    assert office.desk_for_actor("copywriter") == "copywriter"
    assert office.desk_for_actor("stub:copywriter") == "copywriter"
    assert office.desk_for_actor("stub:research") == "proxy_researcher"
    assert office.desk_for_actor("outbox") == "channel_operator"
    assert office.desk_for_actor("cli") is None


# ------------------------------------------------------------------------------------------ the page


def test_home_is_the_office_with_every_employee_and_the_control_desk(admin_client) -> None:
    page = admin_client.get("/").text
    assert "The office" in page
    assert len(re.findall(r'<li class="desk status-idle" data-agent="', page)) == 12
    for team in ("Manager", "Lead generation", "Outreach"):
        assert f">{team}</h2>" in page
    assert 'src="/static/office/office.js"' in page and 'type="module"' in page
    data = re.search(r'<script type="application/json" id="office-data">(.*?)</script>', page, re.S)
    assert data and len(json.loads(data.group(1))["desks"]) == 12
    # today's Home content lives in the Control desk, on Home (GO LIVE stays on Home)
    assert 'id="control-desk"' in page and 'id="system-health"' in page and 'id="go-live"' in page
    assert 'id="office-panel"' in page and 'id="office-panel" aria-labelledby="op-title" hidden' in page


def test_office_needs_login(client) -> None:
    assert client.get("/office/state.json", follow_redirects=False).status_code == 303
    assert client.get("/office/agent/qualifier", follow_redirects=False).status_code == 303


# ------------------------------------------------------------------------------------------ status


def test_desk_status_follows_jobs_approvals_and_tasks(member_client, factory, clock) -> None:
    now = clock.now()
    with factory() as s:
        _job(s, clock, "agent.qualifier", "running", "q1")
        _job(s, clock, "agent.qualifier", "queued", "q2")
        _job(s, clock, "agent.copywriter", "queued", "c-later", run_after=now + timedelta(hours=2))  # not due
        _job(s, clock, "agent.contact_finder", "dead", "cf1", finished_at=now - timedelta(hours=3))
        _job(s, clock, "agent.buyer_mapper", "dead", "bm-old", finished_at=now - timedelta(days=2))
        _job(s, clock, "message.send", "running", "send1")
        s.add(Approval(kind="target_list", subject_type="campaign", subject_id="c1", status="pending"))
        ap = Approval(kind="decision", subject_type="decision", subject_id="d1", status="pending")
        s.add(ap)
        s.flush()
        s.add(
            Decision(
                agent="channel_strategist",
                scope_type="campaign",
                default_key="channel.order",
                default_value=["whatsapp"],
                proposed_value=["email", "whatsapp"],
                approval_id=ap.id,
                status="pending",
            )
        )
        s.add(HumanTask(kind="escalation_reply", reason="price question", status="open"))
        s.commit()

    r = member_client.get("/office/state.json")
    assert r.headers["cache-control"] == "no-store"
    state = r.json()
    desks = {d["name"]: d for d in state["desks"]}
    assert desks["qualifier"]["status"] == "working"
    assert "1 in progress" in desks["qualifier"]["now"] and "1 lined up" in desks["qualifier"]["now"]
    assert desks["copywriter"]["status"] == "idle"  # its only job is not due yet
    assert desks["contact_finder"]["status"] == "problem"
    assert desks["buyer_mapper"]["status"] == "idle"  # an old failure does not keep the desk red
    assert desks["channel_operator"]["status"] == "working" and desks["channel_operator"]["rules_only"]
    assert desks["qualifier"]["rules_only"] is False

    rb = desks["report_builder"]
    assert rb["status"] == "waiting"
    assert rb["bubble"] == {
        "text": "Approve the target list",
        "action": "Review",
        "href": "/approvals?kind=target_list",
    }
    cs = desks["channel_strategist"]
    assert (
        cs["status"] == "waiting"
        and cs["bubble"]["action"] == "Decide"
        and "channel order" not in cs["bubble"]
    )
    assert "order" in cs["bubble"]["text"] and cs["bubble"]["href"] == "/approvals?kind=decision"
    cm = desks["conversation_manager"]
    assert cm["status"] == "waiting" and cm["bubble"]["href"] == "/inbox"

    assert state["summary"] == {"working": 2, "waiting": 3, "problem": 1, "idle": 6}
    assert state["office"]["approvals_waiting"] == 2 and state["office"]["replies_to_take_over"] == 1


def test_everyone_idle_on_an_empty_database(member_client) -> None:
    desks = _desks(member_client)
    assert {d["status"] for d in desks.values()} == {"idle"}
    assert all(d["bubble"] is None for d in desks.values())
    assert desks["analyst"]["team"] == "manager" and desks["copywriter"]["team"] == "outreach"


# ------------------------------------------------------------------------------------------ the panel


def test_employee_panel_fragment(member_client, factory, clock) -> None:
    now = clock.now()
    with factory() as s:
        _job(s, clock, "agent.qualifier", "succeeded", "q-done", finished_at=now - timedelta(hours=1))
        _job(
            s,
            clock,
            "agent.qualifier",
            "failed",
            "q-fail",
            finished_at=now - timedelta(hours=2),
            last_error="Traceback...\nTransient: model timed out",
        )
        s.add(
            Event(
                occurred_at=now,
                entity_type="campaign_company",
                entity_id="cc1",
                type="qualifier.scored",
                actor_type="agent",
                actor_id="qualifier",
            )
        )
        s.commit()
    r = member_client.get("/office/agent/qualifier")
    assert r.status_code == 200
    html = r.text
    assert "<html" not in html and 'aria-label="Main"' not in html  # a fragment, not a page
    assert "Hana" in html and "Qualifier" in html and "Lead generation team" in html
    assert "Needs a look" in html  # a failure in the last 24 h
    assert "Transient: model timed out" in html and "Traceback" not in html  # last error line only
    assert "qualifier: scored" in html  # its own activity
    assert "Scoring companies" in html  # plain words for its jobs
    assert "/agents/qualifier/playbook?file=" in html
    assert member_client.get("/office/agent/nobody").status_code == 404


def test_home_link_opens_the_panel_server_side(member_client) -> None:
    page = member_client.get("/?agent=copywriter").text
    assert 'class="office-page has-panel"' in page
    assert 'id="office-panel" aria-labelledby="op-title">' in page
    assert "Elias" in page and "Outreach team" in page
    unknown = member_client.get("/?agent=nobody")
    assert unknown.status_code == 200 and "has-panel" not in unknown.text


def test_rules_only_desk_is_labelled(member_client) -> None:
    html = member_client.get("/office/agent/channel_operator").text
    assert "rules only, no AI yet" in html


# ------------------------------------------------------------------------------------------ lightweight


def test_static_files_are_gzipped_but_pages_are_not(member_client) -> None:
    r = member_client.get(
        "/static/vendor/three-0.170.0/three.module.min.js", headers={"Accept-Encoding": "gzip"}
    )
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert r.text.startswith("/**") and 'const t="170"' in r.text[:400]
    page = member_client.get("/", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in page.headers  # pages carry CSRF tokens (BREACH)


def test_changed_static_files_are_rechecked_but_vendored_libraries_are_cached(member_client) -> None:
    # no Cache-Control let browsers keep running old office code after an update (21 Nov)
    own = member_client.get("/static/office/office.js")
    assert own.status_code == 200 and own.headers["cache-control"] == "no-cache"
    vendored = member_client.get("/static/vendor/three-0.170.0/three.module.min.js")
    assert "immutable" in vendored.headers["cache-control"]
    again = member_client.get("/static/office/office.js", headers={"If-None-Match": own.headers["etag"]})
    assert again.status_code == 304


def test_panel_test_gauge_counts_the_cases_a_pass_still_needs() -> None:
    from paralax.services.office import _test_gauge

    gauge = _test_gauge(
        "copywriter", {"cases": 46, "cases_passed": 30, "pass_rate": 30 / 46, "hard_pass_rate": 0.73}
    )
    assert gauge is not None
    cases, hard = gauge["bars"]
    assert cases["figure"] == "30 of 46" and cases["short"] == 12 and not cases["ok"]
    assert cases["line_step"] == 90  # the 90% pass line (owner rule, 11 Nov)
    assert hard["line"] == 1.0 and hard["line_step"] == 100 and not hard["ok"]
    exact = _test_gauge(
        "copywriter", {"cases": 10, "cases_passed": 9, "pass_rate": 0.9, "hard_pass_rate": 1.0}
    )
    assert exact is not None and all(b["ok"] for b in exact["bars"])  # 9 of 10 clears 90%, no float slip
    assert _test_gauge("copywriter", None) is None
