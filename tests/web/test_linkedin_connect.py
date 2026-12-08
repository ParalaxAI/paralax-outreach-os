"""Accounts → "Connect LinkedIn" (owner, 30 Nov 2026): pick the LinkedIn account linked in Unipile and
register it from the dashboard; admins only; only accounts Unipile actually lists; never twice."""

from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import Event, SendingAccount
from tests.web.helpers import post

PATH = "/accounts/connect-linkedin"


class FakeUnipile:
    def __init__(self, accounts=None, fail: bool = False) -> None:
        self.accounts = accounts if accounts is not None else []
        self.fail = fail

    def list_accounts(self):
        if self.fail:
            raise RuntimeError("down")
        return self.accounts


LI = {"id": "acc_li1", "name": "Harman Manik", "provider": "linkedin", "status": "running"}
WA = {"id": "acc_wa1", "name": "Some WhatsApp", "provider": "whatsapp", "status": "running"}


def test_admin_connects_the_linkedin_account_from_unipile(app, admin_client, factory) -> None:
    app.state.unipile = FakeUnipile([LI, WA])
    page = admin_client.get(PATH).text
    assert "Harman Manik" in page and "Some WhatsApp" not in page  # LinkedIn accounts only
    r = post(
        admin_client,
        PATH,
        {
            "ref": "acc_li1",
            "display_name": "Harman Manik",
            "handle": "https://www.linkedin.com/in/harman-manik/",
            "role": "send_read",
        },
        page=PATH,
    )
    assert r.status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount).where(SendingAccount.channel == "linkedin")).one()
        assert (acc.provider, acc.provider_account_ref, acc.address) == ("unipile", "acc_li1", "harman-manik")
        assert acc.config["roles"] == ["send", "read"] and acc.current_daily_volume == 60
        assert s.scalars(select(Event).where(Event.type == "account.connected")).one()
    again = admin_client.get(PATH).text
    assert "Every LinkedIn account in your Unipile workspace is already connected" in again
    assert "Connect LinkedIn" in admin_client.get("/accounts").text


def test_only_an_account_unipile_lists_can_be_added_and_never_twice(app, admin_client, factory) -> None:
    app.state.unipile = FakeUnipile([LI])
    form = {"ref": "acc_forged", "display_name": "X Y", "handle": "x", "role": "send_read"}
    r = post(admin_client, PATH, form, page=PATH)
    assert r.status_code == 400 and "Pick one of the LinkedIn accounts" in r.text
    ok = {**form, "ref": "acc_li1", "handle": "harman"}
    assert post(admin_client, PATH, ok, page=PATH).status_code == 303
    r = post(admin_client, PATH, ok, page=PATH)
    assert r.status_code == 400
    with factory() as s:
        assert len(s.scalars(select(SendingAccount).where(SendingAccount.channel == "linkedin")).all()) == 1


def test_a_new_unipile_workspace_moves_the_same_account_to_its_new_id(app, admin_client, factory) -> None:
    """Owner, 8 Dec 2026: Unipile bought on a different account. The same LinkedIn profile, linked again in
    the new workspace, keeps its Paralax account (warm-up, counters, history) under the new Unipile id; the
    chats already on it are recorded as not ours again before anything is read."""
    app.state.unipile = FakeUnipile([LI])
    form = {"ref": "acc_li1", "display_name": "Harman Manik", "handle": "harman-manik", "role": "send_read"}
    assert post(admin_client, PATH, form, page=PATH).status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount).where(SendingAccount.channel == "linkedin")).one()
        acc_id, warmup = acc.id, acc.health["linkedin_warmup_from"]
        acc.health = {**acc.health, "foreign_snapshot_at": "2026-12-01T09:00:00+00:00"}
        s.commit()

    app.state.unipile = FakeUnipile([{**LI, "id": "acc_new9"}])  # the old workspace is gone
    assert "Harman Manik" in admin_client.get(PATH).text
    r = post(admin_client, PATH, {**form, "ref": "acc_new9"}, page=PATH)
    assert r.status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount).where(SendingAccount.channel == "linkedin")).one()
        assert (acc.id, acc.provider_account_ref, acc.address) == (acc_id, "acc_new9", "harman-manik")
        assert acc.health["linkedin_warmup_from"] == warmup and "foreign_snapshot_at" not in acc.health
        assert s.scalars(select(Event).where(Event.type == "account.relinked")).one()


def test_an_account_still_listed_under_its_old_id_is_never_moved(app, admin_client, factory) -> None:
    app.state.unipile = FakeUnipile([LI])
    form = {"ref": "acc_li1", "display_name": "Harman Manik", "handle": "harman-manik", "role": "send_read"}
    assert post(admin_client, PATH, form, page=PATH).status_code == 303
    app.state.unipile = FakeUnipile([LI, {**LI, "id": "acc_dup2"}])  # both ids live: refuse, don't guess
    r = post(admin_client, PATH, {**form, "ref": "acc_dup2"}, page=PATH)
    assert r.status_code == 400 and "already connected" in r.text
    with factory() as s:
        acc = s.scalars(select(SendingAccount).where(SendingAccount.channel == "linkedin")).one()
        assert acc.provider_account_ref == "acc_li1"


def test_a_profile_link_is_needed_when_unipile_shows_no_handle(app, admin_client) -> None:
    app.state.unipile = FakeUnipile([LI])
    r = post(admin_client, PATH, {"ref": "acc_li1", "display_name": "Harman", "handle": ""}, page=PATH)
    assert r.status_code == 400 and "LinkedIn profile link" in r.text


def test_plain_words_when_unipile_is_missing_or_down(app, admin_client, monkeypatch) -> None:
    monkeypatch.setenv("UNIPILE_API_KEY", "")
    monkeypatch.setenv("UNIPILE_DSN", "")
    app.state.unipile = None
    assert "Unipile isn&#39;t set up on this server yet" in admin_client.get(PATH).text or (
        "Unipile isn't set up on this server yet" in admin_client.get(PATH).text
    )
    app.state.unipile = FakeUnipile(fail=True)
    assert "can&#39;t be reached" in admin_client.get(PATH).text or "can't be reached" in admin_client.get(
        PATH
    ).text


def test_members_cannot_connect(app, member_client) -> None:
    app.state.unipile = FakeUnipile([LI])
    assert member_client.get(PATH).status_code in (302, 303, 403)
