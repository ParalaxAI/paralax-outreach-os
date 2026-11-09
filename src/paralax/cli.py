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


def _cmd_fix_countries(args: argparse.Namespace) -> int:
    import os

    if args.database_url:
        os.environ["DATABASE_URL"] = args.database_url
        from paralax.core.config import get_settings

        get_settings.cache_clear()
    from paralax.db.session import session_scope
    from paralax.services.campaigns import normalize_campaign_countries

    with session_scope() as session:
        changed = normalize_campaign_countries(session)
    for name, before, after in changed:
        print(f"{name}: {before} -> {after}")
    print(f"{len(changed)} campaign(s) fixed")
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
    fc = sub.add_parser("fix-countries", help="store campaign countries as ISO codes (names -> codes)")
    fc.add_argument("--database-url", default=None, help="override DATABASE_URL (e.g. the demo DB)")
    fc.set_defaults(func=_cmd_fix_countries)
    demo = sub.add_parser(
        "demo-seed", help="build a separate demo DB (var/demo.db) with the full Day-1 story"
    )
    demo.add_argument("--db", default="var/demo.db")
    demo.add_argument(
        "--day2",
        action="store_true",
        help="the Day-2 story on fakes: real agents and gates, seed mailbox, approvals left to click",
    )
    demo.set_defaults(func=_cmd_demo_seed)
    sa = sub.add_parser(
        "seed-account", help="create a local seed email account (no keys; mail goes to var/seed_mail)"
    )
    sa.add_argument("--address", default="ali@seed.paralax.local")
    sa.add_argument("--name", default="Ali from Paralax")
    sa.set_defaults(func=_cmd_seed_account)
    sr = sub.add_parser("seed-reply", help="simulate a prospect replying to one of our seed-sent messages")
    sr.add_argument("--message", required=True, help="our outbound message id")
    sr.add_argument("--text", required=True)
    sr.add_argument("--auto", action="store_true", help="mark as an out-of-office auto-reply")
    sr.set_defaults(func=_cmd_seed_reply)
    er = sub.add_parser("erase", help="erase a person's data on request and suppress them on every channel")
    er.add_argument("--email")
    er.add_argument("--phone")
    er.add_argument("--linkedin")
    er.add_argument("--person", help="person id")
    er.add_argument("--by", default="admin", help="who requested/processed it")
    er.set_defaults(func=_cmd_erase)
    dn = sub.add_parser("import-dnc", help="import a do-not-call list (CSV/TXT) into the suppression list")
    dn.add_argument("--file", required=True)
    dn.add_argument("--source", required=True, help='e.g. "TDRA DNCR extract 2026-11"')
    dn.set_defaults(func=_cmd_import_dnc)
    sc = sub.add_parser("safety-check", help="automated part of the half-day safety check before real sends")
    sc.add_argument("--no-tests", action="store_true", help="skip running the guardrail suite")
    sc.set_defaults(func=_cmd_safety_check)
    ev = sub.add_parser("eval", help="run an agent's test set and record the eval run (paralax eval <agent>)")
    ev.add_argument("rest", nargs=argparse.REMAINDER)
    ev.set_defaults(func=_cmd_eval)
    return parser


def _cmd_seed_account(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from paralax.db.models import AccountPool, SendingAccount
    from paralax.db.session import session_scope

    with session_scope() as s:
        if s.scalars(select(SendingAccount).where(SendingAccount.address == args.address)).first():
            print(f"Seed account {args.address} already exists.")
            return 0
        pool = s.scalars(select(AccountPool).where(AccountPool.name == "Seed pool (local)")).first()
        if pool is None:
            pool = AccountPool(channel="email", name="Seed pool (local)")
            s.add(pool)
            s.flush()
        s.add(
            SendingAccount(
                pool_id=pool.id,
                channel="email",
                provider="seed",
                address=args.address,
                display_name=args.name,
                status="active",
                prewarmed=True,
                timezone="Asia/Dubai",
            )
        )
    print(f"Seed account {args.address} created. Mail it sends lands in var/seed_mail/sent/.")
    return 0


def _cmd_seed_reply(args: argparse.Namespace) -> int:
    from paralax.adapters.impl.email_seed import write_reply
    from paralax.db.models import ContactPoint, Message, SendingAccount
    from paralax.db.session import session_scope

    with session_scope() as s:
        m = s.get(Message, args.message)
        if m is None or m.direction != "out" or not m.provider_message_id:
            print("No sent outbound message with that id.")
            return 2
        acc = s.get_one(SendingAccount, m.sending_account_id)
        cp = s.get_one(ContactPoint, m.contact_point_id)
        path = write_reply(
            to_account=acc.address,
            from_address=cp.value_normalized,
            in_reply_to=m.provider_message_id,
            subject=m.subject,
            text=args.text,
            auto_reply=args.auto,
        )
    print(f"Reply written to {path}. The next inbox poll picks it up.")
    return 0


def _cmd_erase(args: argparse.Namespace) -> int:
    from paralax.db.session import session_scope
    from paralax.services.erasure import erase

    if not (args.email or args.phone or args.linkedin or args.person):
        print("Give --email, --phone, --linkedin or --person.")
        return 2
    with session_scope() as s:
        res = erase(
            s,
            email=args.email,
            phone=args.phone,
            linkedin=args.linkedin,
            person_id=args.person,
            requested_by=args.by,
        )
    print(
        f"Erased: {len(res.people)} person(s), {res.contact_points} contact(s), {res.messages} message(s); "
        f"{res.leads_to_dnc} lead(s) moved to Do-not-contact; suppressed on every channel. "
        f"Request id {res.request_id}."
    )
    return 0


def _cmd_import_dnc(args: argparse.Namespace) -> int:
    from paralax.db.session import session_scope
    from paralax.services.dnc_import import import_dnc_file

    with session_scope() as s:
        res = import_dnc_file(s, args.file, source=args.source, created_by="cli")
    print(f"Read {res.read} numbers: {res.suppressed} suppressed on every channel, {res.invalid} invalid.")
    return 0


def _cmd_safety_check(args: argparse.Namespace) -> int:
    from paralax.core.config import get_settings
    from paralax.db.session import session_scope
    from paralax.services.safety_check import run_all

    with session_scope() as s:
        checks = run_all(s, get_settings(), run_tests=not args.no_tests)
    width = max(len(c.name) for c in checks)
    for c in checks:
        print(f"{c.status:4}  {c.name.ljust(width)}  {c.detail}")
    fails = [c for c in checks if c.status == "FAIL"]
    print()
    print(
        f"{len(fails)} FAIL. "
        + (
            "Real sends must NOT start."
            if fails
            else "Automated part passed; complete the manual red-team steps in docs/safety/SAFETY_CHECK.md."
        )
    )
    return 1 if fails else 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from paralax.training import cli_main

    return int(cli_main(list(args.rest)) or 0)


def _cmd_demo_seed(args: argparse.Namespace) -> int:
    from paralax.demo import seed, seed_day2

    if args.day2:
        out = seed_day2(args.db)
        path = str(out["path"])
        print(f"Day-2 demo database written to {path} ({out['sent']} emails sent to the seed mailbox).")
        print(f"Seed mail (.eml): {Path(str(out['seed_mail'])).as_posix()}/sent and /inbox")
        for p in out["pending_approvals"]:  # type: ignore[attr-defined]
            print(f"  waiting for you: {p}")
        if out["failed_jobs"]:
            print(f"warning: failed jobs: {out['failed_jobs']}", file=sys.stderr)
    else:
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
