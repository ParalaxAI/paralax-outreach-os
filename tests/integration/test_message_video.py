"""A personalised video on a WhatsApp message: the owner's tick, the category choice, the send gates and the
provider call. The video is an MP4 sent as a video, never a link, and never unless ticked and made."""

from __future__ import annotations

import httpx
import pytest

from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.adapters.impl.waha import WahaClient, WahaWhatsApp
from paralax.adapters.impl.whatsapp_cloud import CloudClient, WhatsAppCloud
from paralax.orchestrator import chat_sends
from paralax.orchestrator.errors import Permanent
from paralax.orchestrator.gates.runner import run_send_gates
from paralax.services import message_video as mv
from paralax.storage.blobs import BlobStore
from tests.guardrails.builders import build_world

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64  # enough of a header to be an MP4


# ---------------------------------------------------------------- which video for which company


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (("Used car dealers", "Falcon Motors"), mv.CAR),
        (("Car dealerships",), mv.CAR),
        (("Real estate agencies", "Marina Realty"), mv.REAL_ESTATE),
        (("Property brokers",), mv.REAL_ESTATE),
        (("Dentists", "Smile Clinic"), ""),  # unclear: no suggestion rather than a wrong one
        ((None, None), ""),
        (("Auto Property Brokers",), mv.CAR),  # a car word wins over a generic property word
    ],
)
def test_the_video_kind_follows_the_category(names, expected) -> None:
    assert mv.template_for(*names) == expected


@pytest.mark.parametrize("key", ["car", "re", "w_local_glass", "w_ksa_none", "w_re_villa", "w_wa_lot"])
def test_known_kinds_are_valid(key: str) -> None:
    assert mv.valid_template(key)


@pytest.mark.parametrize("key", ["", "movie", "w_mars_glass", "../car", "w_re_castle"])
def test_unknown_kinds_are_refused(key: str) -> None:
    assert not mv.valid_template(key)


# ---------------------------------------------------------------- the tick and the upload


@pytest.fixture
def world(session, clock):
    w = build_world(session, clock, channel="whatsapp")
    w.message.is_first_touch = True
    session.flush()
    return w


@pytest.fixture
def blobs(tmp_path) -> BlobStore:
    return BlobStore(tmp_path / "blobs")


def test_nothing_is_attached_unless_the_owner_ticks(session, clock, world) -> None:
    report = run_send_gates(session, world.message, clock=clock)
    assert "compliance:whatsapp_first_touch_not_text_only" not in report.reasons()
    assert world.message.video_enabled is False and world.message.video_file == ""


def test_a_ticked_video_that_is_not_made_yet_sends_the_text_only(session, clock, world) -> None:
    # owner decision (21 Nov 2026): a video not made by send time does not hold the message
    mv.set_enabled(session, world.message, True, user_id=None, clock=clock, template="car")
    report = run_send_gates(session, world.message, clock=clock)
    assert "content:video_not_rendered" not in report.reasons()
    assert "compliance:whatsapp_first_touch_not_text_only" not in report.reasons()


def test_a_ticked_and_made_video_passes_the_first_message_rules(session, clock, world, blobs) -> None:
    mv.set_enabled(session, world.message, True, user_id=None, clock=clock, template="car")
    mv.attach(session, world.message, MP4, blobs=blobs, template="car", user_id=None, clock=clock)
    report = run_send_gates(session, world.message, clock=clock)
    assert "compliance:whatsapp_first_touch_not_text_only" not in report.reasons()
    assert "content:attachment_in_first_message" not in report.reasons()
    assert "content:video_not_rendered" not in report.reasons()


def test_a_video_is_never_sent_on_email(session, clock) -> None:
    w = build_world(session, clock, channel="email")
    w.message.video_enabled, w.message.video_file, w.message.is_first_touch = (
        True,
        "video/ab/" + "0" * 64,
        True,
    )
    session.flush()
    assert "content:video_channel_unsupported" in run_send_gates(session, w.message, clock=clock).reasons()
    with pytest.raises(mv.VideoError):
        mv.set_enabled(session, w.message, True, user_id=None, clock=clock)


def test_other_attachments_are_still_blocked_in_a_first_message(session, clock, world) -> None:
    report = run_send_gates(session, world.message, clock=clock, extras={"attachments": [{"kind": "pdf"}]})
    assert "compliance:whatsapp_first_touch_not_text_only" in report.reasons()
    assert "content:attachment_in_first_message" in report.reasons()


def test_only_a_real_mp4_under_16_mb_is_accepted(session, clock, world, blobs) -> None:
    with pytest.raises(mv.VideoError, match="not an MP4"):
        mv.attach(
            session,
            world.message,
            b"<html>nope</html>",
            blobs=blobs,
            template="car",
            user_id=None,
            clock=clock,
        )
    big = MP4 + b"\x00" * mv.MAX_BYTES
    with pytest.raises(mv.VideoError, match="16 MB"):
        mv.attach(session, world.message, big, blobs=blobs, template="car", user_id=None, clock=clock)
    with pytest.raises(mv.VideoError, match="Unknown"):
        mv.attach(session, world.message, MP4, blobs=blobs, template="movie", user_id=None, clock=clock)
    assert world.message.video_file == ""


def test_the_same_video_is_stored_once(session, clock, world, blobs) -> None:
    k1 = mv.attach(session, world.message, MP4, blobs=blobs, template="re", user_id=None, clock=clock)
    k2 = mv.attach(session, world.message, MP4, blobs=blobs, template="re", user_id=None, clock=clock)
    assert k1 == k2 and world.message.video_template == "re"
    assert mv.video_bytes(world.message, blobs) == MP4


def test_a_sent_message_cannot_change_its_video(session, clock, world, blobs) -> None:
    world.message.status = "sent"
    with pytest.raises(mv.VideoError, match="already been sent"):
        mv.set_enabled(session, world.message, True, user_id=None, clock=clock)
    with pytest.raises(mv.VideoError):
        mv.attach(session, world.message, MP4, blobs=blobs, template="car", user_id=None, clock=clock)


def test_a_tampered_stored_file_is_refused(session, clock, world, blobs) -> None:
    mv.attach(session, world.message, MP4, blobs=blobs, template="car", user_id=None, clock=clock)
    blobs.path_for(world.message.video_file).write_bytes(MP4 + b"changed")
    with pytest.raises(mv.VideoError, match="checksum"):
        mv.video_bytes(world.message, blobs)


# ---------------------------------------------------------------- the provider call


def test_the_prepared_call_carries_the_video_only_when_ticked(
    session, clock, world, blobs, monkeypatch
) -> None:
    monkeypatch.setattr(
        "paralax.core.config.get_settings", lambda: type("S", (), {"blob_dir": str(blobs.root)})()
    )
    assert chat_sends.prepare(session, world.message).video is None
    mv.attach(session, world.message, MP4, blobs=blobs, template="car", user_id=None, clock=clock)
    assert chat_sends.prepare(session, world.message).video is None  # made but not ticked
    mv.set_enabled(session, world.message, True, user_id=None, clock=clock)
    assert chat_sends.prepare(session, world.message).video == MP4


def test_a_ticked_video_not_made_goes_as_text_only(session, clock, world, blobs, monkeypatch) -> None:
    monkeypatch.setattr(
        "paralax.core.config.get_settings", lambda: type("S", (), {"blob_dir": str(blobs.root)})()
    )
    world.message.video_enabled = True
    assert chat_sends.prepare(session, world.message).video is None


def test_a_made_video_whose_file_is_gone_stops_the_send(session, clock, world, blobs, monkeypatch) -> None:
    monkeypatch.setattr(
        "paralax.core.config.get_settings", lambda: type("S", (), {"blob_dir": str(blobs.root)})()
    )
    world.message.video_enabled = True
    world.message.video_file = "video/ab/" + "0" * 64  # made once, but the stored file is missing
    with pytest.raises(Permanent, match="video not sent"):
        chat_sends.prepare(session, world.message)


def test_a_send_without_its_ticked_video_is_recorded(session, clock, world) -> None:
    from sqlalchemy import select

    from paralax.db.models import Event

    world.message.video_enabled = True
    chat_sends.after_confirmed_send(session, world.message, {"kind": "whatsapp", "chat_id": ""}, clock=clock)
    ev = session.scalars(
        select(Event).where(Event.entity_id == world.message.id, Event.type == "message.sent_without_video")
    ).one()
    assert ev.payload["reason"] == "video not made"


def test_the_fake_provider_records_a_video_send() -> None:
    fake = FakeChatProvider()
    fake.add_account("acc")
    call = chat_sends.ChatCall(
        "start_chat", "whatsapp", "whatsapp", "acc", "+971501234567", "Hi there", video=MP4
    )
    out = chat_sends.execute(fake, call)
    assert (
        len(fake.videos) == 1 and fake.videos[0][0] == "acc" and fake.videos[0][2:] == (len(MP4), "Hi there")
    )
    assert out["video_bytes"] == len(MP4)


def test_a_provider_that_cannot_send_video_is_a_permanent_stop() -> None:
    class TextOnly:
        def start_chat(self, *a, **k):  # type: ignore[no-untyped-def]
            raise AssertionError("must not fall back to text")

    call = chat_sends.ChatCall("start_chat", "whatsapp", "whatsapp", "acc", "+971501234567", "Hi", video=MP4)
    with pytest.raises(Permanent, match="cannot send a video"):
        chat_sends.execute(TextOnly(), call)


def test_waha_sends_the_mp4_as_a_video_file() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        import json

        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "true_971501234567@c.us_ABC"})

    client = WahaClient("http://waha", "key", transport=httpx.MockTransport(handler))
    sent = WahaWhatsApp(client).start_chat_video("paralax-971509999999", "+971501234567", MP4, "Hi there")
    assert seen["path"] == "/api/sendVideo"
    assert seen["body"]["chatId"] == "971501234567@c.us" and seen["body"]["caption"] == "Hi there"
    assert seen["body"]["file"]["mimetype"] == "video/mp4" and seen["body"]["file"]["data"]
    assert sent.message_id


def test_the_cloud_api_uploads_the_mp4_then_sends_it_by_media_id() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/media"):
            assert b"video/mp4" in request.content
            return httpx.Response(200, json={"id": "MEDIA1"})
        import json

        body = json.loads(request.content)
        assert body["type"] == "video" and body["video"] == {"id": "MEDIA1", "caption": "Hi there"}
        return httpx.Response(200, json={"messages": [{"id": "wamid.V1"}]})

    adapter = WhatsAppCloud(CloudClient("tok", transport=httpx.MockTransport(handler)))
    sent = adapter.start_chat_video("109", "+971501234567", MP4, "Hi there")
    assert [c[1].rsplit("/", 1)[-1] for c in calls] == ["media", "messages"] and sent.message_id == "wamid.V1"
