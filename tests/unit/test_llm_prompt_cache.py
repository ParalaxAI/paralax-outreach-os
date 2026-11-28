"""Prompt caching (cost audit cut 1, 29 Nov 2026): every call carries a per-task cache key, the provider's
cached input tokens are read, and the meter prices them at the cached rate instead of the full input price."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from paralax.core.config import Settings
from paralax.db.models import AdapterCall
from paralax.llm import LLMClient, LLMSettings
from paralax.llm.providers import ProviderResponse
from paralax.llm.providers.openai_provider import OpenAIProvider

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}
KW = dict(
    system="sys",
    user="usr",
    json_schema=SCHEMA,
    schema_name="Answer",
    tier="strong",
    timeout_s=7,
    max_tokens=50,
)


class _FakeOpenAI:
    def __init__(self, result) -> None:
        self.result, self.kwargs = result, None
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.kwargs = kw
        return self.result

    def close(self) -> None:
        pass


def _resp(cached: int | None):
    details = None if cached is None else SimpleNamespace(cached_tokens=cached)
    return SimpleNamespace(
        status="completed",
        output_text='{"a": 1}',
        usage=SimpleNamespace(input_tokens=5000, output_tokens=100, input_tokens_details=details),
    )


def test_openai_sends_cache_key_and_reads_cached_tokens() -> None:
    fake = _FakeOpenAI(_resp(4096))
    r = OpenAIProvider("k", client_factory=lambda k, t: fake).complete(
        model="gpt-5.4", cache_key="paralax:copywriter.write", **KW
    )
    assert fake.kwargs["prompt_cache_key"] == "paralax:copywriter.write"
    assert (r.input_tokens, r.cached_input_tokens) == (5000, 4096)


def test_openai_without_cache_key_or_details() -> None:
    fake = _FakeOpenAI(_resp(None))
    r = OpenAIProvider("k", client_factory=lambda k, t: fake).complete(model="gpt-5.4", **KW)
    assert "prompt_cache_key" not in fake.kwargs
    assert r.cached_input_tokens == 0


def test_cost_prices_cached_input_lower() -> None:
    s = LLMSettings(_env_file=None)
    full = s.cost_usd("gpt-5.4", 5000, 100)
    cached = s.cost_usd("gpt-5.4", 5000, 100, 4000)
    assert full == pytest.approx((5000 * 1.25 + 100 * 10.0) / 1e6)
    assert cached == pytest.approx((1000 * 1.25 + 4000 * 0.125 + 100 * 10.0) / 1e6)
    # cached can never exceed input, and never goes below zero
    assert s.cost_usd("gpt-5.4", 100, 0, 999) == pytest.approx(100 * 0.125 / 1e6)
    assert s.cost_usd("gpt-5.4", 100, 0, -5) == pytest.approx(100 * 1.25 / 1e6)


def test_unknown_model_charges_cached_at_full_input_price() -> None:
    s = LLMSettings(_env_file=None)
    assert s.cost_usd("mystery", 1000, 0, 1000) == s.cost_usd("mystery", 1000, 0)


def test_cached_price_override_from_env() -> None:
    s = LLMSettings(_env_file=None, llm_prices='{"gpt-5.4": [1.0, 8.0, 0.5]}')
    assert s.cost_usd("gpt-5.4", 2000, 0, 1000) == pytest.approx((1000 * 1.0 + 1000 * 0.5) / 1e6)
    two = LLMSettings(_env_file=None, llm_prices='{"gpt-5.4": [1.0, 8.0]}')
    assert two.cached_input_price("gpt-5.4") == 0.125  # no third value: the table


class _Stub:
    name = "openai"

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def has_key(self) -> bool:
        return True

    def complete(self, **kw) -> ProviderResponse:
        self.calls.append(kw)
        return ProviderResponse(
            text='{"a": 1}',
            input_tokens=5000,
            output_tokens=100,
            model=kw["model"],
            provider="openai",
            cached_input_tokens=4000,
        )


class _A(BaseModel):
    a: int


def test_client_passes_task_cache_key_and_meters_cached(session, clock) -> None:
    stub = _Stub()
    client = LLMClient(
        session=session,
        clock=clock,
        settings=Settings(_env_file=None),
        llm_settings=LLMSettings(_env_file=None, llm_chain="openai", llm_monthly_budget_usd=0),
        providers={"openai": stub},
    )
    client.complete_json("qualifier.judge_fit", system="s", user="u", schema=_A)
    session.flush()
    assert stub.calls[0]["cache_key"] == "paralax:qualifier.judge_fit"
    row = session.scalars(select(AdapterCall)).one()
    assert row.cached_units == 4000 and row.units == 5100
    assert row.cost_usd == pytest.approx((1000 * 1.25 + 4000 * 0.125 + 100 * 10.0) / 1e6)


def test_costs_page_reports_cache_share(session, clock) -> None:
    from paralax.services import costs

    session.add(
        AdapterCall(
            capability="llm",
            implementation="openai:gpt-5.4",
            started_at=clock.now(),
            units=1000.0,
            cached_units=600.0,
            cost_usd=0.001,
        )
    )
    session.flush()
    p = costs.page(session, clock.now())
    assert p["tokens_month"] == 1000 and p["cached_month"] == 600
