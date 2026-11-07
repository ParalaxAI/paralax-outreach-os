"""Contract checks shared by every implementation of a capability (fake and real).

``tests/contract/`` runs each capability's suite against the fake and the real implementation (the real one
behind respx-mocked HTTP shaped like the documented API responses, or a fake SMTP/IMAP server object). A new
implementation is accepted when it passes the same checks.
"""

from __future__ import annotations

from datetime import UTC, datetime

from paralax.adapters.capabilities.chat import ChatMessage, ChatPage, ChatSent
from paralax.adapters.capabilities.email_verifier import Verification
from paralax.adapters.capabilities.inbox import InboundEmail
from paralax.adapters.capabilities.places import PAGE_SIZE_MAX, PlacesPage
from paralax.adapters.capabilities.reviews import Review
from paralax.adapters.capabilities.web_fetch import Page


def _aware_utc(dt: datetime) -> bool:
    return dt.tzinfo is not None and dt.utcoffset() == UTC.utcoffset(dt)


def check_places_page(page: PlacesPage) -> None:
    assert isinstance(page, PlacesPage)
    assert len(page.places) <= PAGE_SIZE_MAX, "more than one page of results"
    ids = [p.id for p in page.places]
    assert len(ids) == len(set(ids)), "duplicate place ids in a page"
    for p in page.places:
        assert p.id and p.name, "every place has an id and a name"
    assert page.next_page_token is None or isinstance(page.next_page_token, str)


def check_reviews(
    reviews: list[Review], *, max_reviews: int, since: datetime | None = None, keep_author: bool = False
) -> None:
    assert len(reviews) <= max_reviews
    assert len({r.review_id for r in reviews}) == len(reviews), "duplicate review ids"
    times = [r.published_at for r in reviews]
    assert times == sorted(times, reverse=True), "newest first"
    for r in reviews:
        assert _aware_utc(r.published_at)
        assert r.owner_response_at is None or _aware_utc(r.owner_response_at)
        assert 1 <= r.rating <= 5
        if since is not None:
            assert r.published_at >= since
        if not keep_author:
            assert r.author_name is None, "author names are dropped by default (data minimisation)"


def check_verification(v: Verification, email: str) -> None:
    assert isinstance(v, Verification)
    assert v.email == email.strip().lower()
    assert v.status in ("valid", "invalid", "catch_all", "unknown", "disposable", "role")
    assert v.checked_at.tzinfo is not None


def check_page(page: Page, url: str) -> None:
    assert isinstance(page, Page)
    assert page.url == url
    assert page.final_url
    assert page.fetched_at.tzinfo is not None
    assert len(page.sha256) == 64


def check_send_result(res: dict[str, str]) -> None:
    assert isinstance(res, dict)
    assert isinstance(res.get("provider_message_id"), str) and res["provider_message_id"]


def check_inbound(items: list[InboundEmail], *, last_uid: int) -> None:
    uids = [m.uid for m in items]
    assert uids == sorted(uids), "oldest first"
    assert all(u > last_uid for u in uids), "only messages after last_uid"
    for m in items:
        assert _aware_utc(m.received_at)
        assert m.from_address == m.from_address.lower()


def check_chat_sent(res: ChatSent) -> None:
    assert isinstance(res, ChatSent) and res.chat_id


def check_chat_page(page: ChatPage) -> None:
    assert isinstance(page, ChatPage)
    assert len({c.chat_id for c in page.items}) == len(page.items)


def check_chat_messages(msgs: list[ChatMessage], *, since: datetime | None = None) -> None:
    times = [m.sent_at for m in msgs]
    assert times == sorted(times), "oldest first"
    for m in msgs:
        assert _aware_utc(m.sent_at)
        if since is not None:
            assert m.sent_at > since
