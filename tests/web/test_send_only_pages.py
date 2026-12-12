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

    # owner, 12 Dec 2026 (campaign limits): above the account's 25 a day saves with a warning, no ceiling
    high = post(
        admin_client,
        f"/campaigns/{cid}/send-only/settings",
        _settings(acc_id, per_day="40"),
        page=f"/campaigns/{cid}",
    )
    assert high.status_code == 303
    with factory() as s:
        assert s.get_one(Campaign, cid).options["send_only"]["per_day"] == 40
    page = admin_client.get(f"/campaigns/{cid}").text
    assert "40 requests a day is above the account&#39;s 25 invitations a day" in page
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


def _with_activity(factory, clock, tmp_path) -> str:
    """A send-only campaign with two requests imported as sent, one of them accepted."""
    from datetime import UTC, datetime

    from paralax.db.models import ContactPoint

    with factory() as s:
        world = w.make_world(s, clock)
        rows = [[*r[:6], "Sent", "2026-11-02 10:00"] for r in w.person_rows(2)]
        w.upload(s, clock, world, "l.csv", w.csv_bytes(rows, [*w.HEADER, "Sent at"]), blob_dir=str(tmp_path))
        cp = s.scalars(
            select(ContactPoint).where(ContactPoint.value_normalized == "linkedin.com/in/person-000")
        ).one()
        cp.linkedin_connected_at = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)
        s.commit()
        return world.campaign_id


@pytest.mark.parametrize("who", ["admin_client", "member_client"])
def test_linkedin_analytics_page_for_any_signed_in_user(request, factory, clock, tmp_path, who) -> None:
    # Owner, 12 Dec 2026: the view lives on the Analytics page itself, not on a page under the campaign.
    client = request.getfixturevalue(who)
    cid = _with_activity(factory, clock, tmp_path)
    r = client.get(f"/analytics?kind=send&campaign={cid}")
    assert r.status_code == 200
    html = r.text
    assert "From request to meeting" in html and "Requests sent" in html and "Day by day" in html
    assert "Samiaa Haddad" in html and "Samiab Haddad" in html
    assert "(before, from the list)" in html
    assert ' style="' not in html and "<script>" not in html  # CSP: no inline styles or scripts
    r = client.get(f"/analytics?kind=send&campaign={cid}&stage=accepted")
    assert r.status_code == 200
    assert "Samiaa Haddad" in r.text and "Samiab Haddad" not in r.text
    # choosing the campaign alone picks its kind; the campaign page links to the Analytics page
    assert "From request to meeting" in client.get(f"/analytics?campaign={cid}").text
    assert f"/analytics?kind=send&campaign={cid}" in client.get(f"/campaigns/{cid}").text
    # the old address still works: it leads to the same view on the Analytics page
    r = client.get(f"/campaigns/{cid}/linkedin-analytics?stage=accepted", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/analytics?kind=send&campaign={cid}&stage=accepted"


def test_analytics_shows_the_two_kinds_of_campaign_apart(admin_client, factory, clock, tmp_path) -> None:
    """Owner, 12 Dec 2026: full campaigns by default; a switch to "Sending messages" campaigns, then a
    campaign of that kind. Each kind's totals leave the other kind out."""
    from paralax.db.models import Campaign

    cid = _with_activity(factory, clock, tmp_path)
    with factory() as s:
        full = Campaign(name="Full one", timezone="Asia/Dubai", target_countries=["AE"], status="active")
        s.add(full)
        s.commit()
        full_id = full.id
    page = admin_client.get("/analytics").text
    assert "Full campaigns (1)" in page and "Sending messages (already existing list) (1)" in page
    assert f'value="{full_id}"' in page and f'value="{cid}"' not in page  # only full campaigns to pick
    assert "From request to meeting" not in page
    assert "Accepted (LinkedIn requests)" not in page  # send-only requests are not in the full totals
    send = admin_client.get("/analytics?kind=send").text
    assert f'value="{cid}"' in send and f'value="{full_id}"' not in send
    assert "From request to meeting" in send
    assert ">Campaign</th>" in send  # several campaigns counted together: the people table says whose
    assert "Samiaa Haddad" in send


def test_linkedin_analytics_needs_sign_in_and_a_send_only_campaign(app, admin_client, factory, clock) -> None:
    from fastapi.testclient import TestClient

    with factory() as s:
        world = w.make_world(s, clock)
        s.commit()
    anon = TestClient(app)
    r = anon.get(f"/campaigns/{world.campaign_id}/linkedin-analytics", follow_redirects=False)
    assert r.status_code in (302, 303, 401)
    assert admin_client.get("/campaigns/nope/linkedin-analytics").status_code == 404


def test_the_settings_form_shows_the_campaigns_own_hours(admin_client, factory) -> None:
    """With ``limits.hours.linkedin`` set, the form is pre-filled with the campaign's own send-only days and
    hours, not the limits' overlay, so saving it never copies them over (fix round 1, Tasks 6+7 review)."""
    acc_id = _account(factory)
    cid = _create(admin_client)
    ok = post(
        admin_client, f"/campaigns/{cid}/send-only/settings", _settings(acc_id), page=f"/campaigns/{cid}"
    )
    assert ok.status_code == 303
    with factory() as s:
        camp = s.get_one(Campaign, cid)
        camp.options = {
            **camp.options,
            "limits": {"hours": {"linkedin": {"days": [5, 6], "first": ["08:00", "21:00"]}}},
        }
        s.commit()
    page = admin_client.get(f"/campaigns/{cid}").text
    assert 'name="start" min="08:00" max="21:00" value="09:00"' in page
    assert 'value="sat" checked' not in page and 'value="mon" checked' in page
