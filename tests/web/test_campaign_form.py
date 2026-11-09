"""Campaign and brief forms (10 Nov): countries by name, stored as ISO codes; time zone from the country;
goal dropdowns with Custom; plain-English errors per field; no example person names anywhere."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from starlette.datastructures import FormData

from paralax.domain import countries
from paralax.web import forms

TODAY = date(2026, 11, 10)


def _brief(**over):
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


# ------------------------------------------------------------------------------------------------ countries


def test_uae_first_and_every_country_listed() -> None:
    allc = countries.all_countries()
    assert allc[0].code == "AE" and allc[0].name == "United Arab Emirates"
    assert len(allc) > 240
    assert countries.get("AE").default_timezone == "Asia/Dubai"
    assert countries.get("SA").default_timezone == "Asia/Riyadh"


@pytest.mark.parametrize("raw", ["AE", "ae", "United Arab Emirates", "UNITED ARAB EMIRATES", "uae", " UAE "])
def test_country_names_and_codes_become_iso(raw) -> None:
    assert countries.to_iso(raw) == "AE"


def test_campaign_form_stores_codes_and_sets_time_zone() -> None:
    r = forms.check_campaign(FormData([("name", "Riyadh clinics"), ("countries", "Saudi Arabia")]))
    assert r.ok, r.errors
    assert r.values["countries"] == ["SA"]
    assert r.values["timezone"] == "Asia/Riyadh"


def test_campaign_form_time_zone_is_editable() -> None:
    r = forms.check_campaign(FormData([("name", "x"), ("countries", "AE"), ("timezone", "Europe/London")]))
    assert r.ok and r.values["timezone"] == "Europe/London"


def test_campaign_form_errors_are_plain() -> None:
    r = forms.check_campaign(FormData([("name", ""), ("countries", "Atlantis"), ("timezone", "Mars/Base")]))
    assert r.errors["name"].startswith("Give the campaign a name")
    assert "Atlantis" in r.errors["countries"] and "Pick the country from the list" in r.errors["countries"]
    assert r.errors["timezone"] == "Choose a time zone from the list."
    r = forms.check_campaign(FormData([("name", "x")]))
    assert r.errors["countries"] == "Choose at least one country, for example United Arab Emirates."


def test_create_campaign_never_stores_a_country_name(session) -> None:
    from paralax.services.campaigns import create_campaign

    c = create_campaign(
        session, name="x", target_countries=["UNITED ARAB EMIRATES", "AE"], owner_user_id=None
    )
    assert c.target_countries == ["AE"]
    with pytest.raises(ValueError, match="not a country we recognise"):
        create_campaign(session, name="y", target_countries=["Atlantis"], owner_user_id=None)


def test_existing_campaign_with_country_name_is_repaired(session) -> None:
    from paralax.db.models import Campaign
    from paralax.services.campaigns import normalize_campaign_countries

    c = Campaign(
        name="Dubai used-car dealers, December",
        timezone="Asia/Dubai",
        target_countries=["UNITED ARAB EMIRATES"],
    )
    session.add(c)
    session.flush()
    changed = normalize_campaign_countries(session)
    assert c.target_countries == ["AE"]
    assert changed == [("Dubai used-car dealers, December", ["UNITED ARAB EMIRATES"], ["AE"])]
    assert normalize_campaign_countries(session) == []  # idempotent


# ------------------------------------------------------------------------------------------------ brief


def test_valid_brief_and_signature_default() -> None:
    r = forms.check_brief(_brief(), today=TODAY)
    assert r.ok, r.errors
    assert r.values["goal_number"] == 10 and r.values["goal_metric"] == "Meetings booked"
    assert r.values["sender_signature"] == "Sam Rivers, Paralax AI"


def test_company_defaults_to_paralax_ai() -> None:
    r = forms.check_brief(_brief(sender_company=""), today=TODAY)
    assert r.values["sender_company"] == "Paralax AI"
    assert r.values["sender_signature"] == "Sam Rivers, Paralax AI"


def test_custom_goal_number_and_metric() -> None:
    r = forms.check_brief(
        _brief(
            goal_number_choice="custom",
            goal_number_custom="42",
            goal_metric_choice="custom",
            goal_metric_custom="Pilot clinics signed",
        ),
        today=TODAY,
    )
    assert r.ok and r.values["goal_number"] == 42 and r.values["goal_metric"] == "Pilot clinics signed"


@pytest.mark.parametrize(
    ("over", "field", "message"),
    [
        ({"direction": ""}, "direction", "Describe the problem we solve"),
        ({"offer": ""}, "offer", "Describe what we offer"),
        ({"sender_name": ""}, "sender_name", "Add the sender's name"),
        ({"goal_number_choice": ""}, "goal_number", "Pick a goal number"),
        (
            {"goal_number_choice": "custom", "goal_number_custom": "abc"},
            "goal_number",
            "whole number above zero",
        ),
        (
            {"goal_number_choice": "custom", "goal_number_custom": "0"},
            "goal_number",
            "whole number above zero",
        ),
        ({"goal_metric_choice": ""}, "goal_metric", "Pick what the goal counts"),
        (
            {"goal_metric_choice": "custom", "goal_metric_custom": ""},
            "goal_metric",
            "Pick what the goal counts",
        ),
        ({"goal_date": ""}, "goal_date", "Pick the date you want to reach the goal by."),
        ({"goal_date": "2026-11-10"}, "goal_date", "Pick a date in the future"),
        ({"goal_date": "31/12/2026"}, "goal_date", "Pick the date from the calendar."),
        ({"channels": []}, "channels", "Tick at least one channel"),
        ({"languages": []}, "languages", "Tick at least one language."),
        ({"budget": "lots"}, "budget", "number in US dollars"),
        ({"sender_signature": "Sam, www.paralax.ai"}, "sender_signature", "Remove the link"),
    ],
)
def test_brief_errors_say_exactly_what_to_fix(over, field, message) -> None:
    r = forms.check_brief(_brief(**over), today=TODAY)
    assert not r.ok
    assert message in r.errors[field], r.errors


def test_unknown_channel_values_are_ignored() -> None:
    r = forms.check_brief(_brief(channels=["fax"]), today=TODAY)
    assert "channels" in r.errors


# ------------------------------------------------------------------------------------------------ pages


def test_no_example_person_names_in_templates() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "paralax" / "web" / "templates"
    text = "\n".join(p.read_text(encoding="utf-8") for p in root.glob("*.html"))
    for name in ("Ali Khan", 'placeholder="Ali"', "Ali Khan&#10;"):
        assert name not in text
