from __future__ import annotations

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from paralax.core.config import Settings
from paralax.db.models import AdapterCall, Alert
from paralax.llm import FakeLLM, LLMBudgetExceeded, LLMClient, LLMSettings, LLMUnavailable, ProviderError
from paralax.llm.providers import ProviderResponse


class Inner(BaseModel):
    score: int


class Answer(BaseModel):
    label: str
    inner: Inner


GOOD = '{"label": "ok", "inner": {"score": 3}}'


class Stub:
    def __init__(self, name: str, responses: list, *, key: bool = True) -> None:
        self.name, self.responses, self.key, self.calls = name, list(responses), key, []

    def has_key(self) -> bool:
        return self.key

    def complete(self, **kw) -> ProviderResponse:
        self.calls.append(kw)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return ProviderResponse(
            text=r, input_tokens=1000, output_tokens=500, model=kw["model"], provider=self.name
        )


def _client(providers: dict, *, session=None, clock=None, budget: float = 0.0, notifier=None) -> LLMClient:
    return LLMClient(
        session=session,
        clock=clock,
        settings=Settings(_env_file=None),
        llm_settings=LLMSettings(_env_file=None, llm_monthly_budget_usd=budget),
        providers=providers,
        notifier=notifier,
    )


def test_timeout_falls_through_to_next_provider() -> None:
    a = Stub("openai", [ProviderError("openai", "timeout")])
    b = Stub("gemini", [GOOD])
    c = Stub("anthropic", [GOOD])
    out = _client({"openai": a, "gemini": b, "anthropic": c}).complete_json(
        "t", system="s", user="u", schema=Answer, timeout_s=5
    )
    assert out == Answer(label="ok", inner=Inner(score=3))
    assert len(a.calls) == 1 and len(b.calls) == 1 and c.calls == []
    assert a.calls[0]["timeout_s"] == 5 and b.calls[0]["model"] == "gemini-3.5-flash"


def test_invalid_json_retries_same_provider_then_falls_back() -> None:
    a = Stub("openai", ["not json", '{"label": "x"}'])  # bad JSON, then a nested required field missing
    b = Stub("gemini", [GOOD])
    out = _client({"openai": a, "gemini": b, "anthropic": Stub("anthropic", [])}).complete_json(
        "t", system="s", user="ORIGINAL", schema=Answer
    )
    assert out.inner.score == 3
    assert len(a.calls) == 2 and len(b.calls) == 1
    assert a.calls[0]["user"] == "ORIGINAL"
    assert a.calls[1]["user"].startswith("ORIGINAL") and "Validation error" in a.calls[1]["user"]
    assert b.calls[0]["user"] == "ORIGINAL"  # the next provider gets the clean prompt


def test_retry_on_same_provider_can_succeed() -> None:
    a = Stub("openai", ['```json\n{"label": 1}\n```', "```json\n" + GOOD + "\n```"])
    out = _client({"openai": a}).complete_json("t", system="s", user="u", schema=Answer)
    assert out.label == "ok" and len(a.calls) == 2


def test_missing_key_is_skipped_and_all_failing_raises() -> None:
    a = Stub("openai", [GOOD], key=False)
    b = Stub("gemini", [ProviderError("gemini", "rate")])
    c = Stub("anthropic", [ProviderError("anthropic", "auth")])
    client = _client({"openai": a, "gemini": b, "anthropic": c})
    with pytest.raises(LLMUnavailable) as exc:
        client.complete_json("t", system="s", user="u", schema=Answer)
    assert a.calls == []
    assert "no_key" in str(exc.value) and "rate" in str(exc.value) and "auth" in str(exc.value)


def test_fast_tier_and_chain_selection() -> None:
    a, c = Stub("openai", [GOOD]), Stub("anthropic", [GOOD])
    client = _client({"openai": a, "gemini": Stub("gemini", []), "anthropic": c})
    client.complete_json("t", system="s", user="u", schema=Answer, model_tier="fast", chain="judge")
    assert c.calls[0]["model"] == "claude-haiku-5-5" and a.calls == []  # judge chain starts with Claude
    assert client.model_config_hash() != client.model_config_hash("judge")


def test_calls_are_metered(session, clock) -> None:
    a = Stub("openai", [ProviderError("openai", "server")])
    b = Stub("gemini", [GOOD])
    client = _client(
        {"openai": a, "gemini": b, "anthropic": Stub("anthropic", [])}, session=session, clock=clock
    )
    client.bind(job_id="job-9").complete_json("t", system="s", user="u", schema=Answer)
    rows = session.scalars(select(AdapterCall).order_by(AdapterCall.started_at)).all()
    assert [(r.implementation, r.ok) for r in rows] == [
        ("openai:gpt-5.4", False),
        ("gemini:gemini-3.5-flash", True),
    ]
    ok = rows[1]
    assert ok.capability == "llm" and ok.units == 1500 and ok.job_id == "job-9"
    assert ok.cost_usd == pytest.approx((1000 * 1.50 + 500 * 9.0) / 1_000_000)
    assert rows[0].error_class == "ProviderError"


def _spend(session, clock, usd: float) -> None:
    session.add(AdapterCall(capability="llm", implementation="x", started_at=clock.now(), cost_usd=usd))
    session.flush()


class _Notes:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, subject: str, body: str) -> None:
        self.sent.append(subject)


def test_budget_warning_at_80_percent(session, clock) -> None:
    _spend(session, clock, 8.5)
    a = Stub("openai", [GOOD])
    _client({"openai": a}, session=session, clock=clock, budget=10).complete_json(
        "t", system="s", user="u", schema=Answer
    )
    alert = session.scalars(select(Alert).where(Alert.kind == "llm_budget_warning")).one()
    assert alert.severity == "warning" and len(a.calls) == 1


def test_budget_cap_blocks_calls(session, clock) -> None:
    _spend(session, clock, 10.0)
    a = Stub("openai", [GOOD])
    notes = _Notes()
    with pytest.raises(LLMBudgetExceeded):
        _client({"openai": a}, session=session, clock=clock, budget=10, notifier=notes).complete_json(
            "t", system="s", user="u", schema=Answer
        )
    assert a.calls == []
    assert (
        session.scalars(select(Alert).where(Alert.kind == "llm_budget_exceeded")).one().severity == "critical"
    )


def test_last_month_spend_does_not_count(session, clock) -> None:
    session.add(
        AdapterCall(
            capability="llm", implementation="x", started_at=clock.now().replace(month=10), cost_usd=100.0
        )
    )
    session.flush()
    a = Stub("openai", [GOOD])
    _client({"openai": a}, session=session, clock=clock, budget=10).complete_json(
        "t", system="s", user="u", schema=Answer
    )
    assert len(a.calls) == 1


def test_fake_llm() -> None:
    fake = FakeLLM(
        {"a": Answer(label="x", inner=Inner(score=1)), "b": [{"label": "y", "inner": {"score": 2}}]}
    )
    assert fake.complete_json("a", system="", user="", schema=Answer).label == "x"
    assert fake.complete_json("b", system="", user="", schema=Answer).inner.score == 2
    with pytest.raises(LLMUnavailable):
        fake.complete_json("b", system="", user="", schema=Answer)  # list consumed
    with pytest.raises(LLMUnavailable):
        fake.complete_json("unknown", system="", user="", schema=Answer)
    assert [c["task"] for c in fake.calls] == ["a", "b", "b", "unknown"]
    assert fake.model_config_hash() == FakeLLM().model_config_hash()
