"""Outreach plan (13 Nov 2026): per campaign, what the agents produced up to the drafted first message."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from paralax.db.models import (
    Brief,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Event,
    Industry,
    Lead,
    Message,
    MessageBatch,
    Person,
    Sequence,
)
from paralax.services import outreach_plan
from tests.web.helpers import post

DRAFT = (
    "Hello Sara, your Dubai showroom lists 42 used cars on its site but answers enquiries only by phone. "
    "We help dealers reply on WhatsApp within minutes, with every answer checked. Would a short look help?"
)


def _world(factory) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """One campaign: a P1 company (two people: Sara has a channel plan and a draft waiting for approval; Omar
    has nothing drafted yet), a P2 company with a blocked draft, a P3 company (scored low), an excluded one
    (existing client) and one not judged yet. An older campaign exists too."""
    with factory() as s:
        old = Campaign(name="Older campaign")
        s.add(old)
        s.flush()
        camp = Campaign(name="Dealers Dubai", timezone="Asia/Dubai")
        s.add(camp)
        s.flush()
        brief = Brief(campaign_id=camp.id, limits={"channels_allowed": ["whatsapp", "email"]})
        s.add(brief)
        s.flush()
        camp.approved_brief_id = brief.id
        cos = {
            n: Company(name=n, country="AE")
            for n in ("Alpha Motors", "Beta Cars", "Gamma Autos", "Delta Wheels", "Epsilon Garage")
        }
        s.add_all(cos.values())
        s.flush()
        alpha = CampaignCompany(
            campaign_id=camp.id,
            company_id=cos["Alpha Motors"].id,
            priority=1,
            status="qualified",
            in_approved_target_list=True,
            scores={"size": {"value": 3, "how_judged": "42 cars listed."}},
        )
        beta = CampaignCompany(
            campaign_id=camp.id,
            company_id=cos["Beta Cars"].id,
            priority=2,
            status="qualified",
            in_approved_target_list=True,
        )
        gamma = CampaignCompany(
            campaign_id=camp.id,
            company_id=cos["Gamma Autos"].id,
            priority=3,
            status="qualified",
            scores={
                "size": {"value": 1, "how_judged": "Only 4 cars listed on the site."},
                "hard_intent": {"value": 0, "how_judged": "Scored 0 under QL-004 (evidence or zero)."},
                "soft_intent": {"value": 0, "how_judged": ""},
            },
        )
        delta = CampaignCompany(
            campaign_id=camp.id,
            company_id=cos["Delta Wheels"].id,
            status="excluded",
            scores={"excluded": {"reason": "existing_client"}},
        )
        eps = CampaignCompany(campaign_id=camp.id, company_id=cos["Epsilon Garage"].id)
        s.add_all([alpha, beta, gamma, delta, eps])
        s.flush()
        sara = Person(company_id=cos["Alpha Motors"].id, full_name="Sara Khan", title="Sales Director")
        omar = Person(company_id=cos["Alpha Motors"].id, full_name="Omar Ali", title="Owner")
        info = Person(company_id=cos["Beta Cars"].id, is_company_contact=True)
        s.add_all([sara, omar, info])
        s.flush()
        lead_sara = Lead(campaign_id=camp.id, person_id=sara.id, campaign_company_id=alpha.id)
        lead_omar = Lead(campaign_id=camp.id, person_id=omar.id, campaign_company_id=alpha.id)
        lead_info = Lead(campaign_id=camp.id, person_id=info.id, campaign_company_id=beta.id)
        s.add_all([lead_sara, lead_omar, lead_info])
        s.flush()
        s.add_all(
            [
                ContactPoint(
                    person_id=sara.id,
                    channel="whatsapp",
                    value_normalized="+971500000001",
                    verification="verified",
                ),
                ContactPoint(
                    person_id=sara.id, channel="email", value_normalized="sara@alpha.ae", verification="risky"
                ),
                ContactPoint(
                    person_id=omar.id,
                    channel="linkedin",
                    value_normalized="https://linkedin.com/in/omar",
                    verification="unverified",
                ),
                ContactPoint(
                    person_id=info.id,
                    channel="email",
                    value_normalized="info@beta.ae",
                    verification="verified",
                ),
            ]
        )
        s.add(
            Sequence(
                lead_id=lead_sara.id,
                status="active",
                plan={
                    "kind": "channel_plan",
                    "decision": "plan",
                    "channels": ["whatsapp", "email"],
                    "first_touch": {"channel": "whatsapp"},
                    "reasons": [
                        {"rule_id": "CS-015", "text": "owner or C-level: the channel they personally use"},
                        {"rule_id": "CS-039", "text": "plan stored with its reasons"},
                    ],
                },
            )
        )
        batch = MessageBatch(campaign_id=camp.id, channel="whatsapp", status="sample_pending")
        s.add(batch)
        s.flush()
        s.add(
            Message(
                lead_id=lead_sara.id,
                channel="whatsapp",
                direction="out",
                status="in_sample",
                is_first_touch=True,
                batch_id=batch.id,
                body=DRAFT,
            )
        )
        s.add(
            Message(
                lead_id=lead_info.id,
                channel="email",
                direction="out",
                status="blocked",
                is_first_touch=True,
                subject="Quick question",
                body="Hello Beta Cars team, a short note.",
                gate_results={"allowed": False, "blocks": [{"gate": "dnc", "reason": "dnc:suppressed"}]},
            )
        )
        s.commit()
        return {
            "campaign": camp.id,
            "old": old.id,
            "alpha": alpha.id,
            "sara": lead_sara.id,
            "omar": lead_omar.id,
            "info": lead_info.id,
        }


def test_plan_data(factory) -> None:
    ids = _world(factory)
    with factory() as s:
        data = outreach_plan.page(s)  # the most recent campaign by default
    assert data["campaign"]["id"] == ids["campaign"]
    assert [c["name"] for c in data["campaigns"]] == ["Dealers Dubai", "Older campaign"]
    assert data["summary"] == {
        "companies": 5,
        "relevant": 2,
        "people": 3,
        "drafts": 2,
        "waiting": 1,
        "sent": 0,
    }
    rows = {r["lead_id"]: r for r in data["rows"]}
    assert [r["company"]["name"] for r in data["rows"]] == ["Alpha Motors", "Alpha Motors", "Beta Cars"]

    sara = rows[ids["sara"]]
    assert sara["person"]["name"] == "Sara Khan" and sara["person"]["title"] == "Sales Director"
    assert sara["company"]["href"] == f"/campaigns/{ids['campaign']}/research/{ids['alpha']}"
    contacts = {c["channel"]: c for c in sara["contacts"]}
    assert contacts["whatsapp"]["verified"] and not contacts["email"]["verified"]
    assert sara["channel"]["label"] == "WhatsApp" and sara["channel"]["by"] == "strategist"
    assert "personally use" in sara["channel"]["reason"] and "plan stored" not in sara["channel"]["reason"]
    assert sara["draft"]["full"] == DRAFT and sara["draft"]["truncated"]
    assert len(sara["draft"]["preview"]) <= 141
    assert sara["status"]["key"] == "waiting"

    omar = rows[ids["omar"]]
    assert omar["draft"] is None and omar["status"]["key"] == "no_draft"
    assert omar["channel"]["by"] == "brief" and omar["channel"]["label"] is None  # nothing verified
    assert "brief" in omar["channel"]["reason"]

    info = rows[ids["info"]]
    assert info["person"]["name"] == "" and info["person"]["is_company_contact"]
    assert info["channel"]["label"] == "Email" and info["channel"]["by"] == "brief"
    assert info["status"]["key"] == "blocked" and info["status"]["block_codes"] == ["dnc:suppressed"]
    assert not info["draft"]["truncated"]

    nr = {c["name"]: c for c in data["not_relevant"]}
    assert set(nr) == {"Gamma Autos", "Delta Wheels"}
    assert nr["Gamma Autos"]["priority"] == 3 and "Only 4 cars" in nr["Gamma Autos"]["reason"]
    assert nr["Delta Wheels"]["priority"] is None and "already a client" in nr["Delta Wheels"]["reason"]
    assert data["not_judged"] == 1

    with factory() as s:
        older = outreach_plan.page(s, campaign_id=ids["old"])
    assert (
        older["campaign"]["id"] == ids["old"] and older["rows"] == [] and older["summary"]["companies"] == 0
    )


def test_outreach_page(member_client, factory) -> None:
    ids = _world(factory)
    page = member_client.get("/outreach").text
    main = page.split("<main", 1)[1]
    assert "Outreach plan" in page and "Dealers Dubai" in main
    assert "Sara Khan" in main and "Sales Director" in main and "(company contact)" in main
    assert f'href="/leads/{ids["sara"]}"' in main
    assert f'href="/campaigns/{ids["campaign"]}/research/{ids["alpha"]}"' in main
    assert "Waiting for your approval" in main and "No draft yet" in main and "Blocked" in main
    assert "on the do-not-contact list" in main  # the gate's reason in plain words
    assert "<details" in main and DRAFT in main  # the full draft behind the expand
    assert "Not relevant" in main and "Gamma Autos" in main and "Delta Wheels" in main
    assert "style=" not in main and "<script" not in main  # CSP: no inline styles or scripts
    other = member_client.get(f"/outreach?campaign={ids['old']}").text
    assert "Sara Khan" not in other and "Nobody found yet" in other


def test_outreach_page_without_campaigns(member_client) -> None:
    r = member_client.get("/outreach")
    assert r.status_code == 200
    assert "No campaigns yet" in r.text


def test_sidebar_links_the_outreach_plan(member_client) -> None:
    page = member_client.get("/").text
    nav = page.split('aria-label="Main"', 1)[1].split("</nav>", 1)[0]
    assert nav.index('href="/campaigns"') < nav.index('href="/outreach"') < nav.index('href="/approvals"')
    assert member_client.get("/static/icons/outreach.svg").status_code == 200


# ------------------------------------------------------------------ sectors and today's focus (13 Nov 2026)


def _sector_world(factory) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """Two campaigns. Cars A: two used-car dealers (one with a drafted lead) and one company without an
    industry. Clinics B: one clinic with a lead, and one more used-car dealer (same sector name, another
    campaign's industry row)."""
    with factory() as s:
        a = Campaign(name="Cars A")
        s.add(a)
        s.flush()
        b = Campaign(name="Clinics B")
        s.add(b)
        s.flush()
        cars_a = Industry(campaign_id=a.id, name="Used car dealers")
        clinics_b = Industry(campaign_id=b.id, name="Clinics")
        cars_b = Industry(campaign_id=b.id, name="Used car dealers")
        s.add_all([cars_a, clinics_b, cars_b])
        s.flush()
        names = ("Car One", "Car Two", "No Sector Co", "Clinic One", "Car B")
        cos = [Company(name=n, country="AE") for n in names]
        s.add_all(cos)
        s.flush()
        ccs = [
            CampaignCompany(
                campaign_id=a.id,
                company_id=cos[0].id,
                industry_id=cars_a.id,
                priority=1,
                status="qualified",
                in_approved_target_list=True,
            ),
            CampaignCompany(campaign_id=a.id, company_id=cos[1].id, industry_id=cars_a.id, priority=3),
            CampaignCompany(campaign_id=a.id, company_id=cos[2].id),
            CampaignCompany(
                campaign_id=b.id,
                company_id=cos[3].id,
                industry_id=clinics_b.id,
                priority=2,
                status="qualified",
                in_approved_target_list=True,
            ),
            CampaignCompany(campaign_id=b.id, company_id=cos[4].id, industry_id=cars_b.id, priority=2),
        ]
        s.add_all(ccs)
        s.flush()
        p_car = Person(company_id=cos[0].id, full_name="Rami Car")
        p_clinic = Person(company_id=cos[3].id, full_name="Dana Clinic")
        s.add_all([p_car, p_clinic])
        s.flush()
        l_car = Lead(campaign_id=a.id, person_id=p_car.id, campaign_company_id=ccs[0].id)
        l_clinic = Lead(campaign_id=b.id, person_id=p_clinic.id, campaign_company_id=ccs[3].id)
        s.add_all([l_car, l_clinic])
        s.flush()
        s.add(
            Message(lead_id=l_car.id, channel="email", direction="out", status="draft", is_first_touch=True)
        )
        s.commit()
        return {"a": a.id, "b": b.id}


def _today_events(s):  # type: ignore[no-untyped-def]
    return list(
        s.scalars(
            select(Event).where(Event.type == "outreach.today_sectors_set").order_by(Event.occurred_at.desc())
        )
    )


def test_buckets_group_rows_by_sector(factory) -> None:
    ids = _sector_world(factory)
    with factory() as s:
        everything = outreach_plan.page(s, campaign_id="all")
        only_a = outreach_plan.page(s, campaign_id=ids["a"])
        sectors = outreach_plan.all_sectors(s)
    assert sectors == ["Clinics", "Used car dealers", "Unassigned"]
    assert everything["all_campaigns"] and everything["campaign"]["name"] == "All campaigns"
    assert [b["name"] for b in everything["buckets"]] == ["Clinics", "Used car dealers", "Unassigned"]
    buckets = {b["name"]: b for b in everything["buckets"]}
    cars = buckets["Used car dealers"]  # one bucket across both campaigns
    assert cars["counts"] == {
        "companies": 3,
        "relevant": 2,
        "people": 1,
        "drafts": 1,
        "waiting": 0,
        "sent": 0,
    }
    assert [r["person"]["name"] for r in cars["rows"]] == ["Rami Car"]
    assert [c["name"] for c in cars["no_people"]] == ["Car B"]
    assert [r["person"]["name"] for r in buckets["Clinics"]["rows"]] == ["Dana Clinic"]
    assert buckets["Unassigned"]["counts"]["companies"] == 1 and buckets["Unassigned"]["rows"] == []
    assert {c["name"]: c["sector"] for c in everything["not_relevant"]} == {"Car Two": "Used car dealers"}
    assert everything["summary"]["companies"] == 5 and everything["summary"]["people"] == 2
    assert [b["name"] for b in only_a["buckets"]] == ["Used car dealers", "Unassigned"]
    assert only_a["buckets"][0]["counts"]["companies"] == 2


def test_todays_sectors_come_first_with_a_badge(admin_client, factory) -> None:
    _sector_world(factory)
    page = admin_client.get("/outreach?campaign=all").text
    assert "No sectors picked for today" in page and "Save today's sectors" in page
    r = post(
        admin_client,
        "/outreach/today-sectors",
        {"sector": ["Used car dealers", "Not a sector"], "campaign": "all"},
        page="/outreach?campaign=all",
    )
    assert r.status_code == 303 and r.headers["location"] == "/outreach?campaign=all"
    with factory() as s:
        events = _today_events(s)
        assert len(events) == 1
        # Monday 9 Nov 2026 in Dubai; a name that is not a sector is dropped
        assert events[0].payload == {"date": "2026-11-09", "sectors": ["Used car dealers"]}
        assert events[0].entity_type == "system" and events[0].actor_type == "user"
    main = admin_client.get("/outreach?campaign=all").text.split("<main", 1)[1]
    assert "Today:" in main and "No sectors picked for today" not in main
    badge = 'Used car dealers</span> <span class="pill pill-ok">Today</span>'
    assert main.index(badge) < main.index('aria-label="Sector Clinics"')
    assert 'value="Used car dealers" checked' in main and 'value="Clinics" >' in main
    assert "style=" not in main and "<script" not in main


def test_a_choice_saved_yesterday_does_not_count_today(admin_client, factory, clock) -> None:
    _sector_world(factory)
    with factory() as s:
        outreach_plan.set_today_sectors(s, ["Clinics"], user_id="u1", clock=clock)
        s.commit()
        assert outreach_plan.today_sectors(s, clock.now()) == ["Clinics"]
    clock.advance(days=1)
    with factory() as s:
        assert outreach_plan.today_sectors(s, clock.now()) == []
    page = admin_client.get("/outreach?campaign=all").text
    assert "No sectors picked for today" in page and 'pill-ok">Today<' not in page
    # the date is Dubai's: 21:00 UTC on Tuesday is already Wednesday there
    clock.set(datetime(2026, 11, 10, 21, 0, tzinfo=UTC))
    with factory() as s:
        outreach_plan.set_today_sectors(s, ["Used car dealers"], user_id="u1", clock=clock)
        s.commit()
        assert _today_events(s)[0].payload["date"] == "2026-11-11"


def test_members_see_todays_sectors_but_cannot_set_them(member_client, factory) -> None:
    _sector_world(factory)
    page = member_client.get("/outreach?campaign=all").text
    assert "No sectors picked for today" in page and "Save today's sectors" not in page
    r = post(member_client, "/outreach/today-sectors", {"sector": ["Clinics"]}, page="/outreach")
    assert r.status_code == 403
    with factory() as s:
        assert _today_events(s) == []
