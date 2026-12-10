"""One LinkedIn profile, two accounts (owner, 10 Dec 2026, D3): Connect LinkedIn moves the old account to the
new Unipile id when the old id is refused (401/403/404), matches the profile by handle or LinkedIn member id,
and admins can merge a duplicate row into the one to keep (history and the old warm-up date kept)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from paralax.alerts.service import raise_alert
from paralax.db.models import Alert, Event, Lead, Message, SendingAccount
from paralax.orchestrator.errors import ChannelProblem
from paralax.services.linkedin_connect import merge_accounts
from tests.integration import send_only_world as w
from tests.web.fakes import Recorder
from tests.web.helpers import post

PATH = "/accounts/connect-linkedin"


@pytest.fixture
def fakes():
    """The real alerts and evidence modules here (the shared web fakes stand in for older collaborators)."""
    return Recorder()
LI = {"id": "acc_old1", "name": "Harman Manik", "provider": "linkedin", "status": "running"}


class FakeUnipile:
    def __init__(self, accounts, refused=()) -> None:
        self.accounts, self.refused = accounts, set(refused)

    def list_accounts(self):
        return self.accounts

    def get_account(self, ref):
        if ref in self.refused:
            raise ChannelProblem(f"unipile v2 GET /accounts/{ref} -> 401", account_id=ref)
        return {"id": ref, "status": "OK"}


def _connect(app, admin_client, accounts, *, ref, handle="harman-manik", refused=()):
    app.state.unipile = FakeUnipile(accounts, refused)
    form = {"ref": ref, "display_name": "Harman Manik", "handle": handle, "role": "send_read"}
    return post(admin_client, PATH, form, page=PATH)


def test_old_id_refused_by_unipile_moves_to_the_new_id(app, admin_client, factory, clock) -> None:
    assert _connect(app, admin_client, [LI], ref="acc_old1").status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount)).one()
        acc_id, warm = acc.id, acc.health["linkedin_warmup_from"]
        acc.status, acc.health = "paused", {**acc.health, "reason": "disconnected"}  # paused by Paralax
        raise_alert(
            s,
            severity="critical",
            kind="sending_paused",
            dedupe_key=f"sending_paused:{acc.id}",
            subject="x",
            clock=clock,
        )
        s.commit()
    # Unipile still lists the old id, but refuses it (401): the old row moves to the new id
    new = {**LI, "id": "acc_new2"}
    r = _connect(app, admin_client, [LI, new], ref="acc_new2", refused={"acc_old1"})
    assert r.status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount)).one()
        assert (acc.id, acc.provider_account_ref, acc.status) == (acc_id, "acc_new2", "active")
        assert acc.health["linkedin_warmup_from"] == warm
        assert all(a.resolved_at is not None for a in s.scalars(select(Alert)))
        assert s.scalars(select(Event).where(Event.type == "account.relinked")).one().payload["reactivated"]


def test_same_member_id_under_a_new_handle_is_the_same_profile(app, admin_client, factory) -> None:
    old = {**LI, "connection_params": {"im": {"id": "ACoAAharman", "publicIdentifier": "harman-manik"}}}
    assert _connect(app, admin_client, [old], ref="acc_old1").status_code == 303
    new = {
        **LI,
        "id": "acc_new3",
        "connection_params": {"im": {"id": "ACoAAharman", "publicIdentifier": "harmanmanik"}},
    }
    r = _connect(app, admin_client, [new], ref="acc_new3", handle="harmanmanik")
    assert r.status_code == 303
    with factory() as s:
        acc = s.scalars(select(SendingAccount)).one()
        assert acc.provider_account_ref == "acc_new3" and acc.config["linkedin_provider_id"] == "ACoAAharman"


def test_a_working_old_id_is_still_refused(app, admin_client, factory) -> None:
    assert _connect(app, admin_client, [LI], ref="acc_old1").status_code == 303
    r = _connect(app, admin_client, [LI, {**LI, "id": "acc_dup"}], ref="acc_dup")
    assert r.status_code == 400 and "already connected" in r.text


def test_admin_merges_the_duplicate_into_the_old_row(app, admin_client, factory, clock, tmp_path) -> None:
    """The live case: the old row (paused, old Unipile id, 401 alert) and a new active row (harmanmanik)."""
    with factory() as s:
        world = w.make_world(s, clock)
        old = s.get_one(SendingAccount, world.account_id)
        old_warm = old.health["linkedin_warmup_from"]
        old.status, old.provider_account_ref = "paused", "acc_old1"
        raise_alert(
            s,
            severity="critical",
            kind="sending_paused",
            dedupe_key=f"sending_paused:{old.id}",
            subject="x",
            clock=clock,
        )
        new = SendingAccount(
            pool_id=old.pool_id,
            channel="linkedin",
            provider="fake",
            address="harmanmanik",
            display_name="Harman Manik",
            provider_account_ref="acc_new9",
            status="active",
            current_daily_volume=60,
            health={"linkedin_warmup_from": (clock.now() - timedelta(days=1)).isoformat()},
        )
        s.add(new)
        s.flush()
        new_id = new.id
        w.upload(s, clock, world, "l.csv", w.csv_bytes(w.person_rows(2)), blob_dir=str(tmp_path))
        for m in s.scalars(select(Message)):
            m.sending_account_id = new.id
        camp = s.get_one(w.Campaign, world.campaign_id)
        camp.options = {**camp.options, "send_only": {**camp.options["send_only"], "account_id": new.id}}
        s.commit()

    assert "Merge into" in admin_client.get("/accounts").text
    r = admin_client.get("/accounts/merge?address=harmanmanik", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/accounts/{new_id}/merge"
    page = admin_client.get(f"/accounts/{new_id}/merge").text
    assert "harman-sendonly" in page and "keeps its own warm-up start date" in page
    r = post(admin_client, f"/accounts/{new_id}/merge", {"into": world.account_id}, page="/accounts")
    assert r.status_code == 303
    with factory() as s:
        assert s.get_one(SendingAccount, new_id).status == "active"  # no MERGE typed: nothing moved
    r = post(
        admin_client,
        f"/accounts/{new_id}/merge",
        {"into": world.account_id, "confirm": "MERGE"},
        page="/accounts",
    )
    assert r.status_code == 303
    with factory() as s:
        kept, gone = s.get_one(SendingAccount, world.account_id), s.get_one(SendingAccount, new_id)
        assert (kept.provider_account_ref, kept.address, kept.status) == ("acc_new9", "harmanmanik", "active")
        assert kept.health["linkedin_warmup_from"] == old_warm  # the OLD row's warm-up start
        assert (
            gone.status == "retired"
            and gone.health["merged_into"] == kept.id
            and gone.provider_account_ref == ""
        )
        assert {m.sending_account_id for m in s.scalars(select(Message))} == {kept.id}
        camp = s.get_one(w.Campaign, world.campaign_id)
        assert camp.options["send_only"]["account_id"] == kept.id
        assert all(a.resolved_at is not None for a in s.scalars(select(Alert)))
        assert len(s.scalars(select(Event).where(Event.type == "account.merged")).all()) == 2
        assert s.scalars(select(Lead)).first() is not None  # nothing deleted


def test_merge_refusals_and_members(app, member_client, factory, clock) -> None:
    with factory() as s:
        world = w.make_world(s, clock)
        acc = s.get_one(SendingAccount, world.account_id)
        try:
            merge_accounts(s, keep=acc, drop=acc, clock=clock, user_id="u")
        except ValueError as exc:
            assert "different account" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("merging an account into itself must be refused")
        s.commit()
    assert member_client.get(f"/accounts/{world.account_id}/merge").status_code in (302, 303, 403)
