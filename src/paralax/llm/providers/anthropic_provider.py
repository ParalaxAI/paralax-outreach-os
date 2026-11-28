"""Claude through the Messages REST API with plain httpx (the ``anthropic`` SDK is not installed and no
dependency may be added).

POST {base}/v1/messages, headers ``x-api-key`` + ``anthropic-version: 2026-10-21``; structured output via
``output_config.format = {type: json_schema, schema}``. Effort is set per tier (fast: low, strong: medium).
On models that support it, the server-side refusal fallback is requested (``fallbacks: "default"``).
"""

from __future__ import annotations

from typing import Any

import httpx

from paralax.llm.errors import ProviderError
from paralax.llm.providers.base import ProviderResponse, post_json, strict_schema

BASE_URL = "https://api.anthropic.com"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = frozenset({"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1"})
EFFORT_BY_TIER = {"fast": "low", "strong": "medium"}


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = BASE_URL,
        server_fallback: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._key = api_key or ""
        self._base = base_url.rstrip("/")
        self._fallback = server_fallback
        self._transport = transport

    def has_key(self) -> bool:
        return bool(self._key.strip())

    def complete(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        schema_name: str,
        model: str,
        tier: str,
        timeout_s: float,
        max_tokens: int,
        cache_key: str = "",
    ) -> ProviderResponse:
        schema, _ = strict_schema(json_schema)
        headers = {
            "x-api-key": self._key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "effort": EFFORT_BY_TIER.get(tier, "medium"),
                "format": {"type": "json_schema", "schema": schema},
            },
        }
        if self._fallback and model in FALLBACK_MODELS:
            headers["anthropic-beta"] = FALLBACK_BETA
            body["fallbacks"] = "default"
        data = post_json(
            self.name,
            f"{self._base}/v1/messages",
            headers=headers,
            body=body,
            timeout_s=timeout_s,
            transport=self._transport,
        )
        stop = data.get("stop_reason") or ""
        if stop == "refusal":
            raise ProviderError(self.name, "refusal", "model declined")
        if stop == "max_tokens":
            raise ProviderError(self.name, "incomplete", "max_tokens")
        text = "".join(
            b.get("text", "")
            for b in data.get("content") or []
            if isinstance(b, dict) and b.get("type") == "text"
        )
        if not text.strip():
            raise ProviderError(self.name, "empty", "no text in response")
        usage = data.get("usage") or {}
        return ProviderResponse(
            text=text,
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            model=str(data.get("model") or model),
            provider=self.name,
        )
