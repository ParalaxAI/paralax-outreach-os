"""LLM error taxonomy.

`ProviderError` is internal to the fallback chain (one provider failed; try the next). Callers only ever see
`LLMUnavailable` (every provider failed: retried by the queue) or `LLMBudgetExceeded` (the monthly cap is hit:
the job fails until a human raises the cap or the month rolls over).
"""

from __future__ import annotations

from paralax.orchestrator.errors import Permanent, Retryable


class LLMError(Exception):
    """Base class for LLM-layer problems."""


class ProviderError(LLMError):
    """One provider failed. ``kind``: no_key | auth | rate | server | timeout | connection | refusal |
    incomplete | bad_request | empty."""

    def __init__(self, provider: str, kind: str, message: str = "") -> None:
        super().__init__(f"{provider}: {kind}: {message}" if message else f"{provider}: {kind}")
        self.provider = provider
        self.kind = kind


class LLMUnavailable(Retryable, LLMError):
    """Every provider in the chain failed (or none has a key). Transient from the queue's point of view."""


class LLMBudgetExceeded(Permanent, LLMError):
    """The monthly LLM budget cap is reached. No call is made."""
