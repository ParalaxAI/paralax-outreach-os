"""Multi-provider LLM layer (OpenAI -> Gemini -> Claude by default). See ``client.py``."""

from paralax.llm.client import LLM, LLMClient, month_spend_usd
from paralax.llm.config import LLMSettings, get_llm_settings
from paralax.llm.errors import LLMBudgetExceeded, LLMError, LLMUnavailable, ProviderError
from paralax.llm.fake import FakeLLM

__all__ = [
    "LLM",
    "FakeLLM",
    "LLMBudgetExceeded",
    "LLMClient",
    "LLMError",
    "LLMSettings",
    "LLMUnavailable",
    "ProviderError",
    "get_llm_settings",
    "month_spend_usd",
]
