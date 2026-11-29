"""Owner, 29 Nov 2026: the campaign brief asks "Emails a week" when Email is ticked; that number / 7 is how
many emails the campaign sends a day (email also goes out at the weekend); the rest wait for tomorrow,
replies never wait; WhatsApp and LinkedIn keep the weekend ban."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime

from starlette.datastructures import FormData

from paralax.compliance.uae import UAEPack
from paralax.db.models import Brief, Campaign, CampaignCompany, Company, Lead, Message, Person
from paralax.orchestrator.pools import campaign_email_daily_target, campaign_email_room
from paralax.orchestrator.send_planner import allowed_predicate, windows_for
from paralax.orchestrator.sends import _campaign_email_cap
from paralax.services.campaigns import normalize_limits
from paralax.web import forms


def _world(session, *, weekly: int | None):
    camp = Campaign(name="c")
    comp = Company(name="Acme", country="AE")
    session.add_all([camp, comp])
    session.flush()
    limits = {"channels_allowed": ["email"], **({"emails_per_week": weekly} if weekly else {})}
    brief = Brief(campaign_id=camp.id, limits=limits)
    cc = CampaignCompany(campaign_id=camp.id, company_id=comp.id)
    person = Person(company_id=comp.id, full_name="Feras")
    session.add_all([brief, cc, person])
    session.flush()
    camp.approved_brief_id = brief.id
    lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id)
    session.add(lead)
    session.flush()
    return camp, lead


def _factory(session):
    @contextmanager
    def factory():
        yield session

    return factory


def test_the_daily_number_is_the_weekly_number_over_seven_days(session) -> None:
    camp, _ = _world(session, weekly=200)
    assert campaign_email_daily_target(session, camp.id) == 29  # 200 / 7, rounded up
    camp2, _ = _world(session, weekly=None)
    assert campaign_email_daily_target(session, camp2.id) is None


def test_once_todays_share_is_sent_the_rest_wait_for_tomorrow_9am(session, clock) -> None:
    camp, lead = _world(session, weekly=14)  # 2 a day
    now = clock.now()
    for _ in range(2):
        session.add(Message(lead_id=lead.id, channel="email", direction="out", status="sent", sent_at=now))
    waiting = Message(lead_id=lead.id, channel="email", direction="out", status="approved")
    session.add(waiting)
    session.flush()
    assert campaign_email_room(session, lead.id, now) == 0
    until = _campaign_email_cap(_factory(session), waiting.id, clock)
    assert until is not None
    local = until.astimezone(UAEPack()._tz)
    assert (local.hour, local.minute) == (9, 0) and local.date() > now.astimezone(UAEPack()._tz).date()


def test_a_reply_to_someone_who_wrote_never_waits(session, clock) -> None:
    camp, lead = _world(session, weekly=7)  # 1 a day
    now = clock.now()
    session.add(Message(lead_id=lead.id, channel="email", direction="out", status="sent", sent_at=now))
    session.add(Message(lead_id=lead.id, channel="email", direction="in", status="received", received_at=now))
    reply = Message(lead_id=lead.id, channel="email", direction="out", status="approved")
    session.add(reply)
    session.flush()
    assert _campaign_email_cap(_factory(session), reply.id, clock) is None


def test_no_weekly_number_means_no_campaign_cap(session, clock) -> None:
    camp, lead = _world(session, weekly=None)
    m = Message(lead_id=lead.id, channel="email", direction="out", status="approved")
    session.add(m)
    session.flush()
    assert _campaign_email_cap(_factory(session), m.id, clock) is None


def test_the_planner_sends_email_at_the_weekend_but_not_whatsapp() -> None:
    pack = UAEPack()
    sat_noon = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)  # Saturday 12:00 Dubai
    win, avoid = windows_for(None, "email")
    assert allowed_predicate(pack, win, avoid, "email")(sat_noon)
    win, avoid = windows_for(None, "whatsapp")
    assert not allowed_predicate(pack, win, avoid, "whatsapp")(sat_noon)


def _brief_form(**over):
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
    return FormData([(k, i) for k, v in base.items() for i in (v if isinstance(v, list) else [v])])


def test_the_brief_asks_emails_a_week_only_when_email_is_ticked() -> None:
    today = date(2026, 11, 10)
    assert "emails_per_week" in forms.check_brief(_brief_form(emails_per_week=""), today=today).errors
    assert "emails_per_week" in forms.check_brief(_brief_form(emails_per_week="lots"), today=today).errors
    ok = forms.check_brief(_brief_form(emails_per_week="200"), today=today)
    assert "emails_per_week" not in ok.errors and ok.values["emails_per_week"] == 200
    wa = forms.check_brief(_brief_form(channels=["whatsapp"]), today=today)
    assert "emails_per_week" not in wa.errors


def test_the_weekly_number_is_stored_only_with_email() -> None:
    email = {"channels_allowed": ["email"], "emails_per_week": 200}
    assert normalize_limits(email)["emails_per_week"] == 200
    assert "emails_per_week" not in normalize_limits({**email, "channels_allowed": ["whatsapp"]})
    assert "emails_per_week" not in normalize_limits({"channels_allowed": ["email"]})
