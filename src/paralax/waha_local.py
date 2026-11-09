"""``paralax waha up|down|status``: run the local WAHA server (``deploy/waha/docker-compose.yml``).

Wraps ``docker compose -f deploy/waha/docker-compose.yml --env-file .env <up -d | down | ps>``. ``down`` never
removes the session volume (it holds the WhatsApp logins). ``status`` shows the container state and whether
the WAHA API answers ``GET /api/sessions`` with our key, and prints NO secrets: only "set"/"missing" for keys,
plus each session's name and status.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = ROOT / "deploy" / "waha" / "docker-compose.yml"
ENV_FILE = ROOT / ".env"
REQUIRED_ENV = ("WAHA_API_KEY", "WAHA_DASHBOARD_PASSWORD", "WAHA_WEBHOOK_SECRET")

Runner = Callable[..., subprocess.CompletedProcess]


def compose_cmd(*args: str) -> list[str]:
    return ["docker", "compose", "-f", str(COMPOSE_FILE), "--env-file", str(ENV_FILE), *args]


def _env_names_set() -> dict[str, bool]:
    from paralax.adapters.impl._common import adapter_settings

    s = adapter_settings()
    return {
        "WAHA_API_KEY": bool(s.waha_api_key.get_secret_value()),
        "WAHA_DASHBOARD_PASSWORD": bool(s.waha_dashboard_password.get_secret_value()),
        "WAHA_WEBHOOK_SECRET": bool(s.waha_webhook_secret.get_secret_value()),
    }


def _run_compose(run: Runner, *args: str) -> int:
    try:
        return run(compose_cmd(*args), check=False).returncode
    except FileNotFoundError:
        print("Docker isn't installed or not on PATH.", file=sys.stderr)
        return 2


def up(run: Runner = subprocess.run) -> int:
    if not ENV_FILE.exists():
        print(
            ".env not found: copy .env.example to .env and fill in the WhatsApp (WAHA) block.",
            file=sys.stderr,
        )
        return 2
    missing = [k for k, ok in _env_names_set().items() if not ok]
    if missing:
        print(f"Set these in .env first: {', '.join(missing)}", file=sys.stderr)
        return 2
    return _run_compose(run, "up", "-d")


def down(run: Runner = subprocess.run) -> int:
    code = _run_compose(run, "down")  # never "-v": the volume holds the WhatsApp logins
    if code == 0:
        print("WAHA stopped. The linked sessions are kept (volume paralax_waha_sessions).")
    return code


def _container_state(run: Runner) -> str:
    try:
        res = run(compose_cmd("ps", "--all", "--format", "json"), check=False, capture_output=True, text=True)
    except FileNotFoundError:
        return "docker not found"
    if res.returncode != 0:
        return "unknown (docker compose failed)"
    rows: list[dict[str, Any]] = []
    out = (res.stdout or "").strip()
    if out.startswith("["):
        rows = json.loads(out)
    else:
        rows = [json.loads(line) for line in out.splitlines() if line.strip().startswith("{")]
    if not rows:
        return "not created (run: paralax waha up)"
    r = rows[0]
    state = str(r.get("State") or "?")
    health = str(r.get("Health") or "")
    return f"{state}{f' ({health})' if health else ''}"


def api_status() -> tuple[str, list[tuple[str, str]]]:
    """(summary, [(session, status)]). Never raises; never prints the key."""
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.adapters.impl.waha import waha_from_env

    try:
        waha = waha_from_env()
    except AdapterNotConfigured:
        return "not configured (WAHA_BASE_URL / WAHA_API_KEY missing)", []
    try:
        sessions = waha.client.list_sessions()
    except Exception as exc:  # noqa: BLE001 - reported in plain words
        name = type(exc).__name__
        if name == "ChannelProblem":
            return "reachable, but the API key was rejected", []
        return f"not reachable ({name})", []
    return "reachable, API key accepted", [
        (str(s.get("name") or "?"), str(s.get("status") or "?")) for s in sessions if isinstance(s, dict)
    ]


def status(run: Runner = subprocess.run) -> int:
    from paralax.adapters.impl._common import adapter_settings

    s = adapter_settings()
    print(f"Container:   {_container_state(run)}")
    print(f"WAHA URL:    {s.waha_base_url or 'missing'}")
    print(f"Engine:      {s.waha_engine or 'missing'}")
    for name, ok in _env_names_set().items():
        print(f"{name}: {'set' if ok else 'missing'}")
    print(
        "WAHA_WEBHOOK_URL: "
        + ("set" if s.waha_webhook_url else "not set (compose default: host.docker.internal)")
    )
    summary, sessions = api_status()
    print(f"API:         {summary}")
    for name, st in sessions:
        print(f"  session {name}: {st}")
    return 0 if summary.startswith("reachable, API key accepted") else 1


def main(action: str, run: Runner = subprocess.run) -> int:
    return {"up": up, "down": down, "status": status}[action](run)
