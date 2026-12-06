"""`paralax linkedin-test`: real LinkedIn tests go only to OWNER_TEST_LINKEDIN profiles, within small caps."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from paralax.core.clock import FrozenClock
from paralax.orchestrator import linkedin_owner_test as lt

pytestmark = pytest.mark.guardrail

ALLOWED = "https://www.linkedin.com/in/test-one/, https://www.linkedin.com/in/test-two"


class FakeUnipile:
    def __init__(self, distance: str = "", invitation: Any = None) -> None:
        self.distance, self.invitation = distance, invitation
        self.invites: list[tuple[str, str]] = []
        self.sent: list[str] = []
        self.chats: list[dict[str, Any]] = []
        self.msgs: dict[str, list[dict[str, Any]]] = {}

    def list_accounts(self) -> list[dict[str, Any]]:
        return [
            {"id": "acc_wa", "provider": "WHATSAPP", "name": "wa", "status": "running"},
            {"id": "acc_li", "provider": "LINKEDIN", "name": "Harman", "status": "running"},
        ]

    def get_user(self, slug: str, account_id: str) -> dict[str, Any]:
        return {
            "provider_id": f"ACo_{slug}",
            "first_name": "Test",
            "last_name": slug,
            "headline": "",
            "network_distance": self.distance,
            "invitation": self.invitation,
        }

    def send_invitation(self, account_id: str, provider_id: str, message: str = "") -> dict[str, Any]:
        self.invites.append((provider_id, message))
        return {"invitation_id": "inv1"}

    def list_chats(self, account_id: str, *, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return {"items": self.chats, "cursor": None}

    def find_user_chat(self, account_id: str, user_id: str) -> str | None:
        return next((c["id"] for c in self.chats if c.get("attendee_provider_id") == user_id), None)

    def list_messages(
        self, chat_id: str, *, account_id: str | None = None, limit: int = 50
    ) -> dict[str, Any]:
        return {"items": self.msgs.get(chat_id, [])}

    def start_chat(self, account_id: str, attendee_id: str, text: str) -> dict[str, Any]:
        self.sent.append(text)
        self.chats.append({"id": "chat1", "type": 0, "attendee_provider_id": attendee_id})
        self.msgs["chat1"] = [{"text": text, "is_sender": True, "timestamp": "2026-12-05T10:00:00Z"}]
        return {"chat_id": "chat1", "message_id": "m1"}

    def send_message(self, chat_id: str, text: str, *, account_ref: str | None = None) -> dict[str, Any]:
        self.sent.append(text)
        self.msgs[chat_id].append({"text": text, "is_sender": True, "timestamp": "2026-12-05T12:00:00Z"})
        return {"message_id": "m2"}


SETTINGS = SimpleNamespace(owner_test_linkedin=ALLOWED)


def test_refuses_anyone_not_listed_and_an_empty_list(session):
    fake = FakeUnipile()
    clock = FrozenClock()
    with pytest.raises(lt.LinkedInTestRefused, match="not in OWNER_TEST_LINKEDIN"):
        lt.invite(session, fake, settings=SETTINGS, to="https://www.linkedin.com/in/a-prospect", clock=clock)
    with pytest.raises(lt.LinkedInTestRefused, match="not set"):
        lt.invite(session, fake, settings=SimpleNamespace(owner_test_linkedin=""), to="test-one", clock=clock)
    assert fake.invites == []


def test_invite_once_with_a_clean_note_any_day(session):
    fake = FakeUnipile(distance="THIRD_DEGREE")
    clock = FrozenClock()  # a Monday; the owner allowed test sends on any day too (5 Dec 2026)
    got = lt.invite(session, fake, settings=SETTINGS, to="https://www.linkedin.com/in/test-one/", clock=clock)
    note = fake.invites[0][1]
    assert "Paralax" in note and "STOP" not in note and "http" not in note and len(note) <= 300
    assert got["text"] == note
    with pytest.raises(lt.LinkedInTestRefused, match="already been sent"):
        lt.invite(session, fake, settings=SETTINGS, to="test-one", clock=clock)
    lt.invite(session, fake, settings=SETTINGS, to="test-two", clock=clock)
    assert len(fake.invites) == 2


def test_no_invite_when_connected_or_pending(session):
    clock = FrozenClock()
    with pytest.raises(lt.LinkedInTestRefused, match="already connected"):
        lt.invite(
            session, FakeUnipile(distance="FIRST_DEGREE"), settings=SETTINGS, to="test-one", clock=clock
        )
    with pytest.raises(lt.LinkedInTestRefused, match="already been sent"):
        lt.invite(
            session,
            FakeUnipile(invitation={"status": "PENDING"}),
            settings=SETTINGS,
            to="test-one",
            clock=clock,
        )


def test_message_only_when_connected_and_one_unanswered_at_most(session):
    clock = FrozenClock()
    with pytest.raises(lt.LinkedInTestRefused, match="not connected"):
        lt.message(
            session, FakeUnipile(distance="SECOND_DEGREE"), settings=SETTINGS, to="test-one", clock=clock
        )
    fake = FakeUnipile(distance="FIRST_DEGREE")
    lt.message(session, fake, settings=SETTINGS, to="test-one", clock=clock)
    with pytest.raises(lt.LinkedInTestRefused, match="no answer yet"):
        lt.message(session, fake, settings=SETTINGS, to="test-one", clock=clock)
    fake.msgs["chat1"].append({"text": "got it", "is_sender": False, "timestamp": "2026-12-05T11:00:00Z"})
    lt.message(session, fake, settings=SETTINGS, to="test-one", clock=clock)
    assert len(fake.sent) == 2
    rows = lt.replies(session, fake, settings=SETTINGS)
    assert [r["who"] for r in rows] == ["us", "them", "us"]


def test_stop_reply_blocks_further_messages(session):
    fake = FakeUnipile(distance="FIRST_DEGREE")
    clock = FrozenClock()
    lt.message(session, fake, settings=SETTINGS, to="test-one", clock=clock)
    fake.msgs["chat1"].append({"text": "STOP", "is_sender": False, "timestamp": "2026-12-05T11:00:00Z"})
    with pytest.raises(lt.LinkedInTestRefused, match="STOP"):
        lt.message(session, fake, settings=SETTINGS, to="test-one", clock=clock)
