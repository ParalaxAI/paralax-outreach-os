"""Provider contract and shared helpers (schema preparation, httpx error mapping).

A provider request has a hard timeout enforced by the HTTP client (httpx / the SDK), so a hung
call is cancelled and its connection closed; nothing is left running in a background thread.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from time import sleep
from typing import Any, Protocol

import httpx

from paralax.llm.errors import ProviderError


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    provider: str
    # Input tokens the provider read from its prompt cache (part of ``input_tokens``, billed at a lower rate).
    cached_input_tokens: int = 0


class Provider(Protocol):
    name: str

    def has_key(self) -> bool: ...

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
    ) -> ProviderResponse: ...


def strict_schema(schema: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Copy of ``schema`` with ``additionalProperties: false`` on every object.

    Returns ``(schema, strict_ok)``. ``strict_ok`` is True only when every object already lists all of its
    properties as required (OpenAI strict mode demands that); otherwise callers send it non-strict.
    """
    out = copy.deepcopy(schema)
    ok = True

    def walk(node: Any) -> None:
        nonlocal ok
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                props = node.get("properties") or {}
                node.setdefault("additionalProperties", False)
                if set(node.get("required") or []) != set(props):
                    ok = False
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(out)
    return out, ok


def status_kind(status: int) -> str:
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "rate"
    if status >= 500:
        return "server"
    return "bad_request"


def post_json(
    provider: str,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_s: float,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """POST and decode JSON, retrying transient gateway failures before mapping errors."""
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout_s), transport=transport) as client:
            for attempt in range(3):
                resp = client.post(url, headers=headers, json=body)
                if resp.status_code not in (502, 503, 504) or attempt == 2:
                    break
                sleep(0.5 * (attempt + 1))
    except httpx.TimeoutException as exc:
        raise ProviderError(provider, "timeout", type(exc).__name__) from None
    except httpx.TransportError as exc:
        raise ProviderError(provider, "connection", type(exc).__name__) from None
    if resp.status_code >= 400:
        raise ProviderError(provider, status_kind(resp.status_code), f"HTTP {resp.status_code}")
    try:
        data = resp.json()
    except ValueError:
        raise ProviderError(provider, "server", "response body is not JSON") from None
    if not isinstance(data, dict):
        raise ProviderError(provider, "server", "unexpected response shape")
    return data
