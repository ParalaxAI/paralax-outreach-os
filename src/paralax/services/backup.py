"""Local database backups (Day 7, no server needed): a consistent copy of the SQLite database, checked
for integrity, with old copies pruned. ``paralax backup`` runs it; schedule it daily (Windows Task
Scheduler) until the server and Postgres exist, where ``pg_dump`` takes over.

Uses SQLite's online backup, so it is safe while the dashboard, worker and scheduler are running."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

PREFIX = "paralax-"
SUFFIX = ".db"


class BackupError(Exception):
    """The backup could not be made or did not pass its integrity check."""


def sqlite_path(database_url: str) -> Path:
    if not database_url.startswith("sqlite"):
        raise BackupError("this backup is for SQLite; for Postgres use pg_dump on the server")
    raw = database_url.split("sqlite:///", 1)[-1]
    if not raw or raw == ":memory:":
        raise BackupError("an in-memory database cannot be backed up")
    return Path(raw)


def backup_sqlite(src: Path, dest_dir: Path, *, keep: int = 14, now: datetime | None = None) -> Path:
    """Copy ``src`` into ``dest_dir`` as paralax-YYYYmmdd-HHMMSS.db, verify it, keep the newest ``keep``."""
    if not src.exists():
        raise BackupError(f"database not found: {src}")
    if keep < 1:
        raise BackupError("keep at least 1 backup")
    now = now or datetime.now(UTC)
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / f"{PREFIX}{now:%Y%m%d-%H%M%S}{SUFFIX}"
    source = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=30)
    target = sqlite3.connect(out.as_posix())
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    check = sqlite3.connect(out.as_posix())
    try:
        verdict = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if verdict != "ok":
        out.unlink(missing_ok=True)
        raise BackupError(f"the copy failed its integrity check: {verdict}")
    for old in sorted(dest_dir.glob(f"{PREFIX}*{SUFFIX}"), reverse=True)[keep:]:
        old.unlink()
    return out
