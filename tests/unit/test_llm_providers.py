from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import httpx2
import openai
import pytest

from paralax.llm.errors import ProviderError
from paralax.llm.providers import AnthropicProvider, GeminiProvider, OpenAIProvider, strict_schema

SCHEMA = {
    "type": "object",
    "properties": {
        "a": {"type": "integer"},
        "b": {"type": "object", "properties": {"c": {"type": "string"}}, "required": ["c"]},
    },
    "required": ["a", "b"],
}
KW = dict(
    system="sys",
    user="usr",
    json_schema=SCHEMA,
    schema_name="Answer",
    tier="strong",
    timeout_s=7,
    max_tokens=100,
)


def test_strict_schema() -> None:
    s, ok = strict_schema(SCHEMA)
    assert ok and s["additionalProperties"] is False and s["properties"]["b"]["additionalProperties"] is False
    assert "additionalProperties" not in SCHEMA  # input untouched
    _, ok2 = strict_schema({"type": "object", "properties": {"x": {}}, "required": []})
    assert not ok2


def test_gemini_request_and_response() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        seen["timeout"] = request.extensions.get("timeout")
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": '{"a": 1, "b": {"c": "x"}}'}]}, "finishReason": "STOP"}
                ],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 2},
            },
        )

    p = GeminiProvider("gkey", transport=httpx.MockTransport(handler))
    r = p.complete(model="gemini-x", **KW)
    assert seen["url"].endswith("/v1beta/models/gemini-x:generateContent")
    assert seen["headers"]["x-goog-api-key"] == "gkey"
    assert seen["body"]["generationConfig"]["responseJsonSchema"] == SCHEMA
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"
    assert seen["timeout"]["read"] == 7  # the HTTP client enforces (and cancels on) the timeout
    assert (r.text, r.input_tokens, r.output_tokens) == ('{"a": 1, "b": {"c": "x"}}', 10, 7)


def test_gemini_retries_transient_server_error(monkeypatch) -> None:
    monkeypatch.setattr("paralax.llm.providers.base.sleep", lambda _: None)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    response = GeminiProvider("gkey", transport=httpx.MockTransport(handler)).complete(model="m", **KW)
    assert calls == 2 and response.text == "{}"


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.ConnectError("down"), "connection"),
        (httpx.Response(401), "auth"),
        (httpx.Response(429), "rate"),
        (httpx.Response(503), "server"),
        (httpx.Response(400), "bad_request"),
        (
            httpx.Response(
                200, json={"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]}
            ),
            "incomplete",
        ),
        (httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}), "refusal"),
    ],
)
def test_gemini_errors_map_to_provider_errors(response, kind) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    with pytest.raises(ProviderError) as exc:
        GeminiProvider("SECRETKEY123", transport=httpx.MockTransport(handler)).complete(model="m", **KW)
    assert exc.value.kind == kind and "SECRETKEY123" not in str(exc.value)


def test_anthropic_request_and_response() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "claude-opus-5-5",
                "stop_reason": "end_turn",
                "content": [
                    {"type": "thinking", "thinking": ""},
                    {"type": "text", "text": '{"a": 2, "b": {"c": "y"}}'},
                ],
                "usage": {"input_tokens": 20, "output_tokens": 9},
            },
        )

    p = AnthropicProvider("akey", transport=httpx.MockTransport(handler))
    r = p.complete(model="claude-opus-5-5", **KW)
    assert seen["headers"]["x-api-key"] == "akey" and seen["headers"]["anthropic-version"] == "2026-10-21"
    assert (
        seen["headers"]["anthropic-beta"] == "server-side-fallback-2026-07-01"
        and seen["body"]["fallbacks"] == "default"
    )
    fmt = seen["body"]["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["additionalProperties"] is False
    assert seen["body"]["output_config"]["effort"] == "medium"
    assert (r.text, r.input_tokens, r.output_tokens) == ('{"a": 2, "b": {"c": "y"}}', 20, 9)

    p.complete(model="claude-haiku-5-5", **{**KW, "tier": "fast"})
    assert "fallbacks" not in seen["body"] and seen["body"]["output_config"]["effort"] == "low"


def test_anthropic_refusal() -> None:
    t = httpx.MockTransport(lambda r: httpx.Response(200, json={"stop_reason": "refusal", "content": []}))
    with pytest.raises(ProviderError) as exc:
        AnthropicProvider("k", transport=t).complete(model="m", **KW)
    assert exc.value.kind == "refusal"


class _FakeOpenAI:
    def __init__(self, result) -> None:
        self.result, self.kwargs, self.closed = result, None, False
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.kwargs = kw
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def close(self) -> None:
        self.closed = True


def test_openai_request_and_response() -> None:
    fake = _FakeOpenAI(
        SimpleNamespace(
            status="completed",
            output_text='{"a": 3, "b": {"c": "z"}}',
            usage=SimpleNamespace(input_tokens=4, output_tokens=6),
        )
    )
    made = {}

    def factory(key, timeout):
        made.update(key=key, timeout=timeout)
        return fake

    r = OpenAIProvider("okey", client_factory=factory).complete(model="gpt-x", **KW)
    assert made == {"key": "okey", "timeout": 7} and fake.closed
    fmt = fake.kwargs["text"]["format"]
    assert fmt["strict"] is True and fmt["name"] == "Answer" and fake.kwargs["instructions"] == "sys"
    assert (r.input_tokens, r.output_tokens) == (4, 6)


def test_openai_errors() -> None:
    req = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    cases = [
        (openai.APITimeoutError(request=req), "timeout"),
        (openai.APIConnectionError(request=req), "connection"),
        (openai.RateLimitError("rl", response=httpx2.Response(429, request=req), body=None), "rate"),
        (openai.AuthenticationError("no", response=httpx2.Response(401, request=req), body=None), "auth"),
        (openai.InternalServerError("x", response=httpx2.Response(500, request=req), body=None), "server"),
    ]
    for err, kind in cases:
        fake = _FakeOpenAI(err)
        with pytest.raises(ProviderError) as exc:
            OpenAIProvider("k", client_factory=lambda k, t, f=fake: f).complete(model="m", **KW)
        assert exc.value.kind == kind and fake.closed
    incomplete = _FakeOpenAI(SimpleNamespace(status="incomplete", output_text="", usage=None))
    with pytest.raises(ProviderError) as exc:
        OpenAIProvider("k", client_factory=lambda k, t: incomplete).complete(model="m", **KW)
    assert exc.value.kind == "incomplete"


def test_has_key() -> None:
    assert (
        not OpenAIProvider("").has_key()
        and not GeminiProvider(" ").has_key()
        and AnthropicProvider("x").has_key()
    )
