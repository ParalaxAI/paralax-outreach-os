"""Automated part of the half-day safety check before ANY real prospect is messaged.

Every check returns PASS / FAIL / WARN with a reason. Real sends must not start while any FAIL remains.
The manual red-team steps (docs/safety/SAFETY_CHECK.md) must also be signed off.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.config import Settings
from paralax.llm.config import LLMSettings


@dataclass
class Check:
    name: str
    status: str  # PASS | FAIL | WARN
    detail: str


def _secret(s: Any) -> str:
    return s.get_secret_value() if hasattr(s, "get_secret_value") else str(s or "")


def config_checks(settings: Settings) -> list[Check]:
    out: list[Check] = []
    key = _secret(settings.secret_key)
    out.append(
        Check(
            "secret_key",
            "FAIL" if key in ("", "dev-only-change-me") or len(key) < 32 else "PASS",
            "SECRET_KEY must be a long random value",
        )
    )
    salt = _secret(settings.suppression_salt)
    out.append(
        Check(
            "suppression_salt",
            "FAIL" if salt in ("", "dev-only-salt") else "PASS",
            "SUPPRESSION_SALT set (never change it once suppressions exist)",
        )
    )
    alerts = bool(
        settings.alert_gmail_user
        and _secret(settings.alert_gmail_app_password)
        and settings.alert_recipient_list
    )
    out.append(
        Check(
            "alert_email",
            "PASS" if alerts else "FAIL",
            "critical alerts must reach a human by email (Gmail app password)",
        )
    )
    # The configured provider chain, rather than a specific vendor, is the contract.  Requiring an
    # OpenAI key here made a Gemini-only deployment fail the pre-flight check even though the LLM
    # client and qualification harness can both use Gemini (or Anthropic) as a fallback.
    keys = {
        "openai": _secret(settings.openai_api_key),
        "gemini": _secret(settings.gemini_api_key),
        "anthropic": _secret(settings.anthropic_api_key),
        "compat": _secret(settings.compat_api_key) if settings.compat_base_url.strip() else "",
    }
    try:
        llm = LLMSettings()
        generation = [provider for provider in llm.chain("generation") if keys.get(provider)]
        judging = [provider for provider in llm.chain("judge") if keys.get(provider)]
        ready = bool(generation and judging)
        detail = (
            "LLM credentials available for generation "
            f"({', '.join(generation) or 'none'}) and evaluation judging "
            f"({', '.join(judging) or 'none'})"
        )
    except ValueError as exc:
        generation = judging = []
        ready = False
        detail = f"invalid LLM provider chain: {exc}"
    out.append(
        Check(
            "llm_key",
            "PASS" if ready else "FAIL",
            detail,
        )
    )
    return out


def db_checks(session: Session) -> list[Check]:
    from paralax.compliance.base import get_pack
    from paralax.db.models import AccountPool, KillSwitch, SendingAccount, SendingDomain, Suppression

    out: list[Check] = []
    out.append(
        Check("uae_pack", "PASS" if get_pack("AE") is not None else "FAIL", "UAE compliance pack loaded")
    )

    real = list(
        session.scalars(select(SendingAccount).where(SendingAccount.provider.notin_(("fake", "seed"))))
    )
    out.append(
        Check(
            "real_sending_accounts",
            "PASS" if real else "FAIL",
            f"{len(real)} real sending account(s) (seed/fake don't count)",
        )
    )
    for d in session.scalars(select(SendingDomain)):
        ok = d.spf_ok and d.dkim_ok and d.dmarc_ok
        out.append(Check(f"dns:{d.domain}", "PASS" if ok else "FAIL", "SPF, DKIM and DMARC must all pass"))
    for acc in real:
        if acc.channel == "email" and not acc.prewarmed and (acc.warmup_state or {}).get("done") is not True:
            out.append(Check(f"warmup:{acc.address}", "FAIL", "inbox is neither pre-warmed nor warmed up"))
        if acc.status not in ("active", "warming"):
            out.append(Check(f"account:{acc.address}", "WARN", f"status {acc.status}"))
    paused = list(session.scalars(select(AccountPool).where(AccountPool.status != "active")))
    out.append(Check("pools", "WARN" if paused else "PASS", f"{len(paused)} pool(s) paused for review"))

    # Qualified = the ACTIVE playbook version passed its eval with the REAL LLM configuration that live jobs
    # will use (a pass with the fake LLM in tests never counts).
    from paralax.llm.config import LLMSettings
    from paralax.training.harness import is_qualified

    real_hash = LLMSettings().config_hash("generation")
    for agent in ("market_mapper", "qualifier", "proxy_researcher", "report_builder", "copywriter"):
        ok = is_qualified(session, agent, real_hash)
        out.append(
            Check(
                f"qualified:{agent}",
                "PASS" if ok else "FAIL",
                "needs a passing eval with the real LLM (paralax eval <agent>)",
            )
        )
    ks = session.scalars(
        select(KillSwitch).where(KillSwitch.scope == "global", KillSwitch.engaged.is_(True))
    ).first()
    out.append(
        Check(
            "kill_switch",
            "WARN" if ks else "PASS",
            "global kill switch is ENGAGED" if ks else "global kill switch available and released",
        )
    )
    n = len(list(session.scalars(select(Suppression))))
    out.append(Check("suppression_list", "PASS", f"{n} suppressed entries (honoured on every channel)"))
    return out


def guardrail_suite() -> Check:
    r = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "-q", "-m", "guardrail", "tests/guardrails"],
        capture_output=True,
        text=True,
        check=False,
    )
    last = (r.stdout.strip().splitlines() or ["no output"])[-1]
    return Check("guardrail_suite", "PASS" if r.returncode == 0 else "FAIL", last)


def run_all(session: Session, settings: Settings, *, run_tests: bool = True) -> list[Check]:
    checks = config_checks(settings) + db_checks(session)
    if run_tests:
        checks.append(guardrail_suite())
    return checks
