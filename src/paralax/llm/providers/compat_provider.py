"""Any OpenAI-compatible chat endpoint (Groq, OpenRouter, DeepSeek, Qwen/DashScope, Mistral, ...).

POST {base}/chat/completions with a bearer key. ``json_mode``:
- ``object`` (default): ``response_format={"type":"json_object"}`` and the schema is written into the prompt.
  Works on nearly every provider; the client validates the answer and asks once more if it is wrong.
- ``schema``: ``response_format`` json_schema (only for models that support structured outputs).
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from paralax.llm.errors import ProviderError
from paralax.llm.providers.base import ProviderResponse, post_json, strict_schema


class CompatProvider:
    name = "compat"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "",
        json_mode: str = "object",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._key = api_key or ""
        self._base = (base_url or "").rstrip("/")
        self._mode = json_mode
        self._transport = transport

    def has_key(self) -> bool:
        return bool(self._key.strip() and self._base)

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
        if self._mode == "schema":
            schema, strict_ok = strict_schema(json_schema)
            response_format: dict[str, Any] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name[:64] or "answer",
                    "schema": schema,
                    "strict": strict_ok,
                },
            }
            sys_text = system
        else:
            response_format = {"type": "json_object"}
            sys_text = (
                f"{system}\n\nAnswer with ONLY one JSON object that matches this JSON Schema exactly "
                f"(no markdown, no commentary):\n{json.dumps(json_schema, separators=(',', ':'))}"
            )
        body = {
            "model": model,
            "messages": [{"role": "system", "content": sys_text}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "response_format": response_format,
        }
        data = post_json(
            self.name,
            f"{self._base}/chat/completions",
            headers={"authorization": f"Bearer {self._key}", "content-type": "application/json"},
            body=body,
            timeout_s=timeout_s,
            transport=self._transport,
        )
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(self.name, "empty", "no choices")
        choice = choices[0] or {}
        finish = choice.get("finish_reason") or ""
        if finish == "length":
            raise ProviderError(self.name, "incomplete", finish)
        if finish == "content_filter":
            raise ProviderError(self.name, "refusal", finish)
        text = ((choice.get("message") or {}).get("content")) or ""
        if not text.strip():
            raise ProviderError(self.name, "empty", "no text in response")
        usage = data.get("usage") or {}
        return ProviderResponse(
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            model=model,
            provider=self.name,
        )
