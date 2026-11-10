"""The WhatsApp showcase (owner, 10 Nov 2026): start a campaign on the dashboard, the agents run
everything, and the messages arrive on the owner's own phone.

``paralax demo-whatsapp prepare``  builds ``var/demo_wa.db``: an admin login, your connected WhatsApp number
(copied from the real database), and testing mode (the go-live hold) switched on. It creates NO campaign:
you start one on the dashboard.
``paralax demo-whatsapp run``      runs the worker and scheduler on that database with the DEMO WORLD behind
the research agents: fictional UAE dealers (their websites, WhatsApp numbers, a measured first-reply result
for each, a scripted writer), exactly the data the end-to-end tests use. WhatsApp itself is REAL (your
connected number, via WAHA), but every message goes only to ``OWNER_TEST_WHATSAPP`` with a
"[TEST, not sent to ...]" prefix, at any hour (the demo relaxes sending hours; nothing can reach a company).

Why a demo world: a real company can only be messaged after it has a measured result (how fast it answers
a buyer), and that measurement is the mystery-shop, which contacts real companies from a second SIM.
"""

from __future__ import annotations

import os
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any

DEFAULT_DB = Path("var") / "demo_wa.db"
ADMIN_EMAIL = "demo@paralax.local"
ADMIN_PASSWORD = "demo-password"  # noqa: S105 - demo database only
SUGGESTED_BRIEF = {
    "direction": "Car dealers lose buyers because WhatsApp enquiries wait hours for a first reply",
    "offer": "WhatsApp lead handling for dealers: first reply in under 2 minutes, in English and Arabic",
    "geography": "Dubai and Sharjah",
    "channels": "WhatsApp only",
}


def _url(db: Path) -> str:
    return f"sqlite:///{Path(db).as_posix()}"


def _point_settings_at(db: Path) -> None:
    os.environ["DATABASE_URL"] = _url(db)
    from paralax.core.config import get_settings

    if hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()


def prepare(db: Path = DEFAULT_DB, *, source_url: str | None = None) -> dict[str, Any]:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select

    from paralax.core.clock import SystemClock
    from paralax.core.config import get_settings
    from paralax.db.models import AccountPool, SendingAccount
    from paralax.db.session import make_engine, session_factory
    from paralax.services import ops
    from paralax.web.auth import create_user

    source_url = source_url or get_settings().database_url
    db = Path(db)
    for suffix in ("", "-shm", "-wal"):
        Path(str(db) + suffix).unlink(missing_ok=True)

    src = session_factory(make_engine(source_url))()
    try:
        real = [
            a
            for a in src.scalars(select(SendingAccount).where(SendingAccount.channel == "whatsapp"))
            if a.provider != "fake"
            and a.provider_account_ref
            and a.status in ("active", "warming")
            and "send" in ((a.config or {}).get("roles") or ["send"])
        ]
        if not real:
            raise RuntimeError(
                "no connected WhatsApp sending number in the real database: connect one on Accounts first"
            )
        a = real[0]
        copy = {
            "provider": a.provider,
            "address": a.address,
            "display_name": a.display_name,
            "provider_account_ref": a.provider_account_ref,
            "timezone": a.timezone or "Asia/Dubai",
        }
    finally:
        src.close()

    _point_settings_at(db)
    command.upgrade(Config("alembic.ini"), "head")
    clock = SystemClock()
    factory = session_factory()
    with factory() as s:
        create_user(s, "Demo Admin", ADMIN_EMAIL, ADMIN_PASSWORD, role="admin")
        pool = AccountPool(channel="whatsapp", name="Your WhatsApp number", status="active")
        s.add(pool)
        s.flush()
        long_ago = (clock.now() - timedelta(days=30)).isoformat()
        s.add(
            SendingAccount(
                pool_id=pool.id,
                channel="whatsapp",
                config={"roles": ["send"]},
                status="active",
                prewarmed=True,  # skips the first-week low caps; the test cap (10 a day) still applies
                current_daily_volume=25,
                warmup_state={"connected_at": long_ago, "last_connected_at": long_ago},
                **copy,
            )
        )
        ops.set_go_live_hold(s, held=True, user=None, actor="demo", clock=clock)
        s.commit()
    return {"db": str(db), "number": copy["address"], "login": (ADMIN_EMAIL, ADMIN_PASSWORD)}


def run(db: Path = DEFAULT_DB) -> None:
    from paralax import demo_day5
    from paralax.core.clock import SystemClock
    from paralax.core.config import get_settings
    from paralax.core.logging import setup_logging
    from paralax.db.session import session_factory
    from paralax.orchestrator import sandbox
    from paralax.orchestrator.scheduler import Scheduler
    from paralax.orchestrator.worker import Worker, load_handler_modules
    from paralax.services import ops

    db = Path(db)
    if not db.exists():
        raise SystemExit(f"{db} does not exist: run `paralax demo-whatsapp prepare` first")
    _point_settings_at(db)
    setup_logging()
    factory = session_factory()
    with factory() as s:
        if not ops.is_held(s):
            raise SystemExit("this database is not in testing mode: refusing to run the demo")
    if not sandbox.owner_number():
        raise SystemExit(
            "OWNER_TEST_WHATSAPP is not set in .env: add the phone that should receive the messages"
        )

    sandbox.DEMO_ANYTIME = True
    load_handler_modules()
    demo_day5.install_fakes(demo_day5.World5())
    settings = get_settings()
    clock = SystemClock()
    stop = threading.Event()
    worker = Worker(factory, worker_id="demo-wa-worker", clock=clock, settings=settings)
    scheduler = Scheduler(factory, clock, settings=settings, holder_id="demo-wa-scheduler")
    threading.Thread(target=worker.run_forever, args=(stop,), daemon=True).start()
    threading.Thread(target=scheduler.run_forever, args=(stop,), daemon=True).start()
    shown = (sandbox.owner_number() or "")[:-4] + "****"
    print(f"Demo running on {db}. Messages go ONLY to {shown} (your test phone).")
    print("Press Ctrl+C to stop.")
    try:
        while True:
            stop.wait(3600)
    except KeyboardInterrupt:
        stop.set()
