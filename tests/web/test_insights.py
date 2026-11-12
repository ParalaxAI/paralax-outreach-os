"""Analytics (leads discovered to conversion) and Workflow (how Paralax works, with live counts)."""

from __future__ import annotations

from datetime import timedelta

from paralax.db.models import (
    Approval,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Lead,
    Message,
    Person,
)
from paralax.services import analytics, office, workflow


def _world(factory, clock) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """Campaign A: 3 companies (2 qualified, both approved); 4 people: one never reached, one reached with no
    reply, one replied, one replied and booked a meeting. Campaign B: 1 company, nothing else."""
    now = clock.now()
    with factory() as s:
        a, b = Campaign(name="Dealers A"), Campaign(name="Clinics B")
        s.add_all([a, b])
        s.flush()
        cos = [Company(name=f"Co {i}", country="AE") for i in range(4)]
        s.add_all(cos)
        s.flush()
        ccs = [
            CampaignCompany(campaign_id=a.id, company_id=cos[0].id, priority=1, in_approved_target_list=True),
            CampaignCompany(campaign_id=a.id, company_id=cos[1].id, priority=2, in_approved_target_list=True),
            CampaignCompany(campaign_id=a.id, company_id=cos[2].id, priority=3),
            CampaignCompany(campaign_id=b.id, company_id=cos[3].id),
        ]
        s.add_all(ccs)
        s.flush()
        people = [Person(company_id=cos[i % 2].id, full_name=f"P{i}") for i in range(4)]
        s.add_all(people)
        s.flush()
        states = ["new", "contacted", "replied", "meeting_booked"]
        leads = [
            Lead(campaign_id=a.id, person_id=people[i].id, campaign_company_id=ccs[i % 2].id, state=states[i])
            for i in range(4)
        ]
        s.add_all(leads)
        s.flush()
        for i in (1, 2, 3):  # verified contacts for the three we reached
            s.add(
                ContactPoint(
                    person_id=people[i].id,
                    channel="whatsapp",
                    value_normalized=f"+97150000000{i}",
                    verification="verified",
                )
            )
            s.add(
                Message(
                    lead_id=leads[i].id,
                    channel="whatsapp" if i != 3 else "email",
                    direction="out",
                    status="delivered",
                    is_first_touch=True,
                    sent_at=now - timedelta(days=1),
                )
            )
        for i in (2, 3):
            s.add(Message(lead_id=leads[i].id, channel="whatsapp", direction="in", received_at=now))
        # a draft that never went out does not count as reached
        s.add(Message(lead_id=leads[0].id, channel="whatsapp", direction="out", status="draft"))
        s.add(Approval(kind="target_list", subject_type="campaign", subject_id=a.id, status="pending"))
        s.commit()
        return {"a": a.id, "b": b.id}


def test_summary_counts_both_funnels(factory, clock) -> None:
    ids = _world(factory, clock)
    with factory() as s:
        allc = analytics.summary(s)
        a = analytics.summary(s, ids["a"])
    people = {st["key"]: st["n"] for st in allc["people"]}
    assert people == {
        "found": 4,
        "reachable": 3,
        "reached": 3,
        "replied": 2,
        "interested": 1,
        "meeting": 1,
        "won": 0,
    }
    companies = {st["key"]: st["n"] for st in allc["companies"]}
    assert companies == {
        "discovered": 4,
        "qualified": 2,
        "approved": 2,
        "reached": 2,
        "replied": 2,
        "meeting": 1,
    }
    h = allc["headline"]
    assert h["reply_rate"] == round(2 / 3, 4) and h["meeting_rate"] == round(1 / 3, 4)
    assert {st["key"]: st["n"] for st in a["companies"]}["discovered"] == 3  # the filter works
    reached = next(st for st in allc["people"] if st["key"] == "reached")
    assert reached["of_prev"] == 1.0 and reached["of_first"] == 0.75


def test_analytics_page(member_client, factory, clock) -> None:
    ids = _world(factory, clock)
    page = member_client.get("/analytics").text
    assert "From leads discovered to conversion" in page
    assert "67%" in page  # reply rate 2 of 3
    assert "Dealers A" in page and "Clinics B" in page  # the per-campaign table
    assert "WhatsApp" in page and "Email" in page  # by channel
    assert "<svg" in page and "style=" not in page.split("<main", 1)[1]  # CSP: no inline styles
    one = member_client.get(f"/analytics?campaign={ids['b']}").text
    assert "Each campaign" not in one and "Nobody has been reached out to" in one


def test_analytics_page_empty(member_client) -> None:
    page = member_client.get("/analytics").text
    assert "No first messages sent yet." in page and "–" in page


def test_weeks_put_this_weeks_sends_in_the_last_bucket(factory, clock) -> None:
    _world(factory, clock)
    with factory() as s:
        data = analytics.page(s, clock.now(), tz="Asia/Kolkata")
    weeks = data["weeks"]
    assert len(weeks) == 8 and weeks[-1]["current"]
    # sends were 1 day before Monday 9 Nov (so Sunday 8 Nov, the previous week); replies on Monday
    assert weeks[-2]["reached"] == 3 and weeks[-1]["reached"] == 0 and weeks[-1]["replied"] == 2


def test_office_wall_screen_matches_analytics(factory, clock) -> None:
    _world(factory, clock)
    with factory() as s:
        funnel = {r["key"]: r["n"] for r in office.office_counters(s)["funnel"]}
        people = {st["key"]: st["n"] for st in analytics.summary(s)["people"]}
    assert funnel["reached"] == people["reached"] == 3
    assert funnel["replied"] == people["replied"] and funnel["meeting"] == people["meeting"]


def test_workflow_page(member_client, factory, clock) -> None:
    _world(factory, clock)
    with factory() as s:
        data = workflow.workflow(s, clock.now())
    steps = data["steps"]
    assert [st["title"] for st in steps][:3] == ["Write the brief", "Plan the research", "Find the companies"]
    target = next(st for st in steps if st["title"] == "Approve the target list")
    assert target["you"] and target["waiting"] == 1 and target["count"] == 2
    send = next(st for st in steps if st["agent"] == "channel_operator")
    assert send["count"] == 3 and send["first_name"] == office.FIRST_NAMES["channel_operator"]
    page = member_client.get("/workflow").text
    assert "How Paralax works" in page and "1 waiting for you" in page
    assert 'href="/?agent=copywriter"' in page and "Always on, whatever the step" in page


def test_nav_links(member_client) -> None:
    page = member_client.get("/").text
    assert 'href="/workflow"' in page and 'href="/analytics"' in page
    assert 'id="office-zoom"' not in page  # the office does not move
