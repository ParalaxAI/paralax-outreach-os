"""Gemini through its REST API with plain httpx (``google-genai`` is not installed).

POST {base}/v1beta/models/{model}:generateContent, header ``x-goog-api-key``,
``generationConfig.responseMimeType = application/json`` + ``responseJsonSchema``.
"""

from __future__ import annotations

from typing import Any

import httpx

from paralax.llm.errors import ProviderError
from paralax.llm.providers.base import ProviderResponse, post_json

BASE_URL = "https://generativelanguage.googleapis.com"


class GeminiProvider:
    name = "gemini"

    def __init__(
        self, api_key: str, *, base_url: str = BASE_URL, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._key = api_key or ""
        self._base = base_url.rstrip("/")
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
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": json_schema,
                "maxOutputTokens": max_tokens,
            },
        }
        data = post_json(
            self.name,
            f"{self._base}/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": self._key, "content-type": "application/json"},
            body=body,
            timeout_s=timeout_s,
            transport=self._transport,
        )
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise ProviderError(self.name, "refusal", str(data["promptFeedback"]["blockReason"]))
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderError(self.name, "empty", "no candidates")
        cand = candidates[0] or {}
        finish = cand.get("finishReason") or ""
        if finish == "MAX_TOKENS":
            raise ProviderError(self.name, "incomplete", finish)
        if finish in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            raise ProviderError(self.name, "refusal", finish)
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        if not text.strip():
            raise ProviderError(self.name, "empty", "no text in response")
        usage = data.get("usageMetadata") or {}
        out_tokens = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
        return ProviderResponse(
            text=text,
            input_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=out_tokens,
            model=model,
            provider=self.name,
            cached_input_tokens=int(usage.get("cachedContentTokenCount") or 0),
        )
