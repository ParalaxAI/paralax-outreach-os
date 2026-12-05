"""Real LinkedIn tests to the owner's own test profiles only (owner, 5 Dec 2026).

`paralax linkedin-test check|invite|message|replies --to <profile url>` runs ON THE LAPTOP straight against
Unipile (UNIPILE_API_KEY in the laptop .env): nothing goes through the server, so nothing needs redeploying.

Locked:
- the recipient must be one of ``OWNER_TEST_LINKEDIN`` (comma-separated profile URLs in .env); anyone else is
  refused, and an empty list refuses everything;
- fixed texts only (no pitch, no link, "Paralax" named, opt-out line); notes pass ``check_linkedin_note``;
- an invitation only if not connected and not already invited; at most ``MAX_INVITES_PER_DAY`` a day;
- a message only once connected, and only if our last message has been answered; at most
  ``MAX_MESSAGES_PER_DAY`` a day;
- owner decision 5 Dec 2026: these TEST sends may go out on any day at any hour. The weekday 09:00-18:00
  Dubai rule still applies to every real campaign send (gates and planner are untouched).

Each send is recorded as an event (``linkedin_test.invited`` / ``linkedin_test.messaged``) in the local
database, which is what the daily caps count.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.adapters.capabilities.chat import check_linkedin_note
from paralax.adapters.impl.unipile import profile_identifier
from paralax.db.events import record_event

DUBAI = ZoneInfo("Asia/Dubai")
MAX_INVITES_PER_DAY = 2
MAX_MESSAGES_PER_DAY = 3
INVITED = "linkedin_test.invited"
MESSAGED = "linkedin_test.messaged"
ENTITY = "linkedin_test"

NOTE = (
    "Hi {first}, Harman from Paralax here. This is a test of our LinkedIn setup, sent only to people "
    "who agreed to it. Happy to connect?\nReply STOP to opt out."
)
MESSAGE = (
    "Hi {first}, Harman from Paralax. This is a test message from our LinkedIn setup. Could you reply "
    "with anything, so we can check replies come back?\nReply STOP to opt out."
)


class LinkedInTestRefused(Exception):
    """Why nothing was sent, in plain words."""


# ------------------------------------------------------------------------------------------ setup


def allowed_profiles(settings: Any) -> dict[str, str]:
    """slug (lower case) -> the URL as written in OWNER_TEST_LINKEDIN."""
    raw = str(getattr(settings, "owner_test_linkedin", "") or "")
    out = {}
    for part in raw.split(","):
        part = part.strip()
        slug = profile_identifier(part).strip().strip("/").lower()
        if slug:
            out[slug] = part
    return out


def recipient_slug(settings: Any, to: str) -> str:
    allowed = allowed_profiles(settings)
    if not allowed:
        raise LinkedInTestRefused(
            "OWNER_TEST_LINKEDIN is not set in .env: add the test profile URLs there first (comma-separated)"
        )
    slug = profile_identifier((to or "").strip()).strip().strip("/").lower()
    if not slug or slug not in allowed:
        raise LinkedInTestRefused(
            f"{to!r} is not in OWNER_TEST_LINKEDIN: tests go only to the listed profiles"
        )
    return slug


def choose_account(client: Any, name: str | None = None) -> dict[str, Any]:
    """The Unipile LinkedIn account to test from (running); ``name`` picks one of several."""
    accounts = [
        a
        for a in client.list_accounts() or []
        if isinstance(a, dict) and str(a.get("provider") or a.get("type") or "").lower() == "linkedin"
    ]
    if name:
        accounts = [a for a in accounts if name.lower() in str(a.get("name") or "").lower()]
    if not accounts:
        raise LinkedInTestRefused(
            "no LinkedIn account found in the Unipile workspace" + (f" named {name!r}" if name else "")
        )
    if len(accounts) > 1:
        names = ", ".join(str(a.get("name") or a.get("id")) for a in accounts)
        raise LinkedInTestRefused(f"several LinkedIn accounts ({names}): pick one with --account <name>")
    acc = accounts[0]
    status = str(acc.get("status") or "").lower()
    if status and status not in ("running", "ok"):
        raise LinkedInTestRefused(f"the LinkedIn account is {status!r} in Unipile, not running: fix it first")
    return acc


# ------------------------------------------------------------------------------------------ reading


def is_connected(user: dict[str, Any]) -> bool | None:
    """True / False when LinkedIn says so, None when the profile carries no relationship field."""
    if user.get("is_relationship") is True:
        return True
    dist = str(user.get("network_distance") or "").upper()
    if dist:
        return dist in ("FIRST_DEGREE", "DISTANCE_1", "1", "FIRST")
    if user.get("is_relationship") is False:
        return False
    return None


def _first_name(user: dict[str, Any]) -> str:
    return (str(user.get("first_name") or "").split() or ["there"])[0]


def check(client: Any, account: dict[str, Any], slug: str) -> dict[str, Any]:
    u = client.get_user(slug, account["id"])
    return {
        "name": f"{u.get('first_name') or ''} {u.get('last_name') or ''}".strip() or slug,
        "headline": u.get("headline") or "",
        "provider_id": u.get("provider_id") or "",
        "connected": is_connected(u),
        "invitation": u.get("invitation"),
        "network_distance": u.get("network_distance") or "",
        "user": u,
    }


def _chat_with(client: Any, account: dict[str, Any], provider_id: str, slug: str) -> str | None:
    if hasattr(client, "find_user_chat"):  # Unipile v2: listing chats is not implemented for LinkedIn
        return client.find_user_chat(account["id"], provider_id) if provider_id else None
    cursor = None
    for _ in range(5):  # newest chats first; a test chat is recent
        page = client.list_chats(account["id"], limit=50, cursor=cursor)
        for c in page.get("items") or []:
            if c.get("type") == 0 and (
                (provider_id and c.get("attendee_provider_id") == provider_id)
                or str(c.get("attendee_public_identifier") or "").lower() == slug
            ):
                return str(c["id"])
        cursor = page.get("cursor")
        if not cursor:
            break
    return None


def _messages(client: Any, account: dict[str, Any], chat_id: str) -> list[dict[str, Any]]:
    items = client.list_messages(chat_id, account_id=account["id"], limit=50).get("items") or []
    return sorted(items, key=lambda m: str(m.get("timestamp") or ""))


# ------------------------------------------------------------------------------------------ caps


def _today(session: Session, kind: str, now: datetime) -> int:
    from paralax.db.models import Event

    start = now.astimezone(DUBAI).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    return int(
        session.scalar(select(func.count(Event.id)).where(Event.type == kind, Event.occurred_at >= start))
        or 0
    )


def _ever_invited(session: Session, slug: str) -> bool:
    from paralax.db.models import Event

    return (
        session.scalars(
            select(Event.id).where(
                Event.type == INVITED, Event.entity_type == ENTITY, Event.entity_id == slug
            )
        ).first()
        is not None
    )


def _record(session: Session, kind: str, slug: str, payload: dict[str, Any], clock: Any) -> None:
    record_event(
        session,
        entity_type=ENTITY,
        entity_id=slug,
        type=kind,
        actor_type="user",
        actor_id="cli",
        payload=payload,
        clock=clock,
    )
    session.flush()


# ------------------------------------------------------------------------------------------ sending


def invite(
    session: Session, client: Any, *, settings: Any, to: str, clock: Any, account_name: str | None = None
) -> dict[str, Any]:
    slug = recipient_slug(settings, to)
    account = choose_account(client, account_name)
    info = check(client, account, slug)
    if info["connected"]:
        raise LinkedInTestRefused(f"{info['name']} is already connected: use `message` instead")
    if info["invitation"] or _ever_invited(session, slug):
        raise LinkedInTestRefused(f"{info['name']} has already been sent a test invitation")
    if _today(session, INVITED, clock.now()) >= MAX_INVITES_PER_DAY:
        raise LinkedInTestRefused(f"already {MAX_INVITES_PER_DAY} test invitations today")
    if not info["provider_id"]:
        raise LinkedInTestRefused("LinkedIn returned no id for this profile: check the URL")
    note = check_linkedin_note(NOTE.format(first=_first_name(info["user"])))
    res = client.send_invitation(account["id"], info["provider_id"], note)
    _record(session, INVITED, slug, {"invitation_id": res.get("invitation_id")}, clock)
    return {"name": info["name"], "text": note}


def message(
    session: Session, client: Any, *, settings: Any, to: str, clock: Any, account_name: str | None = None
) -> dict[str, Any]:
    slug = recipient_slug(settings, to)
    account = choose_account(client, account_name)
    info = check(client, account, slug)
    if info["connected"] is not True:
        raise LinkedInTestRefused(
            f"{info['name']} is not connected yet (LinkedIn says {info['network_distance'] or 'nothing'}): "
            "wait until they accept the invitation"
        )
    if _today(session, MESSAGED, clock.now()) >= MAX_MESSAGES_PER_DAY:
        raise LinkedInTestRefused(f"already {MAX_MESSAGES_PER_DAY} test messages today")
    chat_id = _chat_with(client, account, info["provider_id"], slug)
    if chat_id:
        msgs = [m for m in _messages(client, account, chat_id) if (m.get("text") or "").strip()]
        if msgs and msgs[-1].get("is_sender"):
            raise LinkedInTestRefused("our last message has no answer yet: one unanswered message at most")
        if any("stop" == (m.get("text") or "").strip().lower() for m in msgs if not m.get("is_sender")):
            raise LinkedInTestRefused(f"{info['name']} replied STOP: no more messages")
    text = MESSAGE.format(first=_first_name(info["user"]))
    if chat_id:
        res = client.send_message(chat_id, text, account_ref=account["id"])
    else:
        res = client.start_chat(account["id"], info["provider_id"], text)
        chat_id = res.get("chat_id") or res.get("id")
    _record(session, MESSAGED, slug, {"chat_id": chat_id, "message_id": res.get("message_id")}, clock)
    return {"name": info["name"], "text": text}


def replies(
    session: Session, client: Any, *, settings: Any, account_name: str | None = None
) -> list[dict[str, Any]]:
    """What each test profile answered in its chat with us (text only, oldest first)."""
    allowed = allowed_profiles(settings)
    if not allowed:
        raise LinkedInTestRefused("OWNER_TEST_LINKEDIN is not set in .env")
    account = choose_account(client, account_name)
    out: list[dict[str, Any]] = []
    for slug in allowed:
        info = check(client, account, slug)
        chat_id = _chat_with(client, account, info["provider_id"], slug)
        if not chat_id:
            continue
        for m in _messages(client, account, chat_id):
            out.append(
                {
                    "name": info["name"],
                    "who": "us" if m.get("is_sender") else "them",
                    "at": str(m.get("timestamp") or ""),
                    "text": m.get("text") or "(attachment)",
                }
            )
    return out
