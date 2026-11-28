"""LLM configuration: provider chain, model per tier, prices and the monthly budget.

Everything is overridable from the environment / .env (pydantic-settings, case-insensitive):

    LLM_CHAIN=openai,gemini,anthropic          generation chain, tried in order
    LLM_JUDGE_CHAIN=anthropic,openai,gemini    eval judge chain (a different provider first on purpose)
    LLM_MODEL_STRONG_OPENAI=gpt-5.4            one variable per tier x provider
    LLM_MODEL_FAST_GEMINI=gemini-3.5-flash
    LLM_PRICES='{"gpt-5.4": [1.25, 10.0]}'    USD per 1M tokens (input, output[, cached input]); merged
                                               over the tables below
    LLM_MONTHLY_BUDGET_USD=50                  0 disables the cap
    LLM_BUDGET_WARN_RATIO=0.8

API keys stay in ``core.config.Settings`` (OPENAI_API_KEY, GEMINI_API_KEY, ANTHROPIC_API_KEY).
This module is the ONLY place model names are written down.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

TIERS = ("fast", "strong")
PROVIDERS = ("openai", "gemini", "anthropic", "compat")

# USD per 1M tokens (input, output). Estimates for metering and the budget cap, not invoices.
DEFAULT_PRICES: dict[str, tuple[float, float]] = {
    "gpt-5.4": (1.25, 10.0),
    "gpt-5.4-mini": (0.25, 2.0),
    "gemini-3.5-flash": (1.50, 9.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
# Unknown model: assume a strong-tier price so the budget errs on the safe side.
FALLBACK_PRICE: tuple[float, float] = (5.0, 25.0)
# USD per 1M input tokens read from the provider's prompt cache (estimate: OpenAI bills cached input of its
# GPT-5 models at a tenth of the input price; re-check the price page). A model not listed here is charged
# its full input price for cached tokens too, so the estimate never comes out low.
DEFAULT_CACHED_INPUT_PRICES: dict[str, float] = {
    "gpt-5.4": 0.125,
    "gpt-5.4-mini": 0.025,
}


class LLMSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_chain: str = "openai,gemini,anthropic"
    llm_judge_chain: str = "anthropic,openai,gemini"

    llm_model_strong_openai: str = "gpt-5.4"
    llm_model_fast_openai: str = "gpt-5.4-mini"
    llm_model_strong_gemini: str = "gemini-3.5-flash"
    llm_model_fast_gemini: str = "gemini-3.5-flash"
    llm_model_strong_anthropic: str = "claude-opus-5-5"
    llm_model_fast_anthropic: str = "claude-haiku-5-5"

    # the OpenAI-compatible provider ("compat"): set the model names for your endpoint
    llm_model_strong_compat: str = "openai/gpt-oss-120b"
    llm_model_fast_compat: str = "openai/gpt-oss-120b"

    llm_prices: str = ""  # JSON {"model": [input_per_mtok, output_per_mtok]}
    llm_monthly_budget_usd: float = 50.0
    llm_budget_warn_ratio: float = 0.8
    llm_default_max_tokens: int = 4000
    # Floor for one provider call. Slow models (Gemini flash on a long JSON answer) need more than 60 s.
    llm_min_timeout_s: float = 60
    llm_openai_strict: bool = True  # strict json_schema when the schema allows it
    llm_anthropic_server_fallback: bool = True  # server-side refusal fallback on models that support it

    def chain(self, which: str = "generation") -> list[str]:
        raw = self.llm_judge_chain if which == "judge" else self.llm_chain
        names = [p.strip().lower() for p in raw.split(",") if p.strip()]
        unknown = [p for p in names if p not in PROVIDERS]
        if unknown:
            raise ValueError(f"unknown LLM provider(s) {unknown}; use {', '.join(PROVIDERS)}")
        return list(dict.fromkeys(names))

    def model_for(self, provider: str, tier: str) -> str:
        if tier not in TIERS:
            raise ValueError(f"unknown model tier {tier!r}; use {TIERS}")
        return str(getattr(self, f"llm_model_{tier}_{provider}"))

    def price(self, model: str) -> tuple[float, float]:
        table = dict(DEFAULT_PRICES)
        if self.llm_prices.strip():
            for k, v in json.loads(self.llm_prices).items():
                table[k] = (float(v[0]), float(v[1]))
        return table.get(model, FALLBACK_PRICE)

    def cached_input_price(self, model: str) -> float:
        """USD per 1M cached input tokens: a 3rd value in LLM_PRICES, else the table, else the input price."""
        if self.llm_prices.strip():
            v = json.loads(self.llm_prices).get(model)
            if v is not None and len(v) >= 3:
                return float(v[2])
        if model in DEFAULT_CACHED_INPUT_PRICES:
            return DEFAULT_CACHED_INPUT_PRICES[model]
        return self.price(model)[0]

    def cost_usd(
        self, model: str, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0
    ) -> float:
        p_in, p_out = self.price(model)
        cached = max(0, min(int(cached_input_tokens), int(input_tokens)))
        p_cached = self.cached_input_price(model) if cached else 0.0
        return ((input_tokens - cached) * p_in + cached * p_cached + output_tokens * p_out) / 1_000_000

    def config_hash(self, which: str = "generation") -> str:
        """Identifies the model configuration an eval ran against (chain order + every tier's model)."""
        chain = self.chain(which)
        data = {"chain": chain, "models": {p: {t: self.model_for(p, t) for t in TIERS} for p in chain}}
        text = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def get_llm_settings() -> LLMSettings:
    return LLMSettings()
