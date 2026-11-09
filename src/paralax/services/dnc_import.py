"""Import a do-not-call list into the suppression list (owner decision D2, pending legal review).

Any list we can access (e.g. a TDRA Do-Not-Call Registry extract, a client's own opt-out list) is loaded
as `phone` suppressions with reason `dnc_list`. Suppressed numbers are blocked on EVERY channel, WhatsApp
included, by the do-not-contact gate. Numbers are normalised to E.164 (default region AE) and stored only
as salted hashes, like every other suppression.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.domain.normalize import normalize_phone
from paralax.domain.suppression import suppress

_PHONE_LIKE = re.compile(r"\+?\d[\d\s().-]{6,}\d")


@dataclass
class DncImportResult:
    read: int = 0
    suppressed: int = 0
    invalid: int = 0


def _numbers(text: str) -> list[str]:
    """Every phone-like token in a CSV/TXT export, whatever the column layout."""
    out: list[str] = []
    for row in csv.reader(io.StringIO(text)):
        for cell in row:
            out += _PHONE_LIKE.findall(cell)
    return out


def import_dnc(
    session: Session,
    text: str,
    *,
    source: str,
    created_by: str = "",
    default_region: str = "AE",
    clock: Clock | None = None,
) -> DncImportResult:
    clock = clock or SystemClock()
    res = DncImportResult()
    for raw in _numbers(text):
        res.read += 1
        e164 = normalize_phone(raw, default_region=default_region)
        if not e164:
            res.invalid += 1
            continue
        suppress(
            session,
            type="phone",
            value=e164,
            reason="dnc_list",
            source=source[:200],
            created_by=created_by,
            clock=clock,
        )
        res.suppressed += 1
    return res


def import_dnc_file(session: Session, path: str | Path, **kw: object) -> DncImportResult:
    return import_dnc(session, Path(path).read_text(encoding="utf-8-sig"), **kw)  # type: ignore[arg-type]
