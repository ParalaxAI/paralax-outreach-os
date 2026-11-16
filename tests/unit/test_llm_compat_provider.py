"""The OpenAI-compatible provider: request shape, answer parsing and error mapping."""

from __future__ import annotations

import json

import httpx
import pytest

from paralax.llm.errors import ProviderError
from paralax.llm.providers.compat_provider import CompatProvider

SCHEMA = {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"]}


def _provider(handler, **kw) -> CompatProvider:
    return CompatProvider(
        "key", base_url="https://api.example.com/v1/", transport=httpx.MockTransport(handler), **kw
    )


def _call(p: CompatProvider):
    return p.complete(
        system="sys",
        user="usr",
        json_schema=SCHEMA,
        schema_name="Answer",
        model="m",
        tier="fast",
        timeout_s=5,
        max_tokens=100,
    )


def test_it_needs_both_a_key_and_a_base_url() -> None:
    assert not CompatProvider("", base_url="https://x").has_key()
    assert not CompatProvider("k", base_url="").has_key()
    assert CompatProvider("k", base_url="https://x").has_key()


def test_json_object_mode_puts_the_schema_in_the_prompt_and_parses_the_answer() -> None:
    seen: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"label": "ok"}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    resp = _call(_provider(handler))
    assert resp.text == '{"label": "ok"}' and (resp.input_tokens, resp.output_tokens) == (7, 3)
    assert seen["url"] == "https://api.example.com/v1/chat/completions" and seen["auth"] == "Bearer key"
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert '"label"' in seen["body"]["messages"][0]["content"]


def test_schema_mode_sends_a_json_schema() -> None:
    seen: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(req.content)
        choice = {"message": {"content": "{}"}, "finish_reason": "stop"}
        return httpx.Response(200, json={"choices": [choice]})

    _call(_provider(handler, json_mode="schema"))
    assert seen["body"]["response_format"]["type"] == "json_schema"
    assert seen["body"]["response_format"]["json_schema"]["schema"]["additionalProperties"] is False


@pytest.mark.parametrize(
    ("status", "kind"), [(429, "rate"), (401, "auth"), (500, "server"), (400, "bad_request")]
)
def test_http_errors_map_to_provider_error_kinds(status: int, kind: str) -> None:
    with pytest.raises(ProviderError) as exc:
        _call(_provider(lambda r: httpx.Response(status, json={})))
    assert exc.value.kind == kind


def test_a_cut_off_answer_is_incomplete() -> None:
    body = {"choices": [{"message": {"content": '{"la'}, "finish_reason": "length"}]}
    with pytest.raises(ProviderError) as exc:
        _call(_provider(lambda r: httpx.Response(200, json=body)))
    assert exc.value.kind == "incomplete"
