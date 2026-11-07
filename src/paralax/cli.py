"""`paralax` command line: web, worker, scheduler, migrate, seed-admin, version."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path


def _cmd_web(args: argparse.Namespace) -> int:
    import os

    import uvicorn

    from paralax.core.logging import setup_logging

    if args.database_url:
        os.environ["DATABASE_URL"] = args.database_url
    setup_logging()
    uvicorn.run(
        "paralax.web.app:create_app", factory=True, host=args.host, port=args.port, proxy_headers=True
    )
    return 0


def _cmd_worker(args: argparse.Namespace) -> int:
    from paralax.core.logging import setup_logging
    from paralax.orchestrator.worker import run_worker

    setup_logging()
    run_worker()
    return 0


def _cmd_scheduler(args: argparse.Namespace) -> int:
    from paralax.core.logging import setup_logging
    from paralax.orchestrator.scheduler import run_scheduler

    setup_logging()
    run_scheduler()
    return 0


def _cmd_migrate(args: argparse.Namespace) -> int:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")
    print("database migrated to head")
    return 0


def _cmd_seed_admin(args: argparse.Namespace) -> int:
    from paralax.core.config import get_settings
    from paralax.db.session import session_scope
    from paralax.web.auth import create_user, get_user_by_email, hash_password, normalize_email

    settings = get_settings()
    email = normalize_email(settings.admin_email)
    password = settings.admin_password.get_secret_value()
    if not email or not password:
        print("ADMIN_EMAIL and ADMIN_PASSWORD must both be set in the environment or .env", file=sys.stderr)
        return 2
    if len(password) < 8:
        print("ADMIN_PASSWORD must be at least 8 characters", file=sys.stderr)
        return 2
    with session_scope() as session:
        user = get_user_by_email(session, email)
        if user is None:
            create_user(session, "Admin", email, password, role="admin")
            action = "created"
        else:
            user.password_hash = hash_password(password)
            user.role = "admin"
            user.active = True
            action = "updated"
    print(f"admin {email} {action}")
    return 0


def _cmd_version(args: argparse.Namespace) -> int:
    from paralax.core.version import code_version

    print(code_version())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paralax", description="Paralax Outreach OS")
    sub = parser.add_subparsers(dest="command", required=True)

    web = sub.add_parser("web", help="run the dashboard (uvicorn)")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8000)
    web.add_argument("--database-url", default=None, help="override DATABASE_URL (e.g. the demo DB)")
    web.set_defaults(func=_cmd_web)

    sub.add_parser("worker", help="run a job worker").set_defaults(func=_cmd_worker)
    sub.add_parser("scheduler", help="run the scheduler").set_defaults(func=_cmd_scheduler)
    sub.add_parser("migrate", help="alembic upgrade head").set_defaults(func=_cmd_migrate)
    sub.add_parser("seed-admin", help="create/update the admin from ADMIN_EMAIL/ADMIN_PASSWORD").set_defaults(
        func=_cmd_seed_admin
    )
    sub.add_parser("version", help="print the running code version").set_defaults(func=_cmd_version)
    demo = sub.add_parser(
        "demo-seed", help="build a separate demo DB (var/demo.db) with the full Day-1 story"
    )
    demo.add_argument("--db", default="var/demo.db")
    demo.set_defaults(func=_cmd_demo_seed)
    ev = sub.add_parser("eval", help="run an agent's test set and record the eval run (paralax eval <agent>)")
    ev.add_argument("rest", nargs=argparse.REMAINDER)
    ev.set_defaults(func=_cmd_eval)
    return parser


def _cmd_eval(args: argparse.Namespace) -> int:
    from paralax.training import cli_main

    return int(cli_main(list(args.rest)) or 0)


def _cmd_demo_seed(args: argparse.Namespace) -> int:
    from paralax.demo import seed

    path = seed(args.db)
    print(f"Demo database written to {path}.")
    print(f"Open it with:  paralax web --database-url sqlite:///{Path(path).as_posix()}")
    print("Login: demo@paralax.local / demo-password  (demo database only)")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
