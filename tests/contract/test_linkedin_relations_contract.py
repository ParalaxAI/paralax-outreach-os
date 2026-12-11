"""LinkedIn relations contract (owner, 12 Dec 2026): the fake and Unipile v2 list waiting connection requests
and connections the same way (most recent first, cursor pages), so the acceptance poll behaves alike on both.

The v2 side is served from the fake through ``httpx.MockTransport`` in the shapes of the v2 reference (read
12 Dec 2026): ``GET /{acc}/users/me/relation-requests?type=sent`` and ``GET /{acc}/users/me/relations``,
both ``{"object": "...List", "data": [...], "next_cursor": ...}``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from paralax.adapters.capabilities.chat import InvitationPage, LinkedInRelations, RelationPage
from paralax.adapters.impl.chat_fake import FakeChatProvider
from paralax.adapters.impl.unipile import UnipileLinkedIn
from paralax.adapters.impl.unipile_v2 import UnipileV2Client
from paralax.orchestrator.errors import ChannelProblem

ACC = "acc_rel01"
T0 = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)


def _v2_transport(oracle: FakeChatProvider) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if oracle.accounts.get(ACC) not in (None, "OK"):
            return httpx.Response(401, json={"status": 401, "type": "errors/disconnected_account"})
        limit = int(request.url.params.get("limit") or 20)
        cursor = request.url.params.get("cursor")
        if request.url.path == f"/v2/{ACC}/users/me/relation-requests":
            assert request.url.params.get("type") == "sent"
            page = oracle.sent_invitations(ACC, limit=limit, cursor=cursor)
            data = [
                {
                    "object": "RelationRequest",
                    "type": "sent",
                    "id": inv.invitation_id,
                    "message": inv.message,
                    "created_at": inv.created_at.isoformat() if inv.created_at else None,
                    "user": {"id": inv.provider_id, "public_identifier": inv.public_identifier},
                }
                for inv in page.items
            ]
            body = {"object": "RelationRequestList", "data": data, "next_cursor": page.cursor}
            return httpx.Response(200, json=body)
        if request.url.path == f"/v2/{ACC}/users/me/relations":
            page = oracle.relations(ACC, limit=limit, cursor=cursor)
            data = [
                {
                    "object": "UserRelation",
                    "id": f"rel-{i}",
                    "created_at": rel.created_at.isoformat() if rel.created_at else None,
                    "user": {"id": rel.provider_id, "public_identifier": rel.public_identifier},
                }
                for i, rel in enumerate(page.items)
            ]
            body = {
                "object": "UserRelationList",
                "data": data,
                "next_cursor": page.cursor,
                "total_count": None,
            }
            return httpx.Response(200, json=body)
        return httpx.Response(404, json={"status": 404})

    return httpx.MockTransport(handle)


@dataclass
class Rig:
    oracle: FakeChatProvider
    li: Any


@pytest.fixture(params=["fake", "unipile-v2"])
def rig(request) -> Rig:
    oracle = FakeChatProvider(channel="linkedin", now=T0)
    oracle.add_account(ACC)
    if request.param == "fake":
        return Rig(oracle, oracle)
    client = UnipileV2Client("k", transport=_v2_transport(oracle))
    return Rig(oracle, UnipileLinkedIn(client))


def _all(fn, **kw) -> list[Any]:
    out, cursor = [], None
    for _ in range(50):
        page = fn(ACC, cursor=cursor, **kw)
        out.extend(page.items)
        cursor = page.cursor
        if not cursor:
            return out
    raise AssertionError("no last page")


def test_protocol(rig) -> None:
    assert isinstance(rig.li, LinkedInRelations)


def test_sent_requests_newest_first_over_pages(rig) -> None:
    for i in range(5):
        rig.oracle.send_invitation(ACC, f"ACoAA-person-{i:03d}", f"Hi {i}")
    page = rig.li.sent_invitations(ACC, limit=2)
    assert isinstance(page, InvitationPage) and len(page.items) == 2 and page.cursor
    items = _all(rig.li.sent_invitations, limit=2)
    assert [x.provider_id for x in items] == [f"ACoAA-person-{i:03d}" for i in (4, 3, 2, 1, 0)]
    assert items[0].public_identifier == "person-004" and items[0].message == "Hi 4"
    assert items[0].invitation_id and items[0].created_at is not None and items[0].created_at.tzinfo


def test_accept_moves_the_request_to_connections_and_decline_drops_it(rig) -> None:
    for i in range(3):
        rig.oracle.send_invitation(ACC, f"ACoAA-person-{i:03d}", "Hi")
    rig.oracle.accept(ACC, "ACoAA-person-000", at=datetime(2026, 11, 10, 9, 0, tzinfo=UTC))
    rig.oracle.decline(ACC, "person-001")
    waiting = _all(rig.li.sent_invitations, limit=50)
    assert [x.provider_id for x in waiting] == ["ACoAA-person-002"]
    rels = rig.li.relations(ACC, limit=10)
    assert isinstance(rels, RelationPage) and rels.cursor is None
    assert [(r.provider_id, r.public_identifier) for r in rels.items] == [("ACoAA-person-000", "person-000")]
    assert rels.items[0].created_at == datetime(2026, 11, 10, 9, 0, tzinfo=UTC)


def test_connections_most_recent_first_over_pages(rig) -> None:
    for i in range(5):
        rig.oracle.add_connection(
            ACC, f"ACoAA-c{i}", f"C{i}", created_at=datetime(2026, 11, 5 - i, tzinfo=UTC)
        )
    items = _all(rig.li.relations, limit=2)
    assert [r.public_identifier for r in items] == ["c0", "c1", "c2", "c3", "c4"]  # slugs lower-case
    assert all(r.created_at is not None for r in items)


def test_disconnected_account_is_a_channel_problem(rig) -> None:
    rig.oracle.accounts[ACC] = "CREDENTIALS"
    with pytest.raises(ChannelProblem):
        rig.li.sent_invitations(ACC)
    with pytest.raises(ChannelProblem):
        rig.li.relations(ACC)


def test_unipile_v1_says_it_is_not_built() -> None:
    from paralax.adapters.impl.unipile import UnipileClient
    from paralax.orchestrator.errors import Permanent

    li = UnipileLinkedIn(UnipileClient("https://api1.unipile.test:13111", "k"))
    with pytest.raises(Permanent):
        li.sent_invitations(ACC)
    with pytest.raises(Permanent):
        li.relations(ACC)
