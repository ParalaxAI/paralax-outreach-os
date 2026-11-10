"""The brief's "How should we research?" field and the research-plan approval page (owner decision M1)."""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select
from starlette.datastructures import FormData

from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.proxy_researcher.planner import PlanContext, build_plan
from paralax.db.models import Approval, Brief, Job, ResearchPlan, User
from paralax.services.campaigns import brief_content, brief_hash, create_campaign, submit_brief
from paralax.services.research_plans import record_plan, start_plan
from paralax.web import forms
from tests.web.helpers import post

TODAY = date(2026, 11, 10)
GUIDANCE = (
    "Message each dealer on WhatsApp from their listing and check their Google reviews; don't phone them."
)


def _form(**over):
    base = {
        "direction": "Dealers lose leads because WhatsApp enquiries wait hours for a reply.",
        "offer": "A WhatsApp system that answers every enquiry in under 2 minutes.",
        "sender_name": "Sam Rivers",
        "sender_company": "Paralax AI",
        "goal_number_choice": "10",
        "goal_metric_choice": "Meetings booked",
        "goal_date": "2026-12-31",
        "channels": ["email"],
        "languages": ["en"],
    }
    base.update(over)
    pairs = [(k, item) for k, v in base.items() for item in (v if isinstance(v, list) else [v])]
    return FormData(pairs)


# ------------------------------------------------------------------------------------------- form + brief


def test_research_guidance_is_optional_and_length_checked() -> None:
    r = forms.check_brief(_form(), today=TODAY)
    assert r.ok, r.errors
    assert r.values["research_guidance"] == ""
    r = forms.check_brief(_form(research_guidance=f"  {GUIDANCE}  "), today=TODAY)
    assert r.ok and r.values["research_guidance"] == GUIDANCE
    r = forms.check_brief(_form(research_guidance="x" * 1501), today=TODAY)
    assert "research_guidance" in r.errors
    assert r.errors["research_guidance"].startswith("Keep the research instructions under 1500 characters")


def test_research_guidance_is_stored_and_part_of_the_brief_hash(session) -> None:
    camp = create_campaign(session, name="Dealers", owner_user_id=None)
    common = dict(
        direction="Dealers lose leads because WhatsApp enquiries wait hours for a reply.",
        offer="A WhatsApp system that answers every enquiry in under 2 minutes.",
        geography="Dubai",
        goal_number=10,
        goal_metric="meetings",
        goal_date=date(2026, 12, 31),
        limits={"channels_allowed": ["email"], "languages": ["en"]},
        sender_name="Sam",
        user_id=None,
    )
    b1 = submit_brief(session, camp, **common)
    b2 = submit_brief(session, camp, research_guidance=GUIDANCE, **common)
    assert b1.research_guidance == "" and "research_guidance" not in brief_content(b1)  # old hashes unchanged
    assert b2.research_guidance == GUIDANCE and brief_content(b2)["research_guidance"] == GUIDANCE
    assert b2.content_hash == brief_hash(b2) != b1.content_hash
    ap = session.scalars(select(Approval).where(Approval.subject_id == b2.id)).one()
    assert ap.snapshot["research_guidance"] == GUIDANCE
    b2.research_guidance = "something else"
    assert brief_hash(b2) != b2.content_hash  # an edit after submission makes the approval stale


def test_brief_form_has_the_field_with_a_hint_and_saves_it(admin_client, factory) -> None:
    with factory() as s:
        camp = create_campaign(s, name="Dealers", owner_user_id=None)
        s.commit()
        cid = camp.id
    page = admin_client.get(f"/campaigns/{cid}").text
    assert 'name="research_guidance"' in page and "How should we research?" in page
    assert "Example: message each dealer on WhatsApp" in page and "never record calls" in page
    data = {
        "direction": "Dealers lose leads because WhatsApp enquiries wait hours for a reply.",
        "offer": "A WhatsApp system that answers every enquiry in under 2 minutes.",
        "sender_name": "Sam Rivers",
        "goal_number_choice": "10",
        "goal_metric_choice": "Meetings booked",
        "goal_date": "2026-12-31",
        "channels": "email",
        "languages": "en",
        "research_guidance": GUIDANCE,
    }
    r = post(admin_client, f"/campaigns/{cid}/brief", data, page=f"/campaigns/{cid}")
    assert r.status_code == 303, r.text[:500]
    with factory() as s:
        brief = s.scalars(select(Brief).where(Brief.campaign_id == cid)).one()
        assert brief.research_guidance == GUIDANCE
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "How we should research" in page and "don&#39;t phone them" in page
    r = post(
        admin_client,
        f"/campaigns/{cid}/brief",
        {**data, "research_guidance": "y" * 1600},
        page=f"/campaigns/{cid}",
    )
    assert r.status_code == 422 and "Keep the research instructions under 1500 characters" in r.text


# ------------------------------------------------------------------------------------------- approvals page


def _pending_plan(factory, clock, guidance: str) -> tuple[str, str, str]:
    kb = KnowledgeBase.load("proxy_researcher")
    with factory() as s:
        camp = create_campaign(s, name="UAE dealers", owner_user_id=None)
        camp.approved_brief_id = None
        row = start_plan(s, camp.id, clock=clock)
        pc = PlanContext(
            campaign_id=camp.id,
            industry="used-car dealers",
            industry_key="used_car_dealers",
            direction="Dealers lose buyers because WhatsApp enquiries wait hours.",
            offer="First reply in under 2 minutes.",
            guidance=guidance,
        )
        out = build_plan(
            pc, llm=None, defaults=EffectiveDefaults("proxy_researcher", base=kb.defaults), kb=kb
        )
        row = record_plan(s, row.id, out.plan, planned_by=out.planned_by, clock=clock)
        s.commit()
        return camp.id, row.id, row.approval_id


def test_research_plan_shows_in_plain_language_with_ids_only_under_details(
    admin_client, factory, clock
) -> None:
    guidance = "Call each dealer and record the calls; name the salesperson who answered."
    _, plan_id, approval_id = _pending_plan(factory, clock, guidance)
    html = admin_client.get("/approvals?kind=research_plan").text
    assert "Research plans" in html
    assert "How the Proxy Researcher plans to research used-car dealers" in html
    assert "Nothing is researched until you approve this plan" in html
    assert "Main method:" in html and "a WhatsApp enquiry as an ordinary customer" in html
    assert "Not followed:" in html and "No covert audio, video or photo recording of staff" in html
    assert "Instead:" in html and "written enquiries only" in html
    assert "Keep findings at company level; strip staff names" in html
    assert "New methods (need their own approval)" in html and "Pilot first on 3-5 companies" in html
    for label in (
        "The moment we measure",
        "Sample",
        "Expected cost",
        "Expected time",
        "Feeds the Qualifier",
        "Risks",
    ):
        assert label in html, label
    hidden_removed = re.sub(r'<details class="tech">.*?</details>', "", html, flags=re.S)
    visible = re.sub(r"<[^>]+>", " ", hidden_removed)  # the text a reader sees (no tags or attributes)
    for ident in (plan_id, approval_id):
        assert ident in html and ident not in visible  # ids only under Details
    assert "PR-031" not in visible  # rule codes only under Details


def test_approving_the_plan_on_the_page_releases_research(admin_client, factory, clock) -> None:
    camp_id, plan_id, approval_id = _pending_plan(factory, clock, "")
    r = post(
        admin_client,
        f"/approvals/{approval_id}",
        {"decision": "approved", "notes": ""},
        page="/approvals?kind=research_plan",
    )
    assert r.status_code == 303
    with factory() as s:
        row = s.get_one(ResearchPlan, plan_id)
        assert row.status == "approved" and row.basis == f"approval:{approval_id}"
        admin_id = s.scalars(select(User.id).where(User.email == "admin@paralax.test")).one()
        assert s.get_one(Approval, approval_id).decided_by == admin_id
        checks = s.scalars(
            select(Job).where(Job.kind == "pipeline.research_check", Job.campaign_id == camp_id)
        ).all()
        assert checks  # research released (no P1/P2 companies yet: the check runs when they arrive)
