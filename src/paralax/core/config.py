"""Settings loaded from the environment / .env. Secrets live only here, never in code or logs."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    paralax_env: str = "dev"
    database_url: str = "sqlite:///var/paralax.db"
    secret_key: SecretStr = SecretStr("dev-only-change-me")
    suppression_salt: SecretStr = SecretStr("dev-only-salt")
    admin_email: str = ""
    # where this app is reachable from outside (https://...): used to build the report link a prospect opens;
    # empty until there is a server, and then no report link is made
    public_base_url: str = ""
    admin_password: SecretStr = SecretStr("")

    openai_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    # any OpenAI-compatible endpoint (Groq, OpenRouter, DeepSeek, Qwen ...): add "compat" to LLM_CHAIN
    compat_api_key: SecretStr = SecretStr("")
    compat_base_url: str = ""  # e.g. https://api.groq.com/openai/v1
    compat_json_mode: str = "object"  # object | schema

    alert_gmail_user: str = ""
    alert_gmail_app_password: SecretStr = SecretStr("")
    alert_recipients: str = ""

    # worker / queue tuning
    job_lease_seconds: int = 300
    worker_poll_seconds: float = 2.0
    # Jobs run at the same time inside one worker process (each thread claims its own job).
    worker_concurrency: int = 4
    heartbeat_stale_seconds: int = 120
    # Live activity lines ("Reading https://..."): on unless PARALAX_ENV=test (tests switch it on themselves).
    activity_log: bool | None = None

    blob_dir: str = "var/blobs"
    # the video maker's big base videos and 3D scenes (not in git; see docs/VIDEO_MAKER.md)
    video_assets_dir: str = "var/video_assets"
    # real = the research agents run on research.start; stub = the Day-1 demo pipeline (demo DB, tests)
    pipeline_mode: str = "real"
    default_timezone: str = Field(default="Asia/Dubai")
    # Local preview only (owner, 12 Nov 2026): sign in automatically as this existing user, so the dashboard
    # opens without the login screen. Works only when PARALAX_ENV=dev AND the request comes from this machine
    # (localhost); ignored everywhere else, so a server (PARALAX_ENV=prod) always asks for a login.
    paralax_dev_autologin: str = ""
    # Demo mode (env DEMO_MODE=1, or serving a database file named demo.db): the dashboard shows missing
    # worker/scheduler heartbeats as "not running (demo)" instead of a red STALE alert.
    demo_mode: bool = False
    # Comma-separated E.164 numbers Paralax must NEVER send from or connect (e.g. the DubiCars number).
    # Enforced at connect time and in the health gate (orchestrator/never_send.py).
    paralax_never_send_from: str = ""
    # Comma-separated domains cold email must NEVER be sent from (playbook CO-020: never the main domain). The
    # company's own site and the app's address; outreach uses separate domains (e.g. paralax.si). Adding an
    # inbox on one is refused, and the health gate blocks any send from one (domain/never_send.py).
    email_never_send_domains: str = "paralaxai.com,paralaxai.tech"
    # The owner's own phone: the ONLY recipient of `paralax whatsapp-test` (orchestrator/owner_test.py).
    owner_test_whatsapp: str = ""
    # The owner's own email address: in testing mode every gated email goes ONLY here, marked
    # [TEST, not sent to ...] (orchestrator/sandbox.py). Empty: emails stay blocked while testing mode is on.
    owner_test_email: str = ""
    # Comma-separated LinkedIn profile URLs of people who agreed to receive tests: the ONLY recipients of
    # `paralax linkedin-test` (orchestrator/linkedin_owner_test.py). Empty: the command refuses.
    owner_test_linkedin: str = ""
    # PDPL storage limitation (Day 5, services/retention.py): leads who never replied have their personal data
    # erased this many months after their last contact. Suppression hashes are always kept.
    retention_months: int = 6

    @property
    def alert_recipient_list(self) -> list[str]:
        return [r.strip() for r in self.alert_recipients.split(",") if r.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
