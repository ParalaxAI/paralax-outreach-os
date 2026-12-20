"""``LLMClient.complete_json``: one call shape for every provider, validated with pydantic.

Per provider in the chain (default OpenAI -> Gemini -> Claude):
- no key -> skipped;
- auth / rate limit / 5xx / timeout / connection / refusal / truncated -> next provider;
- invalid JSON or a schema (pydantic) error -> ONE retry on the same provider with the error appended,
  then the next provider. Validation is the full pydantic model (nested required fields included).
All failing -> ``LLMUnavailable``. Every provider call is metered through ``adapters.base.metered_call``
(capability "llm", implementation "<provider>:<model>", units = tokens, estimated cost). A monthly budget
cap is checked before each call: >= warn ratio raises a warning alert, >= 100% raises ``LLMBudgetExceeded``.
Prompts are never logged; error text is redacted.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.adapters.base import metered_call
from paralax.core.clock import Clock, SystemClock
from paralax.core.config import Settings, get_settings
from paralax.core.logging import redact
from paralax.db.models import AdapterCall
from paralax.llm.config import LLMSettings, get_llm_settings
from paralax.llm.errors import LLMBudgetExceeded, LLMUnavailable, ProviderError
from paralax.llm.providers import Provider, ProviderResponse, build_providers

log = logging.getLogger(__name__)

CAPABILITY = "llm"
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


class LLM(Protocol):
    """What agents and the judge depend on (LLMClient and FakeLLM both satisfy it)."""

    def complete_json[M: BaseModel](
        self,
        task: str,
        *,
        system: str,
        user: str,
        schema: type[M],
        model_tier: str = "strong",
        timeout_s: float = 60,
        max_tokens: int | None = None,
        chain: str = "generation",
    ) -> M: ...

    def model_config_hash(self, which: str = "generation") -> str: ...


def _strip_fences(text: str) -> str:
    m = _FENCE.match(text or "")
    return m.group(1) if m else (text or "").strip()


def month_start(now: datetime) -> datetime:
    now = now.astimezone(UTC)
    return datetime(now.year, now.month, 1, tzinfo=UTC)


def month_spend_usd(session: Session, now: datetime) -> float:
    total = session.scalar(
        select(func.coalesce(func.sum(AdapterCall.cost_usd), 0.0)).where(
            AdapterCall.capability == CAPABILITY, AdapterCall.started_at >= month_start(now)
        )
    )
    return float(total or 0.0)


@dataclass
class _Attempt:
    provider: str
    model: str
    error: str


class LLMClient:
    def __init__(
        self,
        *,
        session: Session | None = None,
        clock: Clock | None = None,
        settings: Settings | None = None,
        llm_settings: LLMSettings | None = None,
        providers: Mapping[str, Provider] | None = None,
        campaign_id: str | None = None,
        job_id: str | None = None,
        notifier: Any = None,
    ) -> None:
        self.session = session
        self.clock = clock or SystemClock()
        self.settings = settings or get_settings()
        self.llm_settings = llm_settings or get_llm_settings()
        self.providers: dict[str, Provider] = dict(
            providers if providers is not None else build_providers(self.settings, self.llm_settings)
        )
        self.campaign_id = campaign_id
        self.job_id = job_id
        self.notifier = notifier
        self.last_attempts: list[_Attempt] = []

    def bind(
        self, *, session: Session | None = None, campaign_id: str | None = None, job_id: str | None = None
    ) -> LLMClient:
        """A copy writing its meter rows to ``session`` for this campaign/job."""
        return LLMClient(
            session=session if session is not None else self.session,
            clock=self.clock,
            settings=self.settings,
            llm_settings=self.llm_settings,
            providers=self.providers,
            campaign_id=campaign_id if campaign_id is not None else self.campaign_id,
            job_id=job_id if job_id is not None else self.job_id,
            notifier=self.notifier,
        )

    def model_config_hash(self, which: str = "generation") -> str:
        return self.llm_settings.config_hash(which)

    # ------------------------------------------------------------------ budget

    def check_budget(self) -> None:
        cap = float(self.llm_settings.llm_monthly_budget_usd or 0.0)
        if cap <= 0 or self.session is None:
            return
        now = self.clock.now()
        spent = month_spend_usd(self.session, now)
        ratio = spent / cap
        month = month_start(now).strftime("%Y-%m")
        from paralax.alerts.service import raise_alert

        if ratio >= 1.0:
            raise_alert(
                self.session,
                severity="critical",
                kind="llm_budget_exceeded",
                dedupe_key=f"llm_budget_exceeded:{month}",
                subject=f"LLM budget reached: ${spent:.2f} of ${cap:.2f} ({month})",
                message="All LLM calls are refused until the cap is raised or the month rolls over.",
                clock=self.clock,
                notifier=self.notifier,
            )
            raise LLMBudgetExceeded(f"monthly LLM budget reached: ${spent:.2f} of ${cap:.2f}")
        if ratio >= self.llm_settings.llm_budget_warn_ratio:
            raise_alert(
                self.session,
                severity="warning",
                kind="llm_budget_warning",
                dedupe_key=f"llm_budget_warning:{month}",
                subject=f"LLM spend at {ratio:.0%} of the monthly budget (${spent:.2f} of ${cap:.2f})",
                clock=self.clock,
                notifier=self.notifier,
            )

    # ------------------------------------------------------------------ metering

    def _call(self, provider: Provider, model: str, fn: Callable[[], ProviderResponse]) -> ProviderResponse:
        if self.session is None:
            return fn()
        session = self.session
        before = {id(o) for o in session.new}
        resp: ProviderResponse | None = None
        try:
            resp = metered_call(
                session,
                capability=CAPABILITY,
                implementation=f"{provider.name}:{model}"[:48],
                fn=fn,
                campaign_id=self.campaign_id,
                job_id=self.job_id,
                clock=self.clock,
            )
            return resp
        finally:
            if resp is not None:
                # metered_call takes the cost up front; tokens are only known now, so fill in its row.
                for obj in session.new:
                    if isinstance(obj, AdapterCall) and id(obj) not in before:
                        obj.units = float(resp.input_tokens + resp.output_tokens)
                        obj.cached_units = float(resp.cached_input_tokens)
                        obj.cost_usd = self.llm_settings.cost_usd(
                            model, resp.input_tokens, resp.output_tokens, resp.cached_input_tokens
                        )

    # ------------------------------------------------------------------ main entry

    def embed_texts(self, texts: list[str], *, model: str = "text-embedding-3-small") -> list[list[float]]:
        """Explicit metered embedding capability; no generation-provider guessing or implicit fallback."""
        import math

        if model != "text-embedding-3-small":
            raise ValueError("This embedding model needs an explicit price/dimension migration.")
        if not texts or len(texts) > 32 or any(len(t) > 16000 for t in texts):
            raise ValueError("Embed 1–32 public texts of at most 16,000 characters each.")
        provider = self.providers.get("openai")
        if provider is None or not provider.has_key() or not hasattr(provider, "embed"):
            raise LLMUnavailable("No embedding provider configured; structured search remains available.")
        self.check_budget()
        if self.session is not None and self.llm_settings.llm_monthly_budget_usd > 0:
            ceiling = sum(len(t.encode()) for t in texts) * 0.02 / 1_000_000
            if month_spend_usd(self.session, self.clock.now()) + ceiling > (
                self.llm_settings.llm_monthly_budget_usd
            ):
                raise LLMBudgetExceeded("Insufficient embedding budget; use structured search.")
        start = self.clock.now()
        vectors, tokens = provider.embed(texts, model=model)
        if (
            len(vectors) != len(texts)
            or not vectors
            or not vectors[0]
            or any(len(v) != len(vectors[0]) or any(not math.isfinite(x) for x in v) for v in vectors)
        ):
            raise LLMUnavailable("Embedding provider returned invalid vectors.")
        if self.session is not None:
            self.session.add(
                AdapterCall(
                    capability="llm",
                    implementation=f"openai:{model}"[:48],
                    campaign_id=self.campaign_id,
                    job_id=self.job_id,
                    started_at=start,
                    units=float(tokens),
                    cost_usd=tokens * 0.02 / 1_000_000,
                    duration_ms=max(0, int((self.clock.now() - start).total_seconds() * 1000)),
                )
            )
        return vectors

    def complete_json[M: BaseModel](
        self,
        task: str,
        *,
        system: str,
        user: str,
        schema: type[M],
        model_tier: str = "strong",
        timeout_s: float | None = None,
        max_tokens: int | None = None,
        chain: str = "generation",
    ) -> M:
        json_schema = schema.model_json_schema()
        schema_name = re.sub(r"[^A-Za-z0-9_-]", "_", schema.__name__)
        # One cache key per task: calls of the same task share the playbook prefix, so they hit the cache.
        cache_key = f"paralax:{task}"[:64]
        tokens = int(max_tokens or self.llm_settings.llm_default_max_tokens)
        if timeout_s is None:
            timeout_s = float(self.llm_settings.llm_min_timeout_s)
        self.last_attempts = []

        for name in self.llm_settings.chain(chain):
            provider = self.providers.get(name)
            model = self.llm_settings.model_for(name, model_tier)
            if provider is None or not provider.has_key():
                self.last_attempts.append(_Attempt(name, model, "no_key"))
                continue
            prompt = user
            for attempt in (1, 2):
                self.check_budget()
                try:
                    resp = self._call(
                        provider,
                        model,
                        lambda p=prompt, pr=provider, m=model: pr.complete(
                            system=system,
                            user=p,
                            json_schema=json_schema,
                            schema_name=schema_name,
                            model=m,
                            tier=model_tier,
                            timeout_s=timeout_s,
                            max_tokens=tokens,
                            cache_key=cache_key,
                        ),
                    )
                except ProviderError as exc:
                    self.last_attempts.append(_Attempt(name, model, redact(str(exc))[:300]))
                    log.info("llm task %s: %s/%s failed (%s); trying next", task, name, model, exc.kind)
                    break
                try:
                    return schema.model_validate_json(_strip_fences(resp.text))
                except ValidationError as exc:
                    detail = redact(str(exc))[:1500]
                    self.last_attempts.append(_Attempt(name, model, f"invalid output: {detail[:200]}"))
                    log.info(
                        "llm task %s: %s/%s returned invalid output (attempt %d)", task, name, model, attempt
                    )
                    if attempt == 1:
                        prompt = (
                            f"{user}\n\nYour previous answer could not be used. Validation error:\n{detail}\n"
                            "Answer again with ONLY a JSON object that matches the schema exactly."
                        )
        summary = "; ".join(f"{a.provider}/{a.model}: {a.error}" for a in self.last_attempts)
        raise LLMUnavailable(f"no LLM provider answered task {task!r}: {summary or 'empty chain'}")
