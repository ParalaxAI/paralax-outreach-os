"""Find a publication date in short page text: ISO dates, "12 October 2026", "Oct 12, 2026", "12/10/2026".

Numeric day/month dates are read day-first (the UAE convention); a value that only works month-first
(``10/25/2026``) is read month-first. Anything else is not a date: we never guess one.
"""

from __future__ import annotations

import re
from datetime import date

_MONTHS = {
    m: i
    for i, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for m in names
}
_MON = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_ISO = re.compile(r"(?<!\d)(20\d\d)-(\d{1,2})-(\d{1,2})(?!\d)")  # also "2026-10-25T09:00"
_DMY_TEXT = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON},?\s+(20\d\d)\b", re.I)
_MDY_TEXT = re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
_NUMERIC = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d\d)\b")


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str) -> list[tuple[int, date]]:
    """Every date found in ``text`` as (position, date), in text order."""
    out: list[tuple[int, date]] = []
    t = text or ""
    for m in _ISO.finditer(t):
        if d := _mk(int(m.group(1)), int(m.group(2)), int(m.group(3))):
            out.append((m.start(), d))
    for m in _DMY_TEXT.finditer(t):
        if d := _mk(int(m.group(3)), _mon(m.group(2)), int(m.group(1))):
            out.append((m.start(), d))
    for m in _MDY_TEXT.finditer(t):
        if d := _mk(int(m.group(3)), _mon(m.group(1)), int(m.group(2))):
            out.append((m.start(), d))
    for m in _NUMERIC.finditer(t):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d = _mk(y, b, a) or _mk(y, a, b)
        if d:
            out.append((m.start(), d))
    out.sort(key=lambda x: x[0])
    return out


def _mon(name: str) -> int:
    key = name.lower().rstrip(".")
    if key in _MONTHS:
        return _MONTHS[key]
    return _MONTHS.get(key[:3], 0)


def find_date(text: str) -> date | None:
    """The first date in ``text``, or None."""
    found = find_dates(text)
    return found[0][1] if found else None
