""""Make all videos" in the WhatsApp sample approval: the count, and ``/video?batch=<id>`` walking the owner's
browser through each message that still needs its video, then back to the approval."""

from __future__ import annotations

import io
import json
import re

import pytest
from sqlalchemy import select

from paralax.core.config import Settings
from paralax.db.models import Message
from paralax.web.app import create_app
from tests.guardrails.builders import build_world
from tests.web.helpers import csrf_of

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


@pytest.fixture
def app(factory, clock, fakes, tmp_path):
    settings = Settings(
        paralax_env="test",
        secret_key="test-secret-key-not-for-prod",  # noqa: S106
        blob_dir=str(tmp_path / "blobs"),
        video_assets_dir=str(tmp_path / "assets"),
    )
    return create_app(factory=factory, settings=settings, clock=clock)


@pytest.fixture
def batch(factory, clock):
    """A drafting WhatsApp batch with two ticked messages (no MP4 yet) and a sample approval."""
    from paralax.services.batches import request_sample_approval

    with factory() as s:
        w = build_world(s, clock, channel="whatsapp")
        w.batch.status = "drafting"
        w.message.status = "checked"
        second = Message(
            lead_id=w.other_lead.id,
            channel="whatsapp",
            direction="out",
            body="Hi Omar, Ali from Paralax. Want to see it?",
            batch_id=w.batch.id,
            is_first_touch=True,
            status="checked",
        )
        s.add(second)
        s.flush()
        for m in (w.message, second):
            m.video_enabled, m.video_template = True, "car"
        request_sample_approval(s, w.batch, requested_by="pipeline", clock=clock)
        s.commit()
        return {"id": w.batch.id, "messages": [w.message.id, second.id]}


def _cfg(page: str) -> dict:
    return json.loads(re.search(r'id="pcfg">(.*?)</script>', page, re.S).group(1))


def test_the_approval_shows_how_many_videos_are_made_and_make_all(member_client, batch) -> None:
    page = member_client.get("/approvals?kind=message_sample").text
    assert "0 of 2 WhatsApp videos made" in page
    assert f"/video?batch={batch['id']}&amp;auto=1" in page and "Make all videos" in page


def test_the_batch_maker_walks_through_each_missing_video(member_client, batch) -> None:
    r = member_client.get(f"/video?batch={batch['id']}&auto=1")
    assert r.status_code == 200 and "batchBar" in r.text
    assert "unsafe-inline" in r.headers["content-security-policy"]  # the maker's own policy
    cfg = _cfg(r.text)
    assert cfg["message_id"] in batch["messages"] and cfg["batch"]["total"] == 2
    assert cfg["batch"]["position"] == 1 and cfg["batch"]["auto"] is True
    assert cfg["batch"]["auto_url"] == f"/video?batch={batch['id']}&auto=1"
    assert cfg["return_to"] == "/approvals?kind=message_sample"

    token = csrf_of(member_client.get("/approvals").text)
    up = member_client.post(
        f"/video/upload/{cfg['message_id']}",
        headers={"x-csrf-token": token},
        data={"template": "car"},
        files={"file": ("video.mp4", io.BytesIO(MP4), "video/mp4")},
    )
    assert up.status_code == 200 and up.json()["ok"]

    nxt = _cfg(member_client.get(cfg["batch"]["auto_url"]).text)
    assert nxt["message_id"] != cfg["message_id"] and nxt["message_id"] in batch["messages"]
    assert nxt["batch"]["made"] == 1 and nxt["batch"]["position"] == 2

    # skipping the last one ends the round back at the approval (it is still held at send)
    done = member_client.get(nxt["batch"]["skip_url"], follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"] == "/approvals?kind=message_sample"
    page = member_client.get("/approvals?kind=message_sample").text
    assert "1 of 2 WhatsApp videos made" in page


def test_when_every_video_is_made_the_batch_link_goes_back_to_the_approval(
    member_client, batch, factory
) -> None:
    with factory() as s:
        for m in s.scalars(select(Message).where(Message.id.in_(batch["messages"]))):
            m.video_file = "video/ab/" + "0" * 64
        s.commit()
    r = member_client.get(f"/video?batch={batch['id']}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/approvals?kind=message_sample"
    page = member_client.get("/approvals?kind=message_sample").text
    assert "2 of 2 WhatsApp videos made" in page and "All made." in page
    assert "Make all videos</a>" not in page


def test_an_unknown_batch_is_404(member_client) -> None:
    assert member_client.get("/video?batch=nope").status_code == 404
