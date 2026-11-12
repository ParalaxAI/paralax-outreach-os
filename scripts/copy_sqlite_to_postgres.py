"""Copy every row from the laptop's SQLite database into the server's Postgres database (once, at the move).

    uv run --no-sync python scripts/copy_sqlite_to_postgres.py SQLITE_URL POSTGRES_URL [--yes]

    e.g. sqlite:///var/paralax.db  postgresql+psycopg://paralax:PASSWORD@localhost:5432/paralax

The target must already be migrated (``paralax migrate``) and empty; the copy refuses otherwise. Tables are
copied parent-first in one transaction, so it either all lands or nothing does; row counts are compared
table by table at the end. Without ``--yes`` it only reports what it would copy.

SUPPRESSION_SALT must be the same on the server as on the laptop, or the do-not-contact list stops matching.
Stop the worker and scheduler on the laptop first, so nothing changes during the copy.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import func, inspect, select

from paralax.db import models  # noqa: F401  (registers every table)
from paralax.db.base import Base
from paralax.db.session import make_engine

BATCH = 500


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    ap.add_argument("source", help="sqlite:///path/to/paralax.db")
    ap.add_argument("target", help="postgresql+psycopg://user:pass@host:5432/db (already migrated)")
    ap.add_argument("--yes", action="store_true", help="really copy (otherwise a dry run)")
    args = ap.parse_args(argv)
    if not args.source.startswith("sqlite"):
        print("The source must be a SQLite URL.", file=sys.stderr)
        return 2
    if not args.target.startswith("postgresql"):
        print("The target must be a Postgres URL.", file=sys.stderr)
        return 2

    src = make_engine(args.source)
    dst = make_engine(args.target)
    tables = Base.metadata.sorted_tables
    have = set(inspect(dst).get_table_names())
    missing = [t.name for t in tables if t.name not in have]
    if missing:
        print(f"The target is not migrated (missing: {', '.join(missing[:5])}). Run `paralax migrate`.")
        return 2

    with src.connect() as s, dst.connect() as d:
        busy = [t.name for t in tables if d.scalar(select(func.count()).select_from(t))]
        if busy:
            print(f"The target already has data in: {', '.join(busy[:8])}. Refusing to copy over it.")
            return 2
        counts = {t.name: int(s.scalar(select(func.count()).select_from(t)) or 0) for t in tables}
        print(f"{sum(counts.values())} rows in {sum(1 for n in counts.values() if n)} tables to copy.")
        if not args.yes:
            for name, n in counts.items():
                if n:
                    print(f"  {name}: {n}")
            print("Dry run. Add --yes to copy.")
            return 0

        d.rollback()  # end the read-only checks above, then copy everything in one transaction
        with d.begin():
            for t in tables:
                if not counts[t.name]:
                    continue
                rows = s.execute(select(t)).mappings()
                batch: list[dict] = []
                for row in rows:
                    batch.append(dict(row))
                    if len(batch) >= BATCH:
                        d.execute(t.insert(), batch)
                        batch = []
                if batch:
                    d.execute(t.insert(), batch)
                print(f"  {t.name}: {counts[t.name]}")

        wrong = {
            t.name: (counts[t.name], got)
            for t in tables
            if (got := int(d.scalar(select(func.count()).select_from(t)) or 0)) != counts[t.name]
        }
    if wrong:
        print(f"Row counts differ after the copy: {wrong}", file=sys.stderr)
        return 1
    print("Copied. Every table's row count matches.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
