"""In-memory reviews source for tests and the demo."""

from __future__ import annotations

from datetime import datetime

from paralax.adapters.capabilities.reviews import Review, finalize


class FakeReviews:
    name = "fake"

    def __init__(self, by_place: dict[str, list[Review]] | None = None, *, keep_author: bool = False) -> None:
        self.by_place = by_place or {}
        self.keep_author = keep_author

    def fetch(
        self, place_id_or_url: str, *, max_reviews: int = 200, since: datetime | None = None
    ) -> list[Review]:
        rows = self.by_place.get(place_id_or_url.strip(), [])
        if not self.keep_author:
            rows = [r.model_copy(update={"author_name": None}) for r in rows]
        return finalize(rows, max_reviews=max_reviews, since=since)


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("reviews", "fake", lambda ctx: FakeReviews(ctx.config.get("by_place")))
