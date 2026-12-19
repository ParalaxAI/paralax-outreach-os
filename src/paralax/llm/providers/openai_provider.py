"""OpenAI through the installed ``openai`` SDK (Responses API, ``text.format`` json_schema).

``max_retries=0``: the fallback chain, not the SDK, decides what happens after a failure. The SDK's own
timeout (httpx2 underneath) bounds the call and closes the connection.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from paralax.llm.errors import ProviderError
from paralax.llm.providers.base import ProviderResponse, strict_schema

ClientFactory = Callable[[str, float], Any]


def _default_factory(api_key: str, timeout_s: float) -> Any:
    import openai

    return openai.OpenAI(api_key=api_key, timeout=timeout_s, max_retries=0)


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, *, strict: bool = True, client_factory: ClientFactory | None = None):
        self._key = api_key or ""
        self._strict = strict
        self._factory = client_factory or _default_factory

    def has_key(self) -> bool:
        return bool(self._key.strip())

    def embed(self, texts: list[str], *, model: str, timeout_s: float = 60) -> tuple[list[list[float]], int]:
        client = self._factory(self._key, timeout_s)
        try:
            response = client.embeddings.create(model=model, input=texts, encoding_format="float")
            values = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
            return values, int(response.usage.total_tokens)
        finally:
            client.close()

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
        import openai

        schema, strict_ok = strict_schema(json_schema)
        client = self._factory(self._key, timeout_s)
        extra: dict[str, Any] = {}
        if cache_key:
            # Routes calls sharing a prompt prefix (the agent's playbook) to one cache; never personal data.
            extra["prompt_cache_key"] = cache_key[:64]
        try:
            resp = client.responses.create(
                model=model,
                instructions=system,
                input=user,
                max_output_tokens=max_tokens,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": schema_name[:64] or "answer",
                        "schema": schema,
                        "strict": bool(self._strict and strict_ok),
                    }
                },
                **extra,
            )
        except openai.APITimeoutError:
            raise ProviderError(self.name, "timeout") from None
        except (openai.AuthenticationError, openai.PermissionDeniedError) as exc:
            raise ProviderError(self.name, "auth", type(exc).__name__) from None
        except openai.RateLimitError:
            raise ProviderError(self.name, "rate") from None
        except openai.InternalServerError as exc:
            raise ProviderError(self.name, "server", type(exc).__name__) from None
        except openai.APIConnectionError as exc:
            raise ProviderError(self.name, "connection", type(exc).__name__) from None
        except openai.APIStatusError as exc:
            raise ProviderError(self.name, "bad_request", f"HTTP {exc.status_code}") from None
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()

        status = getattr(resp, "status", "completed")
        if status == "incomplete":
            raise ProviderError(self.name, "incomplete", "response stopped early")
        text = getattr(resp, "output_text", "") or ""
        if not text.strip():
            raise ProviderError(self.name, "empty", "no text in response")
        usage = getattr(resp, "usage", None)
        details = getattr(usage, "input_tokens_details", None)
        return ProviderResponse(
            text=text,
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            model=model,
            provider=self.name,
            cached_input_tokens=int(getattr(details, "cached_tokens", 0) or 0),
        )
