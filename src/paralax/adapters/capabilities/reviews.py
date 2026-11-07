"""Reviews capability: Google Maps reviews of one place, normalised across scrapers (Apify, Outscraper).

Data minimisation: reviewer names are personal data and are not needed for theme / response-time analysis,
so implementations default to ``keep_author=False`` (``author_name`` is None and the provider is asked not to
return personal data where it supports that).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field, field_validator


class Review(BaseModel):
    review_id: str
    place_id: str
    author_name: str | None = None
    rating: int = Field(ge=1, le=5)
    text: str = ""
    language: str | None = None
    published_at: datetime
    owner_response_text: str | None = None
    owner_response_at: datetime | None = None
    source_url: str = ""

    @field_validator("published_at", "owner_response_at")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return None
        if v.tzinfo is None:
            raise ValueError("naive datetime; reviews carry UTC times")
        return v.astimezone(UTC)


@runtime_checkable
class ReviewsSource(Protocol):
    def fetch(
        self, place_id_or_url: str, *, max_reviews: int = 200, since: datetime | None = None
    ) -> list[Review]:
        """Newest first, at most ``max_reviews``, only reviews published at/after ``since`` (UTC) if given."""
        ...


def is_place_url(s: str) -> bool:
    return s.startswith(("http://", "https://"))


def finalize(reviews: list[Review], *, max_reviews: int, since: datetime | None) -> list[Review]:
    """Dedupe by id, apply ``since`` and the cap, newest first. Every implementation ends with this."""
    seen: dict[str, Review] = {}
    for r in reviews:
        seen.setdefault(r.review_id, r)
    out = sorted(seen.values(), key=lambda r: r.published_at, reverse=True)
    if since is not None:
        cutoff = since.astimezone(UTC)
        out = [r for r in out if r.published_at >= cutoff]
    return out[: max(0, max_reviews)]
