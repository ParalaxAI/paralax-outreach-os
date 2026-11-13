from __future__ import annotations

from paralax.core.config import Settings
from paralax.db.models import AccountPool, SendingAccount, SendingDomain
from paralax.services.safety_check import config_checks, db_checks


def _status(checks, name):  # type: ignore[no-untyped-def]
    return next(c.status for c in checks if c.name == name)


def test_defaults_and_missing_keys_fail() -> None:
    checks = config_checks(
        Settings(
            secret_key="dev-only-change-me",  # noqa: S106  (the dev default under test)
            suppression_salt="dev-only-salt",
            openai_api_key="",
            alert_gmail_user="",
        )
    )
    for name in ("secret_key", "suppression_salt", "alert_email", "llm_key"):
        assert _status(checks, name) == "FAIL", name


def test_gemini_only_key_passes_llm_preflight(monkeypatch) -> None:
    monkeypatch.setenv("LLM_CHAIN", "gemini")
    monkeypatch.setenv("LLM_JUDGE_CHAIN", "gemini")
    checks = config_checks(
        Settings(
            secret_key="a-long-production-secret-key-value",  # noqa: S106 - fixture
            suppression_salt="a-stable-suppression-salt",
            gemini_api_key="test-gemini-key",  # noqa: S105, S106 - fixture, never a live credential
            alert_gmail_user="alerts@example.test",
            alert_gmail_app_password="test-app-password",  # noqa: S105, S106 - fixture
            alert_recipients="owner@example.test",
        )
    )
    assert _status(checks, "llm_key") == "PASS"


def test_seed_accounts_dont_count_and_dns_and_qualification_fail(session) -> None:
    pool = AccountPool(channel="email", name="p")
    session.add(pool)
    session.flush()
    session.add(SendingAccount(pool_id=pool.id, channel="email", provider="seed", address="a@seed.local"))
    session.add(
        SendingDomain(domain="getparalax.com", pool_id=pool.id, spf_ok=True, dkim_ok=False, dmarc_ok=True)
    )
    session.flush()
    checks = db_checks(session)
    assert _status(checks, "real_sending_accounts") == "FAIL"
    assert _status(checks, "dns:getparalax.com") == "FAIL"
    assert _status(checks, "qualified:copywriter") == "FAIL"
    assert _status(checks, "uae_pack") == "PASS"
