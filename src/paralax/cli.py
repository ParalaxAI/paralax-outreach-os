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


def _cmd_set_password(args: argparse.Namespace, read_secret=None) -> int:  # type: ignore[no-untyped-def]
    """Set a user's dashboard password, typed twice at a hidden prompt (it never appears on screen, in a
    command line, the shell history or a log). For the owner on the server: no email needed."""
    import getpass

    from paralax.core.clock import SystemClock
    from paralax.db.events import record_event
    from paralax.db.session import session_scope
    from paralax.web.auth import get_user_by_email, hash_password, normalize_email

    ask = read_secret or getpass.getpass
    email = normalize_email(args.email)
    with session_scope() as session:
        user = get_user_by_email(session, email)
        if user is None:
            print(f"no user {email}", file=sys.stderr)
            return 2
        first = ask("New password (at least 8 characters, not shown): ")
        if len(first) < 8:
            print("too short: at least 8 characters", file=sys.stderr)
            return 2
        if ask("Type it again: ") != first:
            print("the two entries differ: nothing changed", file=sys.stderr)
            return 2
        user.password_hash = hash_password(first)
        user.active = True
        record_event(
            session,
            entity_type="user",
            entity_id=user.id,
            type="user.password_set",
            actor_type="user",
            actor_id="cli",
            payload={"email": email},
            clock=SystemClock(),
        )
    print(f"password set for {email}")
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
    sp = sub.add_parser("set-password", help="set a dashboard password at a hidden prompt (typed twice)")
    sp.add_argument("email")
    sp.set_defaults(func=_cmd_set_password)
    sub.add_parser("version", help="print the running code version").set_defaults(func=_cmd_version)
    sub.add_parser(
        "enquiry-scripts", help="ask the owner to approve every mystery-shop script (shown on Approvals)"
    ).set_defaults(func=_cmd_enquiry_scripts)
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
    sa.add_argument("--name", default="Paralax AI test inbox")
    sa.set_defaults(func=_cmd_seed_account)
    ca = sub.add_parser(
        "add-chat-account",
        help="register a real WhatsApp number or LinkedIn account connected through Unipile (no secrets)",
        description=(
            "Register a WhatsApp number or LinkedIn account already connected in Unipile. "
            "The Unipile API key stays in .env; nothing secret goes on the command line. "
            "Default daily limit: WhatsApp 20 messages; LinkedIn 60 actions, which covers messages, "
            "invitations and InMails PLUS profile reads and Sales Navigator searches "
            "(one budget; reads also capped at 50 a day)."
        ),
    )
    ca.add_argument("--channel", required=True, choices=sorted(CHAT_DEFAULT_DAILY))
    ca.add_argument("--address", required=True, help="E.164 number (WhatsApp) or LinkedIn handle")
    ca.add_argument("--name", required=True, help="whose account it is, e.g. the founder's name")
    ca.add_argument("--provider-account-ref", required=True, help="the account id Unipile shows")
    ca.add_argument("--roles", default="send,read", help="LinkedIn only: send,read (default) or read")
    ca.add_argument("--pool", default=None, help='pool name (default "<Channel> pool"); created if missing')
    ca.add_argument("--daily", type=int, default=None, help="daily limit (default: WhatsApp 20, LinkedIn 60)")
    ca.add_argument("--database-url", default=None, help="override DATABASE_URL")
    ca.set_defaults(func=_cmd_add_chat_account)
    tt = sub.add_parser(
        "treg-trial",
        help="Contact Finder trial: look a short list of people up on Treg, under a hard dollar cap",
        description=(
            "Reads a CSV (full_name, company_domain and/or linkedin_url), asks Treg for each person's work "
            "email and mobile with Treg's own check on, stops before --max-usd, and writes a report to var/. "
            "Needs TREG_API_TOKEN in .env. Writes nothing to the database and sends no message."
        ),
    )
    tt.add_argument("--people", required=True, help="CSV file of people to look up")
    tt.add_argument("--max-usd", type=float, default=3.0, help="hard spend cap for the whole run (default 3)")
    tt.add_argument("--channels", default="email,phone", help="email,phone (default) or just one of them")
    tt.add_argument("--dry-run", action="store_true", help="show what would be looked up and the worst cost")
    tt.set_defaults(func=_cmd_treg_trial)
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
    rt = sub.add_parser(
        "retention",
        help="erase people who never replied, RETENTION_MONTHS after last contact (--dry-run: list only)",
    )
    rt.add_argument("--dry-run", action="store_true", help="show who would be erased; change nothing")
    rt.add_argument("--months", type=int, default=None, help="override RETENTION_MONTHS (default 6)")
    rt.add_argument("--database-url", default=None, help="override DATABASE_URL")
    rt.set_defaults(func=_cmd_retention)
    ea = sub.add_parser(
        "email-auth-check",
        help="look up SPF, DKIM and DMARC for every sending domain now and store the result",
    )
    ea.add_argument("--database-url", default=None, help="override DATABASE_URL")
    ea.set_defaults(func=_cmd_email_auth_check)
    ai = sub.add_parser(
        "add-email-inbox",
        help="connect an inbox Paralax sends cold email from (the password stays in .env, by name only)",
    )
    ai.add_argument("--address", required=True, help="e.g. ali@paralax.si")
    ai.add_argument("--sender-name", required=True, help="who it belongs to, e.g. Aliasger Bhanpurawala")
    ai.add_argument("--secret-ref", required=True, help="NAME of the .env setting holding its app password")
    ai.add_argument(
        "--preset", default="google_workspace", choices=["google_workspace", "microsoft365", "custom"]
    )
    ai.add_argument("--host", default="", help="SMTP host (custom only)")
    ai.add_argument("--port", default="", help="SMTP port (custom only)")
    ai.add_argument("--security", default="", help="ssl or starttls (custom only)")
    ai.add_argument("--imap-host", default="", help="IMAP host (custom only)")
    ai.add_argument("--imap-port", default="", help="IMAP port (custom only)")
    ai.add_argument("--start-per-day", default="")  # empty = the 50-a-day inbox ceiling
    ai.add_argument("--max-per-day", default="")
    ai.add_argument("--cold-sends-from", default="", help="YYYY-MM-DD; default 14 days from today")
    ai.set_defaults(func=_cmd_add_email_inbox)
    ic = sub.add_parser(
        "email-inbox-check", help="sign in to an inbox's sending and reading servers (sends nothing)"
    )
    ic.add_argument("--address", required=True)
    ic.set_defaults(func=_cmd_email_inbox_check)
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
    dw = sub.add_parser("demo-whatsapp", help="WhatsApp showcase: prepare a demo database, then run the demo")
    dw.add_argument("action", choices=["prepare", "run"])
    dw.add_argument("--db", default="var/demo_wa.db")
    dw.set_defaults(func=_cmd_demo_whatsapp)
    mp = sub.add_parser("mystery-pilot", help="show or raise a campaign's mystery-shop pilot cap")
    mp.add_argument("--campaign", required=True)
    mp.add_argument("--cap", type=int, default=None)
    mp.set_defaults(func=_cmd_mystery_pilot)
    sr = sub.add_parser("size-report", help="spread of real company sizes in a campaign vs the thresholds")
    sr.add_argument("--campaign", required=True)
    sr.add_argument("--industry", default="used_car_dealers", help="key in the Qualifier's size_thresholds")
    sr.set_defaults(func=_cmd_size_report)
    cs = sub.add_parser("conversation-status", help="replies, answer time, handovers, silent leads")
    cs.add_argument("--campaign", required=True)
    cs.add_argument("--silent-days", type=int, default=5, help="working days without a reply to list a lead")
    cs.set_defaults(func=_cmd_conversation_status)
    an = sub.add_parser("analyst-status", help="which KPIs are measurable yet, test traffic left out")
    an.add_argument("--campaign", required=True)
    an.set_defaults(func=_cmd_analyst_status)
    op = sub.add_parser("operator-status", help="when the queue clears, how each number is doing, email gaps")
    op.add_argument("--campaign", required=True)
    op.set_defaults(func=_cmd_operator_status)
    cf = sub.add_parser("copywriter-failures", help="self-checks that make the Copywriter rewrite or stop")
    cf.add_argument("--campaign", required=True)
    cf.set_defaults(func=_cmd_copywriter_failures)
    pc = sub.add_parser("card-coverage", help="named people with 0, 1 or 2+ usable hooks, and why not")
    pc.add_argument("--campaign", required=True)
    pc.add_argument("--wave", type=int, default=1)
    pc.set_defaults(func=_cmd_card_coverage)
    cc = sub.add_parser("contact-coverage", help="per approved company: what is verified, pending and why")
    cc.add_argument("--campaign", required=True)
    cc.set_defaults(func=_cmd_contact_coverage)
    cr = sub.add_parser("channel-results", help="real sends, replies, meetings per channel vs forecast")
    cr.add_argument("--campaign", required=True)
    cr.set_defaults(func=_cmd_channel_results)
    rs = sub.add_parser("research-status", help="per company: what the research measured, skipped, awaits")
    rs.add_argument("--campaign", required=True)
    rs.set_defaults(func=_cmd_research_status)
    bc = sub.add_parser("buyer-coverage", help="how many approved target companies got a named person")
    bc.add_argument("--campaign", required=True)
    bc.set_defaults(func=_cmd_buyer_coverage)
    bk = sub.add_parser("backup", help="verified backup of the SQLite database into var/backups")
    bk.add_argument("--dir", default="var/backups")
    bk.add_argument("--keep", type=int, default=14)
    bk.set_defaults(func=_cmd_backup)
    ic = sub.add_parser(
        "import-companies", help="load your company list (xlsx/csv) into a campaign (dry run by default)"
    )
    ic.add_argument("--campaign", required=True)
    ic.add_argument("--file", required=True)
    ic.add_argument("--apply", action="store_true")
    ic.add_argument(
        "--numbers-public",
        action="store_true",
        help="I confirm these are the companies' own published business numbers",
    )
    ic.set_defaults(func=_cmd_import_companies)
    gl = sub.add_parser("go-live", help="show the go-live hold, or hold (going live is on Home only)")
    gl.add_argument("action", choices=["status", "hold"])
    gl.add_argument("--reason", default="")
    gl.set_defaults(func=_cmd_go_live)
    wt = sub.add_parser("whatsapp-test", help="real WhatsApp test to OWNER_TEST_WHATSAPP only (your phone)")
    wt.add_argument("action", choices=["send", "replies"])
    wt.add_argument("--kind", choices=["outreach", "mystery-shop"], default="outreach")
    wt.set_defaults(func=_cmd_whatsapp_test)
    lt = sub.add_parser(
        "linkedin-test",
        help="real LinkedIn test, from this laptop straight to Unipile, to OWNER_TEST_LINKEDIN profiles only",
    )
    lt.add_argument("action", choices=["check", "invite", "message", "replies"])
    lt.add_argument("--to", default="", help="a profile URL listed in OWNER_TEST_LINKEDIN")
    lt.add_argument("--account", default=None, help="part of the account name, if several")
    lt.set_defaults(func=_cmd_linkedin_test)
    wd = sub.add_parser(
        "whatsapp-dry-run",
        help="simulate one WhatsApp sending day on the fake transport and print a plain-English report",
        description=(
            "Plans and runs a day of WhatsApp first messages on a simulated clock, on the FAKE transport "
            "only (refuses if any account uses a real provider). Without --database-url it builds a scratch "
            "database with a test campaign. Nothing is sent to a real number."
        ),
    )
    wd.add_argument("--database-url", default=None, help="run on this DB (every account must be fake)")
    wd.add_argument("--campaign", default=None, help="campaign name (default: latest with a released batch)")
    wd.add_argument("--seed", type=int, default=7, help="random seed for the send gaps (repeatable runs)")
    wd.add_argument("--date", default=None, help="simulate this day (YYYY-MM-DD, from 09:00 Dubai time)")
    wd.set_defaults(func=_cmd_whatsapp_dry_run)
    lr = sub.add_parser(
        "linkedin-rehearsal",
        help="three simulated LinkedIn days on a fake LinkedIn: what is sent, when, and every guardrail",
        description=(
            "Builds a scratch database with a fake LinkedIn account and plays Monday to Wednesday "
            "through the real planner, send gates and outbox: connection requests, the message after an "
            "accept, the caps, no chasing, a LinkedIn warning, and testing mode. Never touches the real "
            "database or Unipile."
        ),
    )
    lr.add_argument("--seed", type=int, default=11, help="random seed for the send gaps (repeatable runs)")
    lr.set_defaults(func=_cmd_linkedin_rehearsal)
    wh = sub.add_parser(
        "waha",
        help="run the local WAHA WhatsApp server (deploy/waha/docker-compose.yml): up, down or status",
        description=(
            "Wraps `docker compose -f deploy/waha/docker-compose.yml --env-file .env`. "
            "`down` keeps the session volume (the WhatsApp logins). `status` shows the container and "
            "whether the WAHA API answers with our key; it prints no secrets."
        ),
    )
    wh.add_argument("action", choices=["up", "down", "status"])
    wh.set_defaults(func=_cmd_waha)
    return parser


def _cmd_waha(args: argparse.Namespace) -> int:
    from paralax.waha_local import main as waha_main

    return waha_main(args.action)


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


# Starting daily limits for a newly connected chat account. LinkedIn's is the account's ONE activity budget:
# messages, invitations and InMails plus profile reads and Sales Navigator searches (owner decision
# 2026-11-09; reads are separately capped at 50 a day inside it). Raising either is a Gate 4 decision.
CHAT_DEFAULT_DAILY = {"whatsapp": 20, "linkedin": 60}
CHAT_ROLES = frozenset({"send", "read"})


def _cmd_treg_trial(args: argparse.Namespace) -> int:
    from pathlib import Path

    from paralax.adapters.impl._common import AdapterNotConfigured, adapter_settings
    from paralax.adapters.impl.contact_vendor_treg import TregContactVendor
    from paralax.core.clock import SystemClock
    from paralax.services.treg_trial import read_people, run_trial, write_report

    path = Path(args.people)
    if not path.is_file():
        print(f"No such file: {path}", file=sys.stderr)
        return 2
    if not 0 < args.max_usd <= 50:
        print("--max-usd must be above 0 and at most 50.", file=sys.stderr)
        return 2
    channels = [c.strip() for c in args.channels.split(",") if c.strip() in ("email", "phone")]
    if not channels:
        print("--channels must be email, phone, or email,phone.", file=sys.stderr)
        return 2
    people = read_people(path)
    if not people:
        print("The CSV has no rows.", file=sys.stderr)
        return 2
    clock = SystemClock()
    if args.dry_run:
        from paralax.adapters.impl.contact_vendor_treg import MAX_COST_USD

        n = sum(1 for p in people if p.linkedin_url or (p.full_name and p.company_domain))
        worst = MAX_COST_USD["basic"] * len(channels) * n
        print(
            f"{len(people)} people, {n} with enough to look up. Worst case ${worst:.2f}; "
            f"the run stops before ${args.max_usd:.2f}. Nothing was called."
        )
        return 0
    try:
        s = adapter_settings()
        vendor = TregContactVendor(s.treg_api_token.get_secret_value(), base_url=s.treg_base_url, clock=clock)
    except AdapterNotConfigured:
        print("TREG_API_TOKEN is not set in .env.", file=sys.stderr)
        return 2
    now = clock.now()
    try:
        res = run_trial(vendor, people, max_usd=args.max_usd, channels=channels, now=now)
    finally:
        vendor.close()
    report = write_report(res, out_dir=Path("var"), now=now, max_usd=args.max_usd)
    print(res.summary(args.max_usd))
    print(f"Report (contacts included, stays on this machine): {report}")
    return 0


def _cmd_add_chat_account(args: argparse.Namespace) -> int:
    import os

    if args.database_url:
        os.environ["DATABASE_URL"] = args.database_url
        from paralax.core.config import get_settings

        get_settings.cache_clear()
    from sqlalchemy import select

    from paralax.db.models import AccountPool, SendingAccount
    from paralax.db.session import session_scope

    channel = args.channel
    address = (args.address or "").strip()
    name = (args.name or "").strip()
    ref = (args.provider_account_ref or "").strip()
    if not address or not name or not ref:
        print("--address, --name and --provider-account-ref must not be empty.", file=sys.stderr)
        return 2
    roles = [r.strip() for r in (args.roles or "").split(",") if r.strip()]
    if not roles or not set(roles) <= CHAT_ROLES:
        print("--roles must be send,read or read.", file=sys.stderr)
        return 2
    if channel == "whatsapp" and set(roles) != CHAT_ROLES:
        print("--roles only applies to LinkedIn accounts.", file=sys.stderr)
        return 2
    if channel == "whatsapp":
        from paralax.domain.never_send import is_never_send

        if is_never_send(address):
            print("This number is on the never-send-from list (PARALAX_NEVER_SEND_FROM).", file=sys.stderr)
            return 2
    daily = args.daily if args.daily is not None else CHAT_DEFAULT_DAILY[channel]
    if daily < 1:
        print("--daily must be at least 1.", file=sys.stderr)
        return 2
    pool_name = (args.pool or "").strip() or f"{'WhatsApp' if channel == 'whatsapp' else 'LinkedIn'} pool"
    label = "WhatsApp number" if channel == "whatsapp" else "LinkedIn account"

    with session_scope() as s:
        existing = s.scalars(
            select(SendingAccount).where(SendingAccount.channel == channel, SendingAccount.address == address)
        ).first()
        if existing is not None:
            print(f"{label} {address} already exists; nothing changed.")
            return 0
        pool = s.scalars(
            select(AccountPool).where(AccountPool.name == pool_name, AccountPool.channel == channel)
        ).first()
        if pool is None:
            pool = AccountPool(channel=channel, name=pool_name)
            s.add(pool)
            s.flush()
            print(f"Created pool {pool_name}.")
        from paralax.orchestrator.account_health import PoolPausedForReview, ensure_pool_accepts_accounts

        try:
            ensure_pool_accepts_accounts(
                s, pool.id
            )  # locked: a complaint spike is never answered with accounts
        except PoolPausedForReview:
            print(
                f"{pool_name} is paused for review after a complaint spike; no account can be added.",
                file=sys.stderr,
            )
            return 2
        config: dict[str, object] = {}
        if channel == "linkedin":
            config["roles"] = [r for r in ("send", "read") if r in roles]
        s.add(
            SendingAccount(
                pool_id=pool.id,
                channel=channel,
                provider="unipile",
                address=address,
                display_name=name,
                provider_account_ref=ref,
                config=config,
                status="active",
                timezone="Asia/Dubai",
                default_daily_volume=daily,
                current_daily_volume=daily,
            )
        )
    what = "actions a day (messages + profile reads)" if channel == "linkedin" else "messages a day"
    print(f"{label} {address} ({name}) added to {pool_name}: up to {daily} {what}.")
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


def _cmd_add_email_inbox(args: argparse.Namespace) -> int:
    from paralax.core.clock import SystemClock
    from paralax.db.session import session_scope
    from paralax.orchestrator.account_health import PoolPausedForReview
    from paralax.services.email_auth import DnsUnavailable, refresh_domains
    from paralax.services.email_inboxes import add_inbox, check_form, secret_is_set

    clock = SystemClock()
    form = check_form(
        {
            "address": args.address,
            "sender_name": args.sender_name,
            "secret_ref": args.secret_ref,
            "preset": args.preset,
            "host": args.host,
            "port": args.port,
            "security": args.security,
            "imap_host": args.imap_host,
            "imap_port": args.imap_port,
            "start_per_day": args.start_per_day,
            "max_per_day": args.max_per_day,
            "cold_sends_from": args.cold_sends_from,
        },
        today=clock.now().date(),
    )
    if not form.ok:
        for k, m in form.errors.items():
            print(f"{k}: {m}", file=sys.stderr)
        return 2
    for warning in form.warnings:  # danger lines save anyway (owner, 12 Dec 2026)
        print(f"Warning: {warning}", file=sys.stderr)
    with session_scope() as s:
        try:
            acc = add_inbox(s, form, clock=clock, user_id="cli")
        except (ValueError, PoolPausedForReview) as exc:
            print(str(exc) or "the email pool is paused for review", file=sys.stderr)
            return 2
        try:
            refresh_domains(s, clock=clock, domain_ids=[acc.domain_id] if acc.domain_id else None)
        except DnsUnavailable:
            pass
        v = form.values
        print(
            f"{acc.address} ({acc.display_name}) connected. No email before "
            f"{v['cold_sends_from']:%Y-%m-%d}; then {acc.current_daily_volume} a day, rising by approved "
            f"steps to {acc.default_daily_volume}."
        )
        if not secret_is_set(acc.secret_ref):
            print(
                f"Next: put the inbox's app password in .env as {acc.secret_ref}=..., then restart and run "
                f"paralax email-inbox-check --address {acc.address}"
            )
    return 0


def _cmd_email_inbox_check(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from paralax.db.models import SendingAccount
    from paralax.db.session import session_scope
    from paralax.services.email_inboxes import try_sign_in

    with session_scope() as s:
        acc = s.scalars(
            select(SendingAccount).where(
                SendingAccount.channel == "email", SendingAccount.address == args.address.strip().lower()
            )
        ).first()
        if acc is None:
            print(f"No email inbox {args.address} is connected.", file=sys.stderr)
            return 2
        res = try_sign_in(acc)
    print(f"Sending (SMTP): {res.smtp}")
    print(f"Reading (IMAP): {res.imap}")
    return 0 if res.ok else 1


def _cmd_email_auth_check(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from paralax.core.clock import SystemClock
    from paralax.db.models import SendingDomain
    from paralax.db.session import make_engine, session_factory, session_scope
    from paralax.services.email_auth import problem_words, refresh_domains

    factory = session_factory(make_engine(args.database_url)) if args.database_url else None
    with session_scope(factory) as s:
        res = refresh_domains(s, clock=SystemClock())
        rows = list(s.scalars(select(SendingDomain).order_by(SendingDomain.domain)))
        if not rows:
            print("No sending domains yet. Add one on the Accounts page first.")
            return 0
        for d in rows:
            info = dict((d.reputation or {}).get("dns_auth") or {})
            flags = " ".join(
                f"{k.upper()} {'ok' if v else 'MISSING'}"
                for k, v in (("spf", d.spf_ok), ("dkim", d.dkim_ok), ("dmarc", d.dmarc_ok))
            )
            print(f"{d.domain}: {flags}")
            for code in info.get("problems") or []:
                print(f"  - {problem_words(code)}")
    for name in res["dns_unavailable"]:
        print(f"{name}: DNS could not be reached; kept the last result.")
    return 1 if res["failing"] else 0


def _cmd_retention(args: argparse.Namespace) -> int:
    from paralax.db.session import make_engine, session_factory, session_scope
    from paralax.services.retention import run_retention

    factory = session_factory(make_engine(args.database_url)) if args.database_url else None
    with session_scope(factory) as s:
        res = run_retention(s, months=args.months, dry_run=args.dry_run)
        if args.dry_run:
            s.rollback()
    verb = "Would erase" if res.dry_run else "Erased"
    print(
        f"{verb} {len(res.candidates)} person(s) who never replied and were last contacted on or before "
        f"{res.cutoff:%Y-%m-%d} ({res.months} months). Suppression entries are kept."
    )
    for c in res.candidates:
        kept = f"  business contacts kept {len(c.keep_contact_point_ids)}" if c.keep_contact_point_ids else ""
        print(
            f"  person {c.person_id}  last contact {c.last_contact_at:%Y-%m-%d}  leads {len(c.lead_ids)}"
            + kept
        )
    print(f"{verb} {len(res.lines)} personal number(s) used as a company number (company records are kept).")
    for ln in res.lines:
        print(f"  contact point {ln.contact_point_id}  company {ln.company_id}  ({ln.why})")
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


def _cmd_enquiry_scripts(args: argparse.Namespace) -> int:
    """Put every mystery-shop script up for the owner's approval and print it as the company would see it."""
    import sys

    from paralax.core.clock import SystemClock
    from paralax.db.session import session_scope
    from paralax.services.enquiry_scripts import request_all

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Arabic lines on a Windows console
    with session_scope() as s:
        rows = request_all(s, clock=SystemClock())
    for r in rows:
        c = r["content"]
        state = {"none": "now waiting for your approval", "pending": "waiting for your approval"}.get(
            r["status"], r["status"]
        )
        print(
            f"{r['archetype_id']}  {r['script']}  ({c['type']}, {c['language']}, band {c['band']}): {state}"
        )
        for i, m in enumerate(c["messages"], 1):
            print(f"  {i}. {m['text']}")
        print(f"  closing: {c['closing_line']}")
        print(f"  if asked 'are you a bot?': {c['bot_answer']}")
    return 0


def _cmd_go_live(args: argparse.Namespace) -> int:
    """Show or set the go-live hold. Going live is only possible from Home (an admin's click)."""
    from paralax.core.clock import SystemClock
    from paralax.db.session import session_scope
    from paralax.services import ops

    with session_scope() as s:
        if args.action == "hold":
            ops.set_go_live_hold(
                s, held=True, user=None, reason=args.reason or "testing", clock=SystemClock()
            )
        held = ops.is_held(s)
    print(
        "Held: testing mode, nothing reaches a real company." if held else "Live: approved messages go out."
    )
    return 0


def _cmd_demo_whatsapp(args: argparse.Namespace) -> int:
    """The WhatsApp showcase: prepare a demo database, then run the demo worker (see demo_whatsapp.py)."""
    from pathlib import Path

    from paralax import demo_whatsapp

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    db = Path(args.db)
    if args.action == "prepare":
        out = demo_whatsapp.prepare(db)
        print(f"Demo database ready: {out['db']} (your WhatsApp number {out['number']}, testing mode ON).")
        print(f"Open the dashboard on it:  paralax web --database-url sqlite:///{db.as_posix()} --port 8001")
        print(f"Login: {out['login'][0]} / {out['login'][1]}")
        print("Suggested brief for the demo:")
        for k, v in demo_whatsapp.SUGGESTED_BRIEF.items():
            print(f"  {k}: {v}")
        print("Then run the agents:  paralax demo-whatsapp run")
        return 0
    demo_whatsapp.run(db)
    return 0


def _cmd_mystery_pilot(args: argparse.Namespace) -> int:
    """Show a campaign's mystery-shop pilot (switch, cap, enquiries sent) or raise its cap (owner action)."""
    from sqlalchemy import func, select

    from paralax.core.clock import SystemClock
    from paralax.db.models import Campaign, ResearchEnquiry
    from paralax.db.session import session_scope
    from paralax.services.campaign_options import option, pilot_cap, set_pilot_cap

    with session_scope() as s:
        camp = s.get(Campaign, args.campaign)
        if camp is None:
            print(f"No campaign {args.campaign}.")
            return 1
        if args.cap is not None:
            try:
                set_pilot_cap(s, camp, args.cap, user_id="owner-cli", clock=SystemClock())
            except ValueError as exc:
                print(f"Not changed: {exc}")
                return 1
        sent = s.scalar(select(func.count(ResearchEnquiry.id)).where(ResearchEnquiry.campaign_id == camp.id))
        cap = pilot_cap(camp)
        on = option(camp, "mystery_shop_pilot")
        print(
            f"Campaign {camp.name}: pilot switch {'ON' if on else 'off'}, "
            f"cap {cap or 'default (5)'}, sent {sent}."
        )
    return 0


def _cmd_size_report(args: argparse.Namespace) -> int:
    """How big the campaign's companies really are, set against the Qualifier's current 'big' thresholds."""
    from paralax.agents.knowledge import KnowledgeBase
    from paralax.db.session import session_scope
    from paralax.services.size_report import size_distribution

    cfg = KnowledgeBase.load("qualifier").defaults.get("size_thresholds") or {}
    thresholds = {
        k: {"big": float(v["big"])}
        for k, v in (cfg.get(args.industry) or {}).items()
        if isinstance(v, dict) and "big" in v
    }
    with session_scope() as s:
        rep = size_distribution(s, args.campaign, thresholds=thresholds)
    print(f"{rep['companies']} companies in the campaign.")
    if not rep["kinds"]:
        print("No size numbers recorded yet (the Market Mapper records branches, listings and so on).")
        return 0
    for kind, e in rep["kinds"].items():
        line = (
            f"{kind}: n={e['n']} min={e['min']:g} p25={e['p25']:g} median={e['median']:g} "
            f"p75={e['p75']:g} p90={e['p90']:g} max={e['max']:g}"
        )
        if "big_at" in e:
            line += f" | 'big' now at {e['big_at']:g}: {e['counted_big']} of {e['n']} count as big"
        print(line)
    return 0


def _cmd_conversation_status(args: argparse.Namespace) -> int:
    """Replies by label, how fast they were answered, open handovers, and who has gone quiet."""
    from paralax.db.session import session_scope
    from paralax.services.conversation_status import conversation_status
    from paralax.services.silent_leads import silent_leads

    with session_scope() as s:
        st = conversation_status(s, args.campaign)
        quiet = silent_leads(s, args.campaign, working_days=args.silent_days)
    print(
        f"{st['replies']} repl(ies) handled ({st['auto_replies_excluded']} auto-replies not counted); "
        f"{st['handovers_open']} handover(s) still open; "
        f"{st['asked_not_to_be_contacted']} asked not to be contacted."
    )
    if st["labels"]:
        print("By label: " + ", ".join(f"{k} {v}" for k, v in sorted(st["labels"].items())))
    if st["median_response_working_minutes"] is not None:
        mark = "meets" if st["response_target_met"] else "misses"
        minutes = st["median_response_working_minutes"]
        print(f"Median answer time {minutes:.0f} working minutes, which {mark} the 15 target.")
    if st["reply_numbers_kept"]:
        print(f"{st['reply_numbers_kept']} reply(ies) gave us a number, kept for the Contact Finder.")
    print()
    if not quiet:
        print(f"Nobody has been silent for {args.silent_days}+ working days.")
    else:
        print(f"{len(quiet)} compan(ies) silent for {args.silent_days}+ working days:")
        for r in quiet:
            print(
                f"  {r['company']} ({r['person']}, {r['channel']}): {r['working_days_silent']} days. "
                f"{r['suggested_next_step']}"
            )
    return 0


def _cmd_analyst_status(args: argparse.Namespace) -> int:
    """Which KPI cards are measurable yet, what the others wait for, and the test traffic left out."""
    from paralax.agents.analyst import kpis as live
    from paralax.agents.analyst.review import analyst_defaults
    from paralax.core.clock import SystemClock
    from paralax.db.session import session_scope

    with session_scope() as s:
        m = live.campaign_kpis(s, args.campaign, now=SystemClock().now(), d=analyst_defaults())
    r, t = m["readiness"], m["testing_traffic_excluded"]
    print(
        f"{r['measurable']} KPI(s) measurable, {r['insufficient_data']} waiting for more data, "
        f"{r['not_measurable']} cannot be measured yet."
    )
    if t["sends"] or t["owner_replies"]:
        print(f"Left out as testing traffic: {t['sends']} test send(s), {t['owner_replies']} owner reply(s).")
    for w in r["waiting_for"]:
        print(f"  {w['key']}: has {w['have']}; {w['needs']}")
    return 0


def _cmd_operator_status(args: argparse.Namespace) -> int:
    """The Channel Operator at a glance: the send queue against the caps, each number's health, email gaps."""
    from paralax.db.session import session_scope
    from paralax.services.email_readiness import email_readiness
    from paralax.services.number_health import number_health
    from paralax.services.send_schedule import send_schedule

    with session_scope() as s:
        plan = send_schedule(s, args.campaign)
        health = number_health(s)
    print(plan["text"])
    if plan["waiting_for_approval"]:
        print(f"{plan['waiting_for_approval']} more first message(s) are still waiting for approval.")
    for n in plan["numbers"]:
        print(
            f"  {n['number']}: {n['stage']}; {n['left_today']} new chats left today "
            f"(cap {n['new_chats_today_cap']})."
        )
    for d in plan["days"][:10]:
        print(f"    {d['date']}: {d['new_chats']} new chats")
    print()
    for h in health:
        flag = f"  NEEDS ATTENTION: {', '.join(h['needs_attention'])}" if h["needs_attention"] else ""
        print(f"{h['number']} ({h['status']}){flag}")
        for name, sig in h["signals"].items():
            extra = f" [{sig['measured']}]" if sig.get("measured") else ""
            print(f"    {name.replace('_', ' ')}: {sig['value']} -> {sig['state']}{extra}")
        if h["note"]:
            print(f"    {h['note']}")
    print()
    em = email_readiness()
    print(em["text"])
    for row in em["rules"]:
        if row["status"] != "built":
            print(f"    {row['rule']} {row['status'].replace('_', ' ')}: {row['needs']}")
    return 0


def _cmd_copywriter_failures(args: argparse.Namespace) -> int:
    """How often the Copywriter had to rewrite or escalate, and which checks caused it."""
    from paralax.db.session import session_scope
    from paralax.services.copywriter_failures import copywriter_failures

    with session_scope() as s:
        rep = copywriter_failures(s, args.campaign)
    if not rep["drafted"]:
        print("No messages drafted yet.")
        return 0
    print(
        f"{rep['drafted']} drafted: {rep['written']} written ({rep['needed_a_rewrite']} needed a rewrite), "
        f"{rep['escalated']} handed to a person ({rep['escalated_share']:.0%})."
    )
    for title, key in (("Made it rewrite", "rewrite_reasons"), ("Made it give up", "escalation_reasons")):
        if rep[key]:
            print(title + ":")
            for code, n in rep[key].items():
                print(f"    {n} x {code}")
    return 0


def _cmd_card_coverage(args: argparse.Namespace) -> int:
    """After the Person Profiler: named people with two or more usable hooks, and why the rest have fewer."""
    from paralax.db.session import session_scope
    from paralax.services.card_coverage import card_coverage

    with session_scope() as s:
        rep = card_coverage(s, args.campaign, wave=args.wave)
    if not rep["named_people"]:
        print(f"No named wave-{rep['wave']} people on approved companies yet.")
        return 0
    h = rep["hooks"]
    print(
        f"{rep['named_people']} named wave-{rep['wave']} people: {h['two_or_more']} with 2+ hooks, "
        f"{h['one']} with 1, {h['none']} with none. "
        f"{rep['with_a_hook_about_the_person']} have a hook about the person."
    )
    verdict = "meets" if rep["meets_target"] else "is below"
    share, target = rep["share_with_two_or_more"], rep["target_share"]
    print(f"{share:.0%} have 2+ hooks, which {verdict} the {target:.0%} target.")
    for why, n in rep["reasons"].items():
        print(f"    {n}: {why}")
    return 0


def _cmd_contact_coverage(args: argparse.Namespace) -> int:
    """After the Contact Finder: per channel, how many approved companies are verified, pending (and why)."""
    from paralax.db.session import session_scope
    from paralax.services.contact_coverage import CHANNELS, contact_coverage

    with session_scope() as s:
        rep = contact_coverage(s, args.campaign)
    print(f"{rep['approved_companies']} approved target companies.")
    for ch in CHANNELS:
        c = rep["channels"][ch]
        print(
            f"{ch}: {c['verified']} verified, {c['risky']} risky, {c['pending']} pending, "
            f"{c['failed']} failed, {c['none']} none."
        )
        for why, n in c["pending_reasons"].items():
            print(f"    {n} pending: {why}")
    print(rep["whatsapp_queue"]["text"])
    return 0


def _cmd_channel_results(args: argparse.Namespace) -> int:
    """People contacted, replies and meetings per channel, read against the forecast with an honest label."""
    from paralax.db.session import session_scope
    from paralax.services.channel_results import channel_results

    with session_scope() as s:
        rep = channel_results(s, args.campaign)
    if not rep["channels"]:
        print("No sends yet on any channel.")
        return 0
    for ch, c in rep["channels"].items():
        print(f"{ch}: {c['people_contacted']} contacted, {c['replied']} replied, {c['meetings']} meetings.")
        if c["test_sends_not_counted"]:
            print(f"    {c['test_sends_not_counted']} test send(s) to your own phone are not counted.")
        if c["read"]:
            print(f"    {c['read']['label']}: {c['read']['text']}")
    return 0


def _cmd_research_status(args: argparse.Namespace) -> int:
    """Per company: methods run and skipped (with why), findings, the enquiry state, and a flag when thin."""
    from paralax.db.session import session_scope
    from paralax.services.research_status import research_status

    with session_scope() as s:
        rows = research_status(s, args.campaign)
    if not rows:
        print("No companies in that campaign.")
        return 0
    thin = 0
    for r in rows:
        mark = f"  [{r['flag']}]" if r["flag"] else ""
        thin += bool(r["flag"])
        print(
            f"{r['company']}: {r['measured']} measured of {r['findings']} findings, enquiry {r['enquiry']}, "
            f"methods run {', '.join(r['methods_run']) or 'none'}{mark}"
        )
        for why in r["methods_skipped"]:
            print(f"    skipped {why}")
        if r["rank_progress"]:
            print(f"    report v{r['report_version']}: {r['rank_progress']}")
    print(f"{len(rows)} companies, {thin} flagged.")
    return 0


def _cmd_buyer_coverage(args: argparse.Namespace) -> int:
    """After the Buyer Mapper: named people vs company contacts vs not mapped, for the approved targets."""
    from paralax.db.session import session_scope
    from paralax.services.buyer_coverage import buyer_coverage

    with session_scope() as s:
        rep = buyer_coverage(s, args.campaign)
    print(
        f"{rep['target_companies']} approved target companies: "
        f"{rep['with_named_person']} with a named person "
        f"({rep['named_share']:.0%}), {rep['company_contact_only']} company contact only, "
        f"{rep['not_mapped_yet']} not mapped yet."
    )
    if rep["named_people"]:
        print(
            f"{rep['named_people']} named people, {rep['people_per_company']} per company; "
            f"by wave {rep['by_wave']}."
        )
    lists = (("Company contact only", "company_contact_only_names"), ("Not mapped", "not_mapped_names"))
    for label, key in lists:
        if rep[key]:
            print(f"{label}: {', '.join(rep[key])}")
    return 0


def _cmd_backup(args: argparse.Namespace) -> int:
    """A verified copy of the SQLite database in var/backups (keeps the newest N)."""
    from pathlib import Path

    from paralax.core.config import get_settings
    from paralax.services.backup import BackupError, backup_sqlite, sqlite_path

    try:
        out = backup_sqlite(sqlite_path(get_settings().database_url), Path(args.dir), keep=args.keep)
    except BackupError as exc:
        print(f"Backup failed: {exc}")
        return 1
    print(f"Backup saved and verified: {out} (keeping the newest {args.keep}).")
    return 0


def _cmd_import_companies(args: argparse.Namespace) -> int:
    """Load the owner's company list (xlsx or csv) into a campaign. Without --apply it only reports."""
    from paralax.core.clock import SystemClock
    from paralax.db.models import Campaign
    from paralax.db.session import session_scope
    from paralax.orchestrator.pipeline import start_imported_research
    from paralax.services import company_import as ci

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        plan = ci.parse(args.file)
    except (ValueError, OSError) as exc:
        print(f"Cannot read the file: {exc}")
        return 1
    print("Read the file:", ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in plan.summary().items()))
    for line in plan.skipped[:10]:
        print("  skipped:", line)
    for line in plan.issues[:20]:
        print("  check:", line)
    if len(plan.issues) > 20:
        print(f"  ... and {len(plan.issues) - 20} more to check")
    if not args.apply:
        print("Nothing stored (dry run). Add --apply to import. Nobody is contacted by importing.")
        return 0
    with session_scope() as s:
        camp = s.get(Campaign, args.campaign)
        if camp is None:
            print(f"No campaign {args.campaign}.")
            return 1
        res = ci.apply(
            s,
            camp,
            plan,
            numbers_public=args.numbers_public,
            source_name=Path(args.file).name,
            clock=SystemClock(),
        )
        started = start_imported_research(s, camp.id, SystemClock()) if camp.approved_brief_id else 0
    print(
        f"Imported {res.created} companies ({res.contacts} contact details); "
        f"{res.already_there} were already there."
    )
    for line in res.blocked_by_dnc:
        print("  not imported (do-not-contact):", line)
    print(
        f"Research queued for {started} companies."
        if started
        else "Research starts when the brief is approved (or the research plan is approved)."
    )
    return 0


def _cmd_whatsapp_test(args: argparse.Namespace) -> int:
    """Real WhatsApp test messages to the owner's own phone (OWNER_TEST_WHATSAPP) and nobody else."""
    from paralax.core.clock import SystemClock
    from paralax.core.config import get_settings
    from paralax.db.session import session_scope
    from paralax.orchestrator import owner_test

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    clock = SystemClock()
    try:
        with session_scope() as s:
            if args.action == "send":
                got = owner_test.send(
                    s, kind=args.kind.replace("-", "_"), settings=get_settings(), clock=clock
                )
                print(f"Sent the {got['kind'].replace('_', ' ')} test to your number {got['to']}:")
                print(f"  {got['text']}")
                return 0
            rows = owner_test.replies(s, clock=clock)
    except owner_test.OwnerTestRefused as exc:
        print(f"Not sent: {exc}")
        return 1
    if not rows:
        print("No replies from your number in the test chats yet.")
    for r in rows:
        print(f"{r['at']}  ({r['kind']} test)  {r['text']}")
    return 0


def _cmd_linkedin_test(args: argparse.Namespace) -> int:
    """Real LinkedIn tests to OWNER_TEST_LINKEDIN profiles only. Runs locally: no server deploy needed."""
    from paralax.adapters.impl.unipile import _client
    from paralax.adapters.impl.unipile_v2 import UnipileV2Client
    from paralax.core.clock import SystemClock
    from paralax.core.config import get_settings
    from paralax.db.session import session_scope
    from paralax.orchestrator import linkedin_owner_test as lt

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    settings, clock = get_settings(), SystemClock()
    from paralax.adapters.impl._common import AdapterNotConfigured

    try:
        try:
            client = _client(None)
        except AdapterNotConfigured as exc:
            raise lt.LinkedInTestRefused(
                "UNIPILE_API_KEY is not in this laptop's .env: copy it there from the Unipile dashboard"
            ) from exc
        if not isinstance(client, UnipileV2Client):
            raise lt.LinkedInTestRefused("this test needs a Unipile v2 workspace (UNIPILE_DSN empty)")
        if args.action != "replies" and not args.to:
            raise lt.LinkedInTestRefused("say who with --to <profile url>")
        with session_scope() as s:
            if args.action == "check":
                acc = lt.choose_account(client, args.account)
                info = lt.check(client, acc, lt.recipient_slug(settings, args.to))
                state = {True: "connected", False: "not connected", None: "unknown (LinkedIn didn't say)"}
                print(f"From:        {acc.get('name') or 'LinkedIn account'}")
                print(f"Profile:     {info['name']}  ({info['headline']})")
                print(f"Connection:  {state[info['connected']]}  [{info['network_distance']!r}]")
                print(f"Invitation:  {info['invitation'] or 'none pending'}")
                return 0
            if args.action in ("invite", "message"):
                fn = lt.invite if args.action == "invite" else lt.message
                got = fn(s, client, settings=settings, to=args.to, clock=clock, account_name=args.account)
                what = "invitation" if args.action == "invite" else "message"
                print(f"Sent the test {what} to {got['name']}:")
                print("  " + got["text"].replace("\n", "\n  "))
                return 0
            rows = lt.replies(s, client, settings=settings, account_name=args.account)
    except lt.LinkedInTestRefused as exc:
        print(f"Not sent: {exc}")
        return 1
    if not rows:
        print("No chats with the test profiles yet.")
    for r in rows:
        print(f"{r['at'][:16]}  {r['name']} ({r['who']}): {r['text']}")
    return 0


def _cmd_linkedin_rehearsal(args: argparse.Namespace) -> int:
    import logging

    from paralax.orchestrator.linkedin_rehearsal import run

    logging.disable(logging.ERROR)  # the simulated LinkedIn warning logs a traceback; the report explains it
    try:
        print(run(seed=args.seed))
    finally:
        logging.disable(logging.NOTSET)
    return 0


def _cmd_whatsapp_dry_run(args: argparse.Namespace) -> int:
    from paralax.orchestrator.whatsapp_dry_run import DryRunRefused, run

    try:
        start = None
        if args.date:
            from datetime import UTC, datetime, time
            from zoneinfo import ZoneInfo

            d = datetime.strptime(args.date, "%Y-%m-%d").date()
            start = datetime.combine(d, time(9, 0), tzinfo=ZoneInfo("Asia/Dubai")).astimezone(UTC)
        print(run(args.database_url, args.campaign, seed=args.seed, start=start))
    except DryRunRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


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
