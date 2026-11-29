"""Strict pydantic schemas for the Copywriter's LLM calls (``LLMClient.complete_json``).

The sales-copy skill returns a ``MessageDraft``; the humanizer's LLM rewrite returns a ``HumanizedDraft``.
The body never carries the opt-out line: the agent appends it exactly as the compliance pack defines it.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

TASK_WRITE = "copywriter.write"
TASK_REWRITE = "copywriter.rewrite"
TASK_HUMANIZE = "copywriter.humanize"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimDraft(_Strict):
    """One sentence (or clause) of the body that states a fact or a number, mapped to its evidence."""

    claim_text: str = Field(min_length=1, description="copied verbatim from the body")
    about: Literal["prospect", "offer"] = "prospect"
    fact_id: str | None = Field(
        default=None, description="a fact id from the brief (a finding id, or 'peers' for the peer count)"
    )
    allowlist_value: float | None = Field(default=None, description="for about=offer: the allow-listed value")
    allowlist_unit: str | None = None


class DeviationDraft(_Strict):
    """A non-default move the research suggests (CW-059). Proposed, never acted on."""

    kind: str = Field(description="one of defaults.yaml deviation.proposable")
    proposed_value: Any = None
    what: str = ""
    reasoning: str = ""
    evidence_finding_ids: list[str] = Field(default_factory=list)
    expected_effect: str = ""
    cost: str = ""
    risk: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class MessageDraft(_Strict):
    subject: str = ""
    body: str = Field(min_length=1, description="the message without the opt-out line")
    language: Literal["en", "ar"] = "en"
    claims: list[ClaimDraft] = Field(default_factory=list)
    rule_ids: list[str] = Field(default_factory=list, description="playbook rule ids applied, e.g. CW-011")
    hook_used: str | None = Field(default=None, description="source_url of the one hook used, or null")
    angle: str = ""
    framing: Literal["neutral", "loss", "gain"] = "neutral"
    deviation: DeviationDraft | None = None
    # CW-066 (owner, 30 Nov 2026): the SOP shape by default; another shape from the menu when this reader or
    # channel calls for it. "why" is the AI's own one-line reason, shown quoted in the agent trail.
    structure: str = Field(default="sop", description="the shape key used, from the structure menu")
    why: str = Field(default="", description="one short sentence: why this shape and framing fit this reader")


class HumanizedDraft(_Strict):
    subject: str = ""
    body: str = Field(min_length=1)
    changes: list[str] = Field(default_factory=list)
