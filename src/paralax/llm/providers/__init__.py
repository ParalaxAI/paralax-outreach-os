"""LLM providers, one module each. ``build_providers`` wires them from settings (keys from core config)."""

from __future__ import annotations

from paralax.core.config import Settings
from paralax.llm.config import LLMSettings
from paralax.llm.providers.anthropic_provider import AnthropicProvider
from paralax.llm.providers.base import Provider, ProviderResponse, strict_schema
from paralax.llm.providers.compat_provider import CompatProvider
from paralax.llm.providers.gemini_provider import GeminiProvider
from paralax.llm.providers.openai_provider import OpenAIProvider


def build_providers(settings: Settings, llm_settings: LLMSettings) -> dict[str, Provider]:
    return {
        "openai": OpenAIProvider(
            settings.openai_api_key.get_secret_value(), strict=llm_settings.llm_openai_strict
        ),
        "gemini": GeminiProvider(settings.gemini_api_key.get_secret_value()),
        "anthropic": AnthropicProvider(
            settings.anthropic_api_key.get_secret_value(),
            server_fallback=llm_settings.llm_anthropic_server_fallback,
        ),
        "compat": CompatProvider(
            settings.compat_api_key.get_secret_value(),
            base_url=settings.compat_base_url,
            json_mode=settings.compat_json_mode,
        ),
    }


__all__ = [
    "AnthropicProvider",
    "CompatProvider",
    "GeminiProvider",
    "OpenAIProvider",
    "Provider",
    "ProviderResponse",
    "build_providers",
    "strict_schema",
]
