"""``FakeLLM`` for tests: canned pydantic objects keyed by task name. No network, no metering."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel

from paralax.llm.errors import LLMUnavailable

Canned = BaseModel | dict[str, Any] | Callable[..., Any] | list[Any]


class FakeLLM:
    """``responses[task]`` may be a model instance, a dict (validated into ``schema``), a callable
    ``fn(system=, user=, schema=)`` returning either, or a list consumed one item per call. ``"*"`` matches
    any task. A missing task raises ``LLMUnavailable`` (as if every provider failed)."""

    def __init__(self, responses: Mapping[str, Canned] | None = None, *, label: str = "fake") -> None:
        self.responses: dict[str, Canned] = dict(responses or {})
        self.label = label
        self.calls: list[dict[str, Any]] = []

    def model_config_hash(self, which: str = "generation") -> str:
        return hashlib.sha256(f"fake:{self.label}:{which}".encode()).hexdigest()

    def complete_json[M: BaseModel](
        self,
        task: str,
        *,
        system: str,
        user: str,
        schema: type[M],
        model_tier: str = "strong",
        timeout_s: float = 60,
        max_tokens: int | None = None,
        chain: str = "generation",
    ) -> M:
        self.calls.append(
            {
                "task": task,
                "system": system,
                "user": user,
                "schema": schema,
                "tier": model_tier,
                "chain": chain,
            }
        )
        if task in self.responses:
            canned = self.responses[task]
        elif "*" in self.responses:
            canned = self.responses["*"]
        else:
            raise LLMUnavailable(f"FakeLLM has no canned response for task {task!r}")
        if isinstance(canned, list):
            if not canned:
                raise LLMUnavailable(f"FakeLLM ran out of canned responses for task {task!r}")
            canned = canned.pop(0)
        if callable(canned) and not isinstance(canned, BaseModel):
            canned = canned(system=system, user=user, schema=schema)
        if isinstance(canned, schema):
            return canned
        if isinstance(canned, BaseModel):
            return schema.model_validate(canned.model_dump())
        return schema.model_validate(canned)
