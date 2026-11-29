"""Agent trail, task 5: the "Work & why" tab and the company page show stored, re-resolved causes only."""

from __future__ import annotations

import re
from datetime import timedelta

from paralax.db.models import (
    Campaign,
    CampaignCompany,
    Company,
    DecisionLog,
    Finding,
    OwnerNote,
    ResearchPlan,
    TrailOutput,
    TrailStep,
)
from paralax.services import trail_view

AGENT = "proxy_researcher"


def _world(factory, clock):  # type: ignore[no-untyped-def]
    with factory() as s:
        camp = Campaign(name="UAE hotels")
        co = Company(name="Atlantis The Palm")
        s.add_all([camp, co])
        s.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=co.id)
        plan = ResearchPlan(
            campaign_id=camp.id,
            status="approved",
            methods=["google_reviews"],
            plan={"methods": [{"method": "google_reviews", "reason": "guest reviews mention reply speed"}]},
            decided_at=clock.now() - timedelta(days=1),
        )
        note = OwnerNote(agent=AGENT, text="don't use TripAdvisor", status="withdrawn")
        f = Finding(
            campaign_id=camp.id,
            company_id=co.id,
            kind="public_fact",
            method="website",
            text="WhatsApp link on the home page",
            source_url="https://atlantis.com/",
            observed_at=clock.now(),
        )
        s.add_all([cc, plan, note, f])
        s.flush()
        at = clock.now()

        def step(seq, kind, target, causes, attempt=1, notes=(), outcome="done"):  # type: ignore[no-untyped-def]
            s.add(
                TrailStep(
                    job_id="j1",
                    agent=AGENT,
                    campaign_id=camp.id,
                    company_id=co.id,
                    attempt=attempt,
                    seq=seq,
                    at=at + timedelta(minutes=attempt),
                    kind=kind,
                    target=target,
                    outcome=outcome,
                    causes=causes,
                    notes_given=list(notes),
                )
            )

        step(
            1,
            "read",
            "https://www.booking.com/hotel/atlantis",
            [{"type": "plan_entry", "ref": f"{plan.id}:google_reviews"}],
        )
        step(2, "read", "https://atlantis.com/contact", [])
        step(
            3,
            "ai",
            "code reviews",
            [{"type": "ai_reason", "ref": "", "quote": "replies are slow"}],
            notes=[note.id],
        )
        step(4, "read", "https://atlantis.com/", [{"type": "finding", "ref": "gone-finding"}])
        step(1, "read", "https://atlantis.com/again", [{"type": "rule", "ref": "PR-014"}], attempt=2)
        s.add(
            TrailOutput(
                job_id="j1",
                agent=AGENT,
                campaign_id=camp.id,
                company_id=co.id,
                attempt=1,
                at=at,
                output_type="finding",
                output_id=f.id,
                intent="measure how fast they answer",
                based_on=[{"type": "step", "ref": "1"}, {"type": "finding", "ref": f.id}],
            )
        )
        old = Company(name="Old Dealer")
        s.add(old)
        s.flush()
        s.add(
            DecisionLog(
                agent=AGENT,
                campaign_id=camp.id,
                company_id=old.id,
                choice="research",
                reasoning="ran methods [rules: PR-014, PR-001]",
                kind="within_defaults",
            )
        )
        s.commit()
        return {"camp": camp.id, "co": co.id, "cc": cc.id, "old": old.id}


def test_panel_tab_shows_steps_with_their_reasons(admin_client, factory, clock) -> None:
    w = _world(factory, clock)
    page = admin_client.get(f"/office/agent/{AGENT}?tab=trail&campaign={w['camp']}").text
    assert "Work &amp; why" in page and "Atlantis The Palm" in page
    assert "approved research plan v1, method “google reviews”: guest reviews mention reply speed" in page
    assert "No reason recorded" in page  # step 2 had no cause, and none is made up
    assert "own reason: “replies are slow”" in page
    assert (
        'Instructions given to the AI: “don&#39;t use TripAdvisor” <span class="tr-note">(withdrawn)</span>'
        in page
    )
    assert "(no longer available)" in page  # a finding that is gone
    assert "attempt 2" in page  # a second attempt is its own block
    assert "Produced a fact" in page and "intent: measure how fast they answer" in page
    assert "Reasons were not recorded for work done before 29 Nov 2026." in page
    assert "Old Dealer" in page and "rule PR-014" in page
    assert not re.search(r"<script(?![^>]*\bsrc=)", page) and " style=" not in page  # CSP 'self'


def test_search_and_paging(factory, clock) -> None:
    w = _world(factory, clock)
    with factory() as s:
        t = trail_view.agent_trail(s, AGENT, campaign_id=w["camp"], query="atlantis")
        assert [g["label"] for g in t["groups"]] == ["Atlantis The Palm"]
        t1 = trail_view.agent_trail(s, AGENT, campaign_id=w["camp"], per_page=1)
        assert t1["has_more"] and len(t1["groups"]) == 1


def test_company_page_shows_every_agents_trail(admin_client, factory, clock) -> None:
    w = _world(factory, clock)
    page = admin_client.get(f"/campaigns/{w['camp']}/research/{w['cc']}").text
    assert "How the agents worked on this company" in page
    assert "booking.com/hotel/atlantis" in page and "guest reviews mention reply speed" in page


def test_tell_the_agent_opens_the_chat_about_that_company(admin_client, factory, clock) -> None:
    w = _world(factory, clock)
    page = admin_client.get(
        f"/office/agent/{AGENT}?tab=chat&campaign={w['camp']}&chat_company={w['co']}"
    ).text
    assert f'name="about_company" value="{w["co"]}"' in page
    assert 'About <strong dir="auto">Atlantis The Palm</strong>' in page
    trail_page = admin_client.get(f"/office/agent/{AGENT}?tab=trail&campaign={w['camp']}").text
    assert f"chat_company={w['co']}" in trail_page
