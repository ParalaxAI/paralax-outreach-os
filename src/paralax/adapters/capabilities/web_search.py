"""Web search capability ``web_search``: dated, cited news results for a company or a named person.

Implementations return ``NewsResult`` rows. A result is only useful as a talking point when it has a URL AND
a publication date; implementations never invent either (an undated result keeps ``published_at=None`` and
the talking-points collector drops it). Searches are read-only and never touch the company or the person.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable

from pydantic import BaseModel


class NewsResult(BaseModel):
    url: str
    title: str = ""
    description: str = ""
    published_at: datetime | None = None
    publisher: str = ""  # host name of the source, e.g. "gulfnews.com"
    language: str = ""
    raw_age: str = ""  # the provider's age text as given ("3 days ago"), for the record


@runtime_checkable
class WebSearcher(Protocol):
    def search_news(
        self,
        query: str,
        *,
        country: str = "",
        language: str = "",
        count: int = 10,
        max_age_days: int | None = None,
    ) -> list[NewsResult]:
        """News results for ``query``, newest first when the provider sorts that way."""
        ...


# ---------------------------------------------------------------- date helpers shared by implementations

_REL = re.compile(r"^\s*(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago\s*$", re.I)
_UNIT_DAYS = {"minute": 1 / 1440, "hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}


def parse_published(value: object, *, now: datetime) -> datetime | None:
    """An ISO timestamp, a plain date, or a relative age ("3 days ago") -> aware UTC datetime, else None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    s = str(value).strip()
    if not s:
        return None
    m = _REL.match(s)
    if m:
        return now - timedelta(days=int(m.group(1)) * _UNIT_DAYS[m.group(2).lower()])
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        pass
    else:
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    from paralax.talking_points.dates import find_date

    d = find_date(s)
    return datetime(d.year, d.month, d.day, tzinfo=UTC) if d else None
