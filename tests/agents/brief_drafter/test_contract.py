"""Draft generation is source-bounded and cannot request campaign actions."""

import pytest
from pydantic import ValidationError

from paralax.agents.brief_drafter.engine import draft_business
from paralax.agents.knowledge import KnowledgeBase


class LLM:
    def __init__(self, source="page1", **extra):
        self.source, self.extra = source, extra

    def complete_json(self, *args, schema, **kwargs):
        return schema.model_validate(
            {
                "name": "Scheduling service",
                "description": "Appointment scheduling",
                "offer": "A scheduling assistant",
                "geography": "UAE",
                "segments": [
                    {
                        "name": "Clinics",
                        "problem": "Scheduling work consumes staff time",
                        "rationale": "A hypothesis based on the stated offer",
                        "source_ids": [self.source],
                    }
                ],
                **self.extra,
            }
        )


def test_draft_preserves_valid_source_references():
    draft = draft_business(LLM(), {"business": "Scheduling"}, [{"id": "page1", "text": "Scheduling"}])
    assert draft["segments"][0]["source_ids"] == ["page1"]
    assert "goal_date" not in draft


def test_unavailable_source_cannot_support_a_hypothesis():
    with pytest.raises(ValueError, match="source evidence"):
        draft_business(LLM("invented"), {}, [{"id": "page1", "text": "Scheduling"}])


def test_model_cannot_inject_an_approval_or_send_action():
    with pytest.raises(ValidationError):
        draft_business(LLM(approved=True), {}, [{"id": "page1", "text": "Scheduling"}])


def test_new_agent_knowledge_is_loadable_without_changing_existing_cases():
    kb = KnowledgeBase.load("brief_drafter")
    assert len(kb.cases) == 4
    assert kb.defaults["segments"]["max"] == 5
