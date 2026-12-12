"""The sending-limits card (owner, 12 Dec 2026): account settings (shared by every campaign on the account)
and this campaign's settings, each with its default and a recommendation. Admins edit; members read."""

from __future__ import annotations

import re

from sqlalchemy import select

from paralax.db.models import AccountPool, Campaign, Event, SendingAccount
from paralax.services import campaign_limits as cl
from tests.web.helpers import get_csrf, post


def _world(factory) -> tuple[str, str]:
    """Harman's LinkedIn account; campaign A (being built, no brief yet) and send-only campaign B on it."""
    with factory() as s:
        pool = AccountPool(channel="linkedin", name="LinkedIn pool")
        s.add(pool)
        s.flush()
        acc = SendingAccount(
            pool_id=pool.id,
            channel="linkedin",
            provider="unipile",
            address="harman",
            display_name="Harman Manik",
            provider_account_ref="acc_1",
            status="active",
            current_daily_volume=10,
            health={"linkedin_warmup_from": "2026-11-09T08:00:00+00:00"},  # connected today: warming up
        )
        s.add(acc)
        s.flush()
        a = Campaign(name="Dealers A", options={})
        b = Campaign(
            name="DubiCars invites", options={"mode": "send_only", "send_only": {"account_id": acc.id}}
        )
        s.add_all([a, b])
        s.commit()
        return acc.id, a.id


def _input_value(html: str, name: str) -> str:
    m = re.search(rf'name="{re.escape(name)}" value="([^"]*)"', html)
    assert m, f"no input {name}"
    return m.group(1)


def test_admin_sets_account_mode_full_from_the_campaign(admin_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    page = admin_client.get(f"/campaigns/{camp_id}").text
    assert 'Account: <span dir="auto">Harman Manik</span>' in page
    assert 'Also used by: <span dir="auto">DubiCars invites</span>' in page
    r = post(
        admin_client,
        f"/accounts/{acc_id}/limits",
        {"mode": "full", "back": f"/campaigns/{camp_id}"},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 303 and r.headers["location"].startswith(f"/campaigns/{camp_id}")
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        assert acc.config["limits"]["mode"] == "full"
        ev = s.scalars(select(Event).where(Event.type == "sending_account.limits_changed")).one()
        assert ev.payload["before"] == {} and ev.payload["after"] == {"mode": "full"}


def test_use_recommended_fills_full_mode_linkedin(admin_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    token = get_csrf(admin_client, f"/campaigns/{camp_id}")
    form = {
        "csrf_token": token,
        "mode": "full",
        "back": f"/campaigns/{camp_id}",
        "use_recommended": "account",
    }
    r = admin_client.post(f"/accounts/{acc_id}/limits", data=form)
    assert r.status_code == 200 and "Nothing is saved until you press Save" in r.text
    filled = {k: _input_value(r.text, k) for k in ("invites_per_day", "invites_per_week", "daily_actions")}
    assert filled == {"invites_per_day": "25", "invites_per_week": "80", "daily_actions": "50"}
    with factory() as s:
        assert "limits" not in (s.get(SendingAccount, acc_id).config or {})  # filled, not saved
    r = post(
        admin_client,
        f"/accounts/{acc_id}/limits",
        {"mode": "full", "back": f"/campaigns/{camp_id}", **filled},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 303
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        assert acc.config["limits"] == {
            "mode": "full",
            "invites_per_day": 25,
            "invites_per_week": 80,
            "daily_actions": 50,
        }
        limits = cl.account_limits(acc, acc.created_at)
        assert (limits.invites_per_day, limits.invites_per_week, limits.daily_actions) == (25, 80, 50)


def test_empty_field_removes_the_key_and_zero_stays_zero(admin_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        acc.config = {"limits": {"invites_per_day": 25, "pending_max": 150}}
        s.commit()
    r = post(
        admin_client,
        f"/accounts/{acc_id}/limits",
        {"invites_per_day": "", "pending_max": "0", "back": "/accounts"},
        page="/accounts",
    )
    assert r.status_code == 303
    with factory() as s:
        assert s.get(SendingAccount, acc_id).config["limits"] == {"pending_max": 0}


def test_legal_floor_error_shows_and_nothing_saves(admin_client, factory) -> None:
    _acc_id, camp_id = _world(factory)
    days = [("hours.linkedin.days", d) for d in ("0", "1", "2", "3", "4")]
    token = get_csrf(admin_client, f"/campaigns/{camp_id}")
    data = [
        ("csrf_token", token),
        ("hours.linkedin.mode", "custom"),
        *days,
        ("hours.linkedin.first_start", "09:00"),
        ("hours.linkedin.first_end", "22:00"),
        ("hours.linkedin.friday_end", "11:30"),
        ("hours.linkedin.reply_start", "09:00"),
        ("hours.linkedin.reply_end", "21:00"),
        ("linkedin_max_unanswered", "2"),
    ]
    r = admin_client.post(
        f"/campaigns/{camp_id}/limits", content=_encode(data), headers=_FORM, follow_redirects=False
    )
    assert r.status_code == 422
    assert "Sends must stay inside 08:00-21:00 Dubai time (the law)." in r.text
    with factory() as s:
        assert "limits" not in (s.get(Campaign, camp_id).options or {})
        assert not s.scalars(select(Event).where(Event.type == "campaign.limits_changed")).all()


def test_unticking_every_day_is_an_error_not_never_send(admin_client, factory) -> None:
    _acc_id, camp_id = _world(factory)
    r = post(
        admin_client,
        f"/campaigns/{camp_id}/limits",
        {
            "hours.whatsapp.mode": "custom",
            "hours.whatsapp.first_start": "09:00",
            "hours.whatsapp.first_end": "18:00",
            "hours.whatsapp.reply_start": "09:00",
            "hours.whatsapp.reply_end": "21:00",
        },
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 422 and "Pick at least one day." in r.text
    with factory() as s:
        assert "limits" not in (s.get(Campaign, camp_id).options or {})


def test_campaign_hours_save_whole_and_default_removes_them(admin_client, factory) -> None:
    _acc_id, camp_id = _world(factory)
    token = get_csrf(admin_client, f"/campaigns/{camp_id}")
    data = [
        ("csrf_token", token),
        ("hours.linkedin.mode", "custom"),
        *[("hours.linkedin.days", d) for d in ("0", "1", "2", "3", "4", "5")],
        ("hours.linkedin.first_start", "10:00"),
        ("hours.linkedin.first_end", "17:00"),
        ("hours.linkedin.friday_end", ""),
        ("hours.linkedin.reply_start", "09:00"),
        ("hours.linkedin.reply_end", "21:00"),
        ("hours.linkedin.holidays", "01-01, 12-02"),
        ("gaps.linkedin_invite.min", "3"),
        ("gaps.linkedin_invite.max", "10"),
        ("hours.whatsapp.mode", "default"),
    ]
    r = admin_client.post(
        f"/campaigns/{camp_id}/limits", content=_encode(data), headers=_FORM, follow_redirects=False
    )
    assert r.status_code == 303
    with factory() as s:
        camp = s.get(Campaign, camp_id)
        assert camp.options["limits"] == {
            "hours": {
                "linkedin": {
                    "days": [0, 1, 2, 3, 4, 5],
                    "first": ["10:00", "17:00"],
                    "friday_end": "none",
                    "reply": ["09:00", "21:00"],
                    "holidays": ["01-01", "12-02"],
                }
            },
            "gaps": {"linkedin_invite": [180, 600]},
        }
        assert s.scalars(select(Event).where(Event.type == "campaign.limits_changed")).one()
    r = post(
        admin_client,
        f"/campaigns/{camp_id}/limits",
        {"hours.linkedin.mode": "default"},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 303
    with factory() as s:
        assert s.get(Campaign, camp_id).options["limits"] == {"gaps": {"linkedin_invite": [180, 600]}}


def test_member_cannot_change_limits(member_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    page = member_client.get(f"/campaigns/{camp_id}").text
    assert "Sending limits" in page and "Only an admin can change these." in page
    assert "Save account settings" not in page
    token = get_csrf(member_client, f"/campaigns/{camp_id}")
    r1 = member_client.post(
        f"/accounts/{acc_id}/limits", data={"csrf_token": token, "mode": "full"}, follow_redirects=False
    )
    r2 = member_client.post(
        f"/campaigns/{camp_id}/limits",
        data={"csrf_token": token, "linkedin_max_unanswered": "3"},
        follow_redirects=False,
    )
    assert r1.status_code in (302, 303, 403) and r2.status_code in (302, 303, 403)
    with factory() as s:
        assert "limits" not in (s.get(SendingAccount, acc_id).config or {})
        assert "limits" not in (s.get(Campaign, camp_id).options or {})


def test_recommendations_are_shown(admin_client, factory) -> None:
    _acc_id, camp_id = _world(factory)
    page = admin_client.get(f"/campaigns/{camp_id}").text
    card = page[page.index('id="sending-limits"') :]
    fields = card.count('class="field lim-field')
    hours_blocks = card.count('class="field lim-hours')
    assert fields > 0 and hours_blocks == 3  # no brief yet: every channel
    # one "Recommended:" per field, per hours block, the reads block and the account's mode
    assert card.count("Recommended:") == fields + hours_blocks + 1 + 1
    assert "Recommended: Warm-up" in card  # connected today: a new account
    assert "Recommended: 1 - one message, then wait for an answer." in card


def test_accounts_page_has_the_mode_control(admin_client, factory) -> None:
    acc_id, _camp_id = _world(factory)
    page = admin_client.get("/accounts").text
    assert 'action="/accounts/limits"' in page and 'name="mode" value="full"' in page
    assert "Also used by:" in page and "DubiCars invites" in page


_FORM = {"content-type": "application/x-www-form-urlencoded"}


def _encode(pairs: list[tuple[str, str]]) -> str:
    from urllib.parse import urlencode

    return urlencode(pairs)


# ------------------------------------------------------------------ fix round 1 (owner review, 13 Dec 2026)


def _inbox(factory) -> str:
    with factory() as s:
        pool = AccountPool(channel="email", name="Email pool")
        s.add(pool)
        s.flush()
        acc = SendingAccount(
            pool_id=pool.id,
            channel="email",
            provider="own_smtp",
            address="ali@paralax.si",
            display_name="Ali",
            status="active",
            current_daily_volume=25,
        )
        s.add(acc)
        s.commit()
        return acc.id


def _card(html: str) -> str:
    return html[html.index('id="sending-limits"') :]


def test_email_reasons_are_about_email_and_there_is_no_email_gap(admin_client, factory) -> None:
    _acc_id, camp_id = _world(factory)
    _inbox(factory)
    card = _card(admin_client.get(f"/campaigns/{camp_id}").text)
    inbox = card[card.index("ali@paralax.si") :]
    inbox = inbox[: inbox.index("</form>")]
    assert "every email from this inbox counts" in inbox
    assert "profile read" not in inbox and "requests" not in inbox
    assert "Minutes between emails" not in card and "gaps.email" not in card


def test_defaults_never_warn_only_stored_values_do(admin_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    _inbox(factory)
    card = _card(admin_client.get(f"/campaigns/{camp_id}").text)
    assert 'class="warn-text"' not in card  # nothing set: no warning, even on an inbox connected today
    with factory() as s:
        acc = s.get(SendingAccount, acc_id)
        acc.config = {"limits": {"mode": "full", "invites_per_week": 120}}
        camp = s.get(Campaign, camp_id)
        camp.options = {"limits": {"whatsapp_per_person_day": 3}}
        s.commit()
    card = _card(admin_client.get(f"/campaigns/{camp_id}").text)
    assert "Full sending on an account connected" in card
    assert "120 invitations a week is above LinkedIn" in card
    assert "3 WhatsApp messages a day to one person reads as spam." in card
    assert "invitations a day is above" not in card  # its default (25) is not a value the owner set


def test_unparseable_digits_are_a_field_error_not_a_crash(admin_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    r = post(
        admin_client,
        f"/accounts/{acc_id}/limits",
        {"invites_per_day": "²", "back": f"/campaigns/{camp_id}"},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 422 and "Enter a whole number, 0 or more." in r.text
    token = get_csrf(admin_client, f"/campaigns/{camp_id}")
    data = [
        ("csrf_token", token),
        ("whatsapp_per_person_day", "²"),
        ("gaps.whatsapp.min", "³"),
        ("gaps.whatsapp.max", "5"),
        ("hours.whatsapp.mode", "custom"),
        ("hours.whatsapp.days", "²"),
        ("hours.whatsapp.days", "0"),
        ("hours.whatsapp.first_start", "²:00"),
        ("hours.whatsapp.first_end", "18:00"),
        ("hours.whatsapp.reply_start", "09:00"),
        ("hours.whatsapp.reply_end", "21:00"),
        ("hours.whatsapp.holidays", "0²-01"),
    ]
    r = admin_client.post(
        f"/campaigns/{camp_id}/limits", content=_encode(data), headers=_FORM, follow_redirects=False
    )
    assert r.status_code == 422
    assert "Enter a whole number, 0 or more." in r.text and "Enter a start and an end as HH:MM." in r.text
    with factory() as s:
        assert "limits" not in (s.get(SendingAccount, acc_id).config or {})
        assert "limits" not in (s.get(Campaign, camp_id).options or {})


def test_ids_are_unique_with_several_accounts(admin_client, factory) -> None:
    _acc_id, camp_id = _world(factory)
    _inbox(factory)
    for path in (f"/campaigns/{camp_id}", "/accounts"):
        ids = re.findall(r'\sid="([^"]+)"', admin_client.get(path).text)
        assert len(ids) == len(set(ids)), [i for i in ids if ids.count(i) > 1]


def test_automatic_mode_removes_the_stored_mode(admin_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    with factory() as s:
        s.get(SendingAccount, acc_id).config = {"limits": {"mode": "full", "pending_max": 120}}
        s.commit()
    page = admin_client.get(f"/campaigns/{camp_id}").text
    assert "Automatic (warm-up while new, then full)" in page
    r = post(
        admin_client,
        f"/accounts/{acc_id}/limits",
        {"mode": "", "back": f"/campaigns/{camp_id}"},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 303
    with factory() as s:
        assert s.get(SendingAccount, acc_id).config["limits"] == {"pending_max": 120}


def test_saving_both_forms_unchanged_stores_nothing(admin_client, factory) -> None:
    acc_id, camp_id = _world(factory)
    account_form = {f: "" for f in cl.ACCOUNT_FIELDS["linkedin"]}
    r = post(
        admin_client,
        f"/accounts/{acc_id}/limits",
        {**account_form, "mode": "", "back": f"/campaigns/{camp_id}"},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 303
    token = get_csrf(admin_client, f"/campaigns/{camp_id}")
    data = [("csrf_token", token), ("reads.mode", "default")]
    for ch in cl.CHANNELS:
        data += [(f"hours.{ch}.mode", "default"), (f"hours.{ch}.first_start", "09:00")]
    data += [
        (k, "") for k in ("whatsapp_per_person_day", "whatsapp_max_unanswered", "linkedin_max_unanswered")
    ]
    data += [("gaps.whatsapp.min", ""), ("gaps.whatsapp.max", "")]
    r = admin_client.post(
        f"/campaigns/{camp_id}/limits", content=_encode(data), headers=_FORM, follow_redirects=False
    )
    assert r.status_code == 303
    with factory() as s:
        assert "limits" not in (s.get(SendingAccount, acc_id).config or {})
        assert "limits" not in (s.get(Campaign, camp_id).options or {})
        changed = ("sending_account.limits_changed", "campaign.limits_changed")
        assert not s.scalars(select(Event).where(Event.type.in_(changed))).all()


# ------------------------------------------------------------- final review (13 Dec 2026): per-campaign share


def test_campaign_per_day_share_is_shown_saved_and_cleared(admin_client, factory) -> None:
    _acc_id, camp_id = _world(factory)
    card = _card(admin_client.get(f"/campaigns/{camp_id}").text)
    for ch in cl.CHANNELS:
        assert f'name="per_day.{ch}"' in card  # no brief yet: every channel
    assert "its share of the account&#39;s day; the account&#39;s own numbers still cap the total" in card
    assert "Recommended: 25 - its share" in card and "Recommended: 20 - its share" in card
    assert "Recommended: empty (no share) - its share" in card  # email: no "Emails a week" on a brief
    token = get_csrf(admin_client, f"/campaigns/{camp_id}")
    r = admin_client.post(
        f"/campaigns/{camp_id}/limits",
        data={"csrf_token": token, "use_recommended": "linkedin"},
    )
    assert r.status_code == 200 and _input_value(r.text, "per_day.linkedin") == "25"
    r = post(
        admin_client,
        f"/campaigns/{camp_id}/limits",
        {"per_day.linkedin": "3", "per_day.whatsapp": "", "per_day.email": "x"},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 422 and "Enter a whole number, 0 or more." in r.text
    r = post(
        admin_client,
        f"/campaigns/{camp_id}/limits",
        {"per_day.linkedin": "3", "per_day.whatsapp": ""},
        page=f"/campaigns/{camp_id}",
    )
    assert r.status_code == 303
    with factory() as s:
        camp = s.get(Campaign, camp_id)
        assert camp.options["limits"] == {"per_day": {"linkedin": 3}}
        assert cl.campaign_limits(camp).per_day == {"linkedin": 3, "whatsapp": None, "email": None}
    page = f"/campaigns/{camp_id}"
    r = post(admin_client, f"/campaigns/{camp_id}/limits", {"per_day.linkedin": ""}, page=page)
    assert r.status_code == 303
    with factory() as s:
        assert "limits" not in (s.get(Campaign, camp_id).options or {})


def test_send_only_campaign_keeps_its_own_per_day(admin_client, factory) -> None:
    _world(factory)
    with factory() as s:
        b = s.scalars(select(Campaign).where(Campaign.name == "DubiCars invites")).one()
        b_id = b.id
        b.options = {**b.options, "limits": {"per_day": {"linkedin": 2}}}  # hand-stored: still ignored
        s.commit()
        assert cl.campaign_limits(s.get(Campaign, b_id)).per_day["linkedin"] is None
    page = admin_client.get(f"/campaigns/{b_id}").text
    assert 'id="sending-limits"' in page and 'name="per_day.linkedin"' not in page
