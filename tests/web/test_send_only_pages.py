"""Send-only campaign pages (owner, 10 Dec 2026): create one, set its pace, upload a list in two steps
(preview, then add), start, pause, resume, and download the files that came with the list. Admins only."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from paralax.core.config import Settings
from paralax.db.models import AccountPool, Campaign, CampaignAttachment, Lead, Message, SendingAccount
from paralax.domain import send_only as so
from paralax.web.app import create_app
from tests.integration import send_only_world as w
from tests.web.fakes import Recorder
from tests.web.helpers import get_csrf, post


@pytest.fixture
def fakes():
    """The real evidence, suppression, queue and alerts modules (the send-only checks use them)."""
    return Recorder()


@pytest.fixture
def app(factory, clock, fakes, tmp_path):
    settings = Settings(
        paralax_env="test",
        secret_key="test-secret-key-not-for-prod",  # noqa: S106
        heartbeat_stale_seconds=120,
        blob_dir=str(tmp_path / "blobs"),
    )
    return create_app(factory=factory, settings=settings, clock=clock)


def _account(factory) -> str:
    with factory() as s:
        pool = AccountPool(channel="linkedin", name="LinkedIn pool", status="active")
        s.add(pool)
        s.flush()
        acc = SendingAccount(
            pool_id=pool.id,
            channel="linkedin",
            provider="fake",
            address="harman-web",
            display_name="Harman",
            provider_account_ref="fake-li-web",
            status="active",
            current_daily_volume=60,
            timezone="Asia/Dubai",
            health={"linkedin_warmup_from": "2026-09-01T00:00:00+00:00"},
        )
        s.add(acc)
        s.commit()
        return acc.id


def _create(client) -> str:
    form = {
        "name": "Dealers, December",
        "timezone": "Asia/Dubai",
        "target_countries": "AE",
        "kind": "send_only",
    }
    r = post(client, "/campaigns", form, page="/campaigns")
    assert r.status_code == 303
    return r.headers["location"].rsplit("/", 1)[-1]


def _upload(client, cid: str, filename: str, body: bytes):
    token = get_csrf(client, f"/campaigns/{cid}")
    return client.post(
        f"/campaigns/{cid}/send-only/upload",
        data={"csrf_token": token},
        files={"file": (filename, body, "application/octet-stream")},
        follow_redirects=False,
    )


def _settings(acc_id: str, **over) -> dict:
    form = {
        "account_id": acc_id,
        "per_day": "10",
        "days": ["mon", "tue", "wed", "thu", "fri"],
        "start": "09:00",
        "end": "18:00",
        "gap_min": "20",
        "gap_max": "40",
        "finish_by": "",
        "template": w.TEMPLATE,
        "note_max": "200",
    }
    form.update(over)
    return form


def test_create_set_upload_preview_add_start_pause_resume(admin_client, factory) -> None:
    acc_id = _account(factory)
    cid = _create(admin_client)
    with factory() as s:
        camp = s.get_one(Campaign, cid)
        assert so.is_send_only(camp) and camp.status == "draft"
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "At a glance" in page and "Upload" in page

    bad = post(
        admin_client,
        f"/campaigns/{cid}/send-only/settings",
        _settings(acc_id, per_day="40"),
        page=f"/campaigns/{cid}",
    )
    assert bad.status_code == 422 and "25" in bad.text
    ok = post(
        admin_client, f"/campaigns/{cid}/send-only/settings", _settings(acc_id), page=f"/campaigns/{cid}"
    )
    assert ok.status_code == 303
    with factory() as s:
        assert s.get_one(Campaign, cid).options["send_only"]["per_day"] == 10

    r = _upload(admin_client, cid, "people.csv", w.csv_bytes(w.person_rows(3)))
    assert r.status_code == 200 and "Add 3 people" in r.text
    with factory() as s:
        assert not s.scalars(select(Lead)).all()  # a preview adds nobody
        sha = s.get_one(Campaign, cid).options["send_only_upload_pending"]["sha"]
    stale = post(
        admin_client,
        f"/campaigns/{cid}/send-only/upload",
        {"action": "add", "pending": "x"},
        page=f"/campaigns/{cid}",
    )
    assert stale.status_code == 303
    with factory() as s:
        assert not s.scalars(select(Lead)).all()
    add = post(
        admin_client,
        f"/campaigns/{cid}/send-only/upload",
        {"action": "add", "pending": sha},
        page=f"/campaigns/{cid}",
    )
    assert add.status_code == 303
    with factory() as s:
        assert len(s.scalars(select(Lead)).all()) == 3
        assert {m.status for m in s.scalars(select(Message))} == {"draft"}
        assert "send_only_upload_pending" not in s.get_one(Campaign, cid).options

    no_tick = post(admin_client, f"/campaigns/{cid}/send-only/start", {}, page=f"/campaigns/{cid}")
    assert no_tick.status_code == 303
    with factory() as s:
        assert s.get_one(Campaign, cid).status == "draft"
    post(admin_client, f"/campaigns/{cid}/send-only/start", {"confirm_start": "on"}, page=f"/campaigns/{cid}")
    with factory() as s:
        assert s.get_one(Campaign, cid).status == "active"
        assert {m.status for m in s.scalars(select(Message))} == {"approved"}
    post(admin_client, f"/campaigns/{cid}/send-only/pause", {}, page=f"/campaigns/{cid}")
    with factory() as s:
        assert s.get_one(Campaign, cid).status == "paused"
    post(admin_client, f"/campaigns/{cid}/send-only/resume", {}, page=f"/campaigns/{cid}")
    with factory() as s:
        assert s.get_one(Campaign, cid).status == "active"
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "sami" in page.lower() and "Pause" in page


def test_testing_mode_note_and_no_brief_or_research(admin_client, factory, clock, users) -> None:
    from paralax.services.ops import set_go_live_hold

    cid = _create(admin_client)
    with factory() as s:
        set_go_live_hold(s, held=True, user=None, actor="test", clock=clock)
        s.commit()
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "Testing mode is on" in page
    r = post(admin_client, f"/campaigns/{cid}/import-companies", {}, page=f"/campaigns/{cid}")
    assert r.status_code in (303, 400, 409, 422)
    with factory() as s:
        from paralax.db.models import Job

        assert not s.scalars(select(Job).where(Job.kind == "research.start")).all()


def test_zip_attachments_download_for_admins_only(app, admin_client, factory) -> None:
    acc_id = _account(factory)
    cid = _create(admin_client)
    post(admin_client, f"/campaigns/{cid}/send-only/settings", _settings(acc_id), page=f"/campaigns/{cid}")
    body = w.zip_bytes({"list.csv": w.csv_bytes(w.person_rows(2)), "notes/who.md": b"# Who\n"})
    assert _upload(admin_client, cid, "bundle.zip", body).status_code == 200
    bad = _upload(admin_client, cid, "evil.zip", w.zip_bytes({"../x.csv": b"a"}))
    assert bad.status_code == 422 and "unsafe path" in bad.text
    with factory() as s:
        sha = s.get_one(Campaign, cid).options["send_only_upload_pending"]["sha"]
    post(
        admin_client,
        f"/campaigns/{cid}/send-only/upload",
        {"action": "add", "pending": sha},
        page=f"/campaigns/{cid}",
    )
    with factory() as s:
        att = s.scalars(select(CampaignAttachment)).one()
    r = admin_client.get(f"/campaigns/{cid}/attachments/{att.id}")
    assert r.status_code == 200 and r.content == b"# Who\n"
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"] == 'attachment; filename="who.md"'
    assert admin_client.get(f"/campaigns/{cid}/attachments/nope").status_code == 404


def test_members_cannot_change_or_download(app, member_client, factory, clock) -> None:
    with factory() as s:
        world = w.make_world(s, clock)
        s.commit()
    cid = world.campaign_id
    assert member_client.get(f"/campaigns/{cid}").status_code == 200  # members can look
    for path in ("settings", "start", "pause", "resume"):
        r = post(member_client, f"/campaigns/{cid}/send-only/{path}", {"confirm_start": "on"}, page="/")
        assert r.status_code in (302, 303, 403), path
    with factory() as s:
        assert s.get_one(Campaign, cid).status == "draft"
    r = _upload(member_client, cid, "people.csv", w.csv_bytes(w.person_rows(1)))
    assert r.status_code in (302, 303, 403)
    with factory() as s:
        assert not s.scalars(select(Lead)).all()
    assert member_client.get(f"/campaigns/{cid}/attachments/x").status_code in (302, 303, 403)
