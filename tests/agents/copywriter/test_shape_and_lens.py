"""Copywriter v1.7 (owner, 30 Nov 2026): the SOP shape by default with a menu of others, written for the
reader's role, colleagues never get the same shape, and the structural robotic tells are caught."""

from __future__ import annotations

import pytest

from paralax.agents.copywriter import self_check
from paralax.agents.copywriter.information import build_brief, role_lens
from paralax.agents.copywriter.writer import structure_section
from tests.agents.copywriter.canned import CANNED
from tests.agents.copywriter.helpers import NOW, case_input, defaults


@pytest.mark.parametrize(
    ("title", "lens"),
    [
        ("Finance Manager", "finance"),
        ("Head of IT", "tech"),
        ("CTO", "tech"),
        ("Operations Director", "operations"),
        ("Showroom Sales Manager", "sales"),
        ("Head of Digital Marketing", "marketing"),
        ("Founder & CEO", "owner"),
        ("Receptionist", None),
    ],
)
def test_the_reader_lens_follows_the_title(title: str, lens: str | None) -> None:
    got = role_lens(defaults(), title, is_company_contact=False, role="manager")
    assert (got.get("key") if got else None) == lens


def test_a_company_inbox_gets_no_personal_lens() -> None:
    assert role_lens(defaults(), "CEO", is_company_contact=True, role="company_inbox") == {}


def test_the_prompt_offers_the_sop_shape_first_and_avoids_colleagues_shapes() -> None:
    raw = {
        **case_input("cw-001"),
        "_case_mode": True,
        "other_structures_same_company": ["sop", "short_direct"],
    }
    raw["person"] = {**raw["person"], "title": "Finance Manager"}
    brief = build_brief(raw, defaults=defaults(), now=NOW)
    text = structure_section(brief, defaults())
    assert "use the SOP shape ('sop') by default" in text
    assert "- observation_first:" in text
    assert "use a DIFFERENT one (CW-007, CW-066): short_direct, sop" in text
    assert "Reader lens (CW-067): finance" in text


def _issues(body: str, **brief_extra) -> list[str]:
    brief = build_brief({**case_input("cw-001"), "_case_mode": True}, defaults=defaults(), now=NOW)
    for k, v in brief_extra.items():
        setattr(brief, k, v)
    msg = {
        **CANNED["cw-001"],
        "body": body,
        "language": "en",
        "structure": brief_extra.get("_structure", "sop"),
    }
    return self_check.kb_rules(msg, brief, defaults())


def test_structural_robotic_tells_are_caught() -> None:
    robotic = (
        "Hi Feras, Ronit from Paralax. Our check found a WhatsApp click-to-chat link on your site, and "
        "Falcons GT is included in our dealer research. Could you pass this on "
        "and should I send what we found?"
    )
    got = _issues(robotic)
    assert "copy:robotic_phrase:our check found" in got
    assert "copy:robotic_phrase:click-to-chat" in got
    assert "copy:robotic_phrase:is included in our" in got
    assert "copy:double_ask" in got


def test_an_absent_feature_told_as_a_deficit_is_caught() -> None:
    assert "copy:reads_as_criticism" in _issues(
        "Hi Feras, you have no live chat on your site. Want to see more?"
    )
    neutral = "Hi Feras, on the pages we checked WhatsApp was the only way in. Want to see how others do it?"
    assert "copy:reads_as_criticism" not in _issues(neutral)


def test_colleagues_never_get_the_same_shape() -> None:
    body = CANNED["cw-001"]["body"]
    assert "copy:same_structure_as_colleague" in _issues(body, structures_used=["sop"])
    assert "copy:same_structure_as_colleague" not in _issues(body, structures_used=["peer_first"])
