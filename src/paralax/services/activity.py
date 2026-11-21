"""Live activity: what every agent is doing right now, line by line (owner, 21 Nov 2026).

While an agent job runs, it writes short lines such as "Reading https://example.ae/contact", "Searching the
map for 'used car dealer'" or "Working out: score the company". The Home page shows them live (bottom of the
page) and each agent's chat shows its own.

How the lines get written:
- Every adapter an agent uses is wrapped (``ActivityAdapters``), so a website read, map search, review
  scrape or WhatsApp number check is logged by the wrapper itself; no agent can forget to log.
- The agent's AI client is wrapped too (``services.owner_notes.SteeredLLM``), which logs each AI task name.
- The job handler logs when a job starts, finishes or stops with an error.

Each line is written in its OWN short transaction while the job is still running. On SQLite the lines go to
a sibling database file (``<db>-activity.db``): the job's own transaction holds the main file's write lock
while it runs, so a second writer there would wait on it. On Postgres they go to the main database (row
locks only). Writing is best effort: a failed write is logged and dropped, never raised into the agent.
Lines older than ``KEEP_DAYS`` are pruned as new ones arrive.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, delete, insert, select
from sqlalchemy.engine import make_url

from paralax.core.clock import Clock
from paralax.core.ids import new_id
from paralax.db.models import ActivityLine

log = logging.getLogger(__name__)

KEEP_DAYS = 7
PRUNE_EVERY = 500  # writes per process between prunes
TABLE = ActivityLine.__table__

_lock = threading.Lock()
_engines: dict[str, Engine] = {}
_writes = 0


# ------------------------------------------------------------------------------------------ storage


def activity_engine(main: Engine | None) -> Engine | None:
    """The engine activity lines live in, for the app's main engine. ``None`` when there is nowhere to write
    (an in-memory SQLite database)."""
    if main is None:
        return None
    if main.dialect.name != "sqlite":
        return main
    db = main.url.database or ""
    if not db or db == ":memory:" or db.startswith("file::memory"):
        return None
    path = Path(db)
    side = path.with_name(f"{path.stem}-activity{path.suffix or '.db'}")
    key = str(side.resolve())
    with _lock:
        eng = _engines.get(key)
        if eng is None:
            from paralax.db.session import make_engine

            eng = make_engine(str(make_url(f"sqlite:///{side.as_posix()}")))
            TABLE.create(eng, checkfirst=True)
            _engines[key] = eng
        return eng


def write_line(eng: Engine | None, values: dict[str, Any], clock: Clock) -> None:
    """Insert one line in its own transaction. Never raises."""
    global _writes
    if eng is None:
        return
    row = {
        "id": new_id(),
        "at": clock.now(),
        "campaign_id": values.get("campaign_id"),
        "agent": str(values.get("agent") or "")[:48],
        "job_id": values.get("job_id"),
        "company_id": values.get("company_id"),
        "company": str(values.get("company") or "")[:255],
        "action": str(values.get("action") or "")[:16],
        "text": str(values.get("text") or "")[:500],
        "url": str(values.get("url") or "")[:1000],
    }
    try:
        with eng.begin() as conn:
            conn.execute(insert(TABLE).values(**row))
            _writes += 1
            if _writes % PRUNE_EVERY == 0:
                conn.execute(delete(TABLE).where(TABLE.c.at < row["at"] - timedelta(days=KEEP_DAYS)))
    except Exception:  # noqa: BLE001 - activity is best effort; the agent's work must never fail on it
        log.debug("activity line not written", exc_info=True)


def recent_lines(
    eng: Engine | None,
    *,
    agent: str | None = None,
    campaign_id: str | None = None,
    since: datetime | None = None,
    limit: int = 60,
) -> list[dict[str, Any]]:
    """Newest first."""
    if eng is None:
        return []
    q = select(TABLE).order_by(TABLE.c.at.desc(), TABLE.c.id.desc()).limit(max(1, min(limit, 500)))
    if agent:
        q = q.where(TABLE.c.agent == agent)
    if campaign_id:
        q = q.where(TABLE.c.campaign_id == campaign_id)
    if since is not None:
        q = q.where(TABLE.c.at >= since)
    try:
        with eng.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(q)]
    except Exception:  # noqa: BLE001 - a missing side file or table must not break the page
        log.debug("activity lines not read", exc_info=True)
        return []


# ------------------------------------------------------------------------------------------ recorder


@dataclass
class Recorder:
    """Writes lines for one job. ``Recorder.off()`` writes nothing (tests, dry runs without a database)."""

    engine: Engine | None
    clock: Clock | None
    agent: str = ""
    campaign_id: str | None = None
    job_id: str | None = None
    company_id: str | None = None
    company: str = ""
    _last: tuple[str, str] = field(default=("", ""), repr=False)

    @classmethod
    def off(cls) -> Recorder:
        return cls(engine=None, clock=None)

    @property
    def on(self) -> bool:
        return self.engine is not None and self.clock is not None

    def line(self, action: str, text: str, url: str = "") -> None:
        if not self.on or not text:
            return
        if (text, url) == self._last:  # the same call twice in a row says nothing new
            return
        self._last = (text, url)
        assert self.clock is not None  # noqa: S101 - narrowed by self.on
        write_line(
            self.engine,
            {
                "agent": self.agent,
                "campaign_id": self.campaign_id,
                "job_id": self.job_id,
                "company_id": self.company_id,
                "company": self.company,
                "action": action,
                "text": text,
                "url": url,
            },
            self.clock,
        )


# ------------------------------------------------------------------------------------------ adapters

_URL = re.compile(r"^https?://", re.IGNORECASE)


def _first_url(args: tuple[Any, ...], kwargs: Mapping[str, Any]) -> str:
    for v in (*args, *kwargs.values()):
        if isinstance(v, str) and _URL.match(v):
            return v
    return ""


def _first_text(args: tuple[Any, ...], kwargs: Mapping[str, Any], *names: str) -> str:
    for n in names:
        v = kwargs.get(n)
        if isinstance(v, str) and v:
            return v
    for v in args:
        if isinstance(v, str) and v:
            return v
    return ""


def _mask_number(n: str) -> str:
    digits = re.sub(r"\D", "", n or "")
    return f"…{digits[-3:]}" if len(digits) > 3 else "a number"


def _email_domain(e: str) -> str:
    return e.split("@", 1)[1] if "@" in (e or "") else "an address"


Describer = Callable[[tuple[Any, ...], Mapping[str, Any]], tuple[str, str, str]]

# capability -> method -> fn(args, kwargs) -> (action, text, url). Methods not listed are not logged.
DESCRIBE: dict[str, dict[str, Describer]] = {
    "web_fetch": {
        "fetch": lambda a, k: ("read", f"Reading {_first_url(a, k) or 'a web page'}", _first_url(a, k)),
    },
    "places": {
        "search": lambda a, k: (
            "search",
            f"Searching the map for “{_first_text(a, k, 'query', 'text')}”",
            "",
        ),
        "tile_search": lambda a, k: (
            "search",
            f"Searching the map, area by area, for “{_first_text(a, k, 'query')}”",
            "",
        ),
        "details": lambda a, k: ("read", "Reading a map listing", _first_url(a, k)),
    },
    "reviews": {
        "fetch": lambda a, k: ("read", "Reading Google reviews", _first_url(a, k)),
    },
    "listings": {
        "search": lambda a, k: (
            "search",
            f"Reading {_first_text(a, k, 'platform') or 'a listing site'} listings for "
            f"“{(a[1] if len(a) > 1 and isinstance(a[1], str) else k.get('query', ''))}"
            f"{' in ' + str(k['location']) if k.get('location') else ''}”",
            "",
        ),
        "detail": lambda a, k: (
            "read",
            "Reading a "
            + (_first_url(a, k).split("/")[2].removeprefix("www.") if _first_url(a, k) else "platform")
            + " listing",
            _first_url(a, k),
        ),
    },
    "web_search": {
        "search_news": lambda a, k: (
            "search",
            f"Searching the news for “{_first_text(a, k, 'query', 'q')}”",
            "",
        ),
    },
    "whatsapp_check": {
        "check": lambda a, k: (
            "check",
            f"Checking a number is on WhatsApp ({_mask_number(_first_text(a, k, 'number_e164'))})",
            "",
        ),
    },
    "email_verifier": {
        "verify": lambda a, k: (
            "check",
            f"Checking an email address at {_email_domain(_first_text(a, k, 'email'))}",
            "",
        ),
    },
    "linkedin_profile": {
        "read_profile": lambda a, k: ("read", "Reading a LinkedIn profile", _first_url(a, k)),
    },
    "contact_vendor": {
        "reveal": lambda a, k: ("search", "Asking the contact-data provider for details", ""),
    },
    "whatsapp": {
        "start_chat": lambda a, k: ("send", "Sending a WhatsApp message", ""),
        "send_in_chat": lambda a, k: ("send", "Sending a WhatsApp message", ""),
    },
}


class _Logged:
    """Wraps one adapter: calls go straight through; the interesting ones are logged first."""

    def __init__(self, impl: Any, capability: str, rec: Recorder) -> None:
        object.__setattr__(self, "_impl", impl)
        object.__setattr__(self, "_cap", capability)
        object.__setattr__(self, "_rec", rec)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._impl, name)
        describe = DESCRIBE.get(self._cap, {}).get(name)
        if describe is None or not callable(attr):
            return attr
        rec = self._rec

        def call(*args: Any, **kwargs: Any) -> Any:
            try:
                action, text, url = describe(args, kwargs)
                rec.line(action, text, url)
            except Exception:  # noqa: BLE001 - describing a call must never break it
                log.debug("activity: could not describe %s.%s", self._cap, name, exc_info=True)
            return attr(*args, **kwargs)

        return call

    @property  # type: ignore[misc]
    def __class__(self) -> type:  # isinstance() checks in agents see the wrapped adapter's own class
        return type(self._impl)

    def __repr__(self) -> str:
        return f"Logged({self._impl!r})"


class ActivityAdapters(Mapping[str, Any]):
    """The agent's adapters, each wrapped so its calls are logged."""

    def __init__(self, inner: Mapping[str, Any], rec: Recorder) -> None:
        self._inner = inner
        self._rec = rec
        self._wrapped: dict[str, Any] = {}

    def __getitem__(self, capability: str) -> Any:
        if capability not in self._wrapped:
            impl = self._inner[capability]
            self._wrapped[capability] = (
                _Logged(impl, capability, self._rec) if capability in DESCRIBE else impl
            )
        return self._wrapped[capability]

    def __iter__(self) -> Iterator[str]:
        return iter(self._inner)

    def __len__(self) -> int:
        return len(self._inner)


def task_words(task: str) -> str:
    """'qualifier.judge_observations' -> 'judge observations'."""
    tail = (task or "").split(".", 1)[-1]
    return tail.replace("_", " ").strip() or "thinking"
