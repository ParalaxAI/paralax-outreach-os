"""The integrated video maker: ``/video``, its assets, the upload, and the owner's tick in the approval."""

from __future__ import annotations

import io
import json
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paralax.core.config import Settings
from paralax.db.models import Event, Message
from paralax.web.app import create_app
from tests.guardrails.builders import build_world
from tests.web.helpers import csrf_of

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


@pytest.fixture
def app(factory, clock, fakes, tmp_path):
    assets = tmp_path / "assets"
    (assets / "w" / "pkg").mkdir(parents=True)
    (assets / "dealer720.mp4").write_bytes(MP4)
    settings = Settings(
        paralax_env="test",
        secret_key="test-secret-key-not-for-prod",  # noqa: S106
        blob_dir=str(tmp_path / "blobs"),
        video_assets_dir=str(assets),
    )
    return create_app(factory=factory, settings=settings, clock=clock)


@pytest.fixture
def wa_message(factory, clock):
    with factory() as s:
        w = build_world(s, clock, channel="whatsapp")
        s.commit()
        return w.message.id


def _csrf(client: TestClient) -> str:
    return csrf_of(client.get("/approvals").text)


def test_the_video_maker_needs_a_login(client) -> None:
    r = client.get("/video", follow_redirects=False)
    assert r.status_code in (303, 307) and "/login" in r.headers["location"]
    assert client.get("/video-tool/dealer720.mp4", follow_redirects=False).status_code in (303, 307)


def test_the_maker_opens_with_the_company_and_the_category_video(member_client, wa_message, factory) -> None:
    r = member_client.get(f"/video?message={wa_message}")
    assert r.status_code == 200
    cfg = json.loads(re.search(r'id="pcfg">(.*?)</script>', r.text, re.S).group(1))
    assert cfg["message_id"] == wa_message and cfg["company"] and cfg["csrf"]
    assert cfg["return_to"].startswith("/approvals")
    # its own policy: same-origin only (everything vendored), no CDN and no outside fonts
    csp = r.headers["content-security-policy"]
    assert "'self'" in csp and "cdn." not in csp and "googleapis" not in csp
    assert "googleapis" not in r.text and "jsdelivr" not in r.text


def test_a_company_name_cannot_break_out_of_the_page(member_client) -> None:
    r = member_client.get("/video", params={"company": "</script><script>alert(1)</script>"})
    assert "</script><script>alert(1)" not in r.text


def test_assets_are_served_from_the_assets_folder_and_the_vendored_code(member_client) -> None:
    ok = member_client.get("/video-tool/dealer720.mp4")
    assert ok.status_code == 200 and ok.content == MP4
    assert member_client.get("/video-tool/mp4-muxer.js").status_code == 200
    assert member_client.get("/video-tool/fonts/inter.css").status_code == 200
    world = member_client.get("/video-tool/w/world.html")
    assert world.status_code == 200 and world.headers["x-frame-options"] == "SAMEORIGIN"
    assert "googleapis" not in world.text


@pytest.mark.parametrize(
    "path", ["../../../etc/passwd", "..%2f..%2fsecrets", "nope.mp4", "w/pkg/missing.json"]
)
def test_missing_files_and_path_tricks_are_404(member_client, path: str) -> None:
    assert member_client.get(f"/video-tool/{path}").status_code == 404


def test_the_owner_ticks_the_video_in_the_approval(member_client, wa_message, factory) -> None:
    token = _csrf(member_client)
    r = member_client.post(
        f"/messages/{wa_message}/video",
        data={"enabled": "1", "template": "re", "csrf_token": token, "next": "/approvals"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    with factory() as s:
        m = s.get_one(Message, wa_message)
        assert m.video_enabled is True and m.video_template == "re"
        assert s.scalars(select(Event).where(Event.type == "message.video_ticked")).first() is not None
    member_client.post(
        f"/messages/{wa_message}/video", data={"csrf_token": token}, follow_redirects=False
    )  # unticked: no "enabled" field
    with factory() as s:
        assert s.get_one(Message, wa_message).video_enabled is False


def test_a_tick_needs_the_csrf_token(member_client, wa_message) -> None:
    r = member_client.post(f"/messages/{wa_message}/video", data={"enabled": "1"}, follow_redirects=False)
    assert r.status_code == 403


def test_an_exported_mp4_is_attached_to_the_message(member_client, wa_message, factory) -> None:
    token = _csrf(member_client)
    r = member_client.post(
        f"/video/upload/{wa_message}",
        headers={"x-csrf-token": token},
        files={"file": ("video.mp4", io.BytesIO(MP4), "video/mp4")},
        data={"template": "car", "company": "Falcon Demo Motors"},
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    with factory() as s:
        m = s.get_one(Message, wa_message)
        assert m.video_file.startswith("video/") and m.video_template == "car" and len(m.video_sha256) == 64


def test_a_file_that_is_not_an_mp4_is_refused(member_client, wa_message, factory) -> None:
    token = _csrf(member_client)
    r = member_client.post(
        f"/video/upload/{wa_message}",
        headers={"x-csrf-token": token},
        files={"file": ("video.mp4", io.BytesIO(b"<html>not a video</html>"), "video/mp4")},
    )
    assert r.status_code == 400 and "not an MP4" in r.json()["error"]
    with factory() as s:
        assert s.get_one(Message, wa_message).video_file == ""


def test_the_approval_page_shows_the_tick_and_the_maker_link(member_client, factory, clock) -> None:
    from paralax.services.batches import request_sample_approval

    with factory() as s:
        w = build_world(s, clock, channel="whatsapp")
        w.batch.status = "drafting"
        w.message.status = "checked"
        w.message.video_template = "car"
        request_sample_approval(s, w.batch, requested_by="pipeline", clock=clock)
        s.commit()
        mid = w.message.id
    page = member_client.get("/approvals?kind=message_sample").text
    assert "Send the video" in page and f"/messages/{mid}/video" in page
    assert f"/video?message={mid}" in page and "car-dealership video" in page
    assert "Make the video" in page
