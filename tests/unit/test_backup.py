"""Local backups (Day 7): consistent copy, integrity-checked, pruned to the newest N."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from paralax.services.backup import BackupError, backup_sqlite, sqlite_path


def _db(path):
    c = sqlite3.connect(path)
    c.execute("create table t (v text)")
    c.execute("insert into t values ('hello')")
    c.commit()
    c.close()


def test_backup_copies_the_data_and_prunes_old_copies(tmp_path) -> None:
    src = tmp_path / "live.db"
    _db(src)
    t0 = datetime(2026, 11, 11, 9, 0, tzinfo=UTC)
    first = backup_sqlite(src, tmp_path / "b", keep=2, now=t0)
    second = backup_sqlite(src, tmp_path / "b", keep=2, now=t0 + timedelta(days=1))
    third = backup_sqlite(src, tmp_path / "b", keep=2, now=t0 + timedelta(days=2))
    assert not first.exists() and second.exists() and third.exists()  # only the newest 2 stay
    assert first.name == "paralax-20261111-090000.db"
    assert sqlite3.connect(third).execute("select v from t").fetchall() == [("hello",)]


def test_backup_errors_are_plain(tmp_path) -> None:
    with pytest.raises(BackupError, match="not found"):
        backup_sqlite(tmp_path / "missing.db", tmp_path / "b")
    with pytest.raises(BackupError, match="Postgres"):
        sqlite_path("postgresql://x/y")
    with pytest.raises(BackupError, match="keep"):
        src = tmp_path / "a.db"
        _db(src)
        backup_sqlite(src, tmp_path / "b", keep=0)
    assert sqlite_path("sqlite:///var/paralax.db").as_posix() == "var/paralax.db"
