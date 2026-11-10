"""Personal lines from person cards are cited like findings (Day 5): the hook's backing record
(``copywriter.hooks``), the brief's hook fact, the self-check rule ``copy:hook_not_cited`` and the evidence
check over the hook claim. New cases only; the 40-case test set is untouched."""

from __future__ import annotations

import copy
from datetime import timedelta

from sqlalchemy import select

from paralax.agents.copywriter.hooks import backing_finding_id, ensure_hook_findings
from paralax.agents.copywriter.information import HOOK_ID, build_brief
from paralax.db.models import Finding, Person
from paralax.llm import FakeLLM
from tests.agents.copywriter.canned import CANNED
from tests.agents.copywriter.helpers import NOW, case_input, defaults, run

HOOK_URL = "https://example.test/linkedin/omar-second-showroom"
HOOK_LINE = "Saw your post about the second showroom."


def _db_shaped(*, backed: bool = True) -> dict:
    """cw-003 as the DB loader would hand it over: a person id, a hook backed by a ``hook`` finding."""
    inp = copy.deepcopy(case_input("cw-003"))
    inp["person"]["id"] = "p1"
    inp["hooks_need_record"] = True
    hook = inp["person"]["card"]["hooks"][0]
    hook["date"] = (NOW - timedelta(days=10)).date().isoformat()
    if backed:
        hook["finding_id"] = "h1"
        inp["findings"].append(
            {
                "id": "h1",
                "kind": "hook",
                "method": "person_card",
                "metric_key": "hook:B1",
                "text": hook["text"],
                "source_url": HOOK_URL,
                "observed_at": (NOW - timedelta(days=10)).isoformat(),
                "person_id": "p1",
            }
        )
    return inp


def _draft(cite: bool) -> dict:
    d = copy.deepcopy(CANNED["cw-003"])
    if cite:
        d["claims"].append({"claim_text": HOOK_LINE, "about": "prospect", "fact_id": HOOK_ID})
    return d


def test_brief_turns_a_backed_hook_into_a_citable_fact() -> None:
    b = build_brief(_db_shaped(), defaults=defaults(), now=NOW)
    assert b.hook is not None and b.hook.finding_id == "h1"
    assert b.fact(HOOK_ID) is b.hook_fact and b.findings_by_id()["h1"] is b.hook_fact
    assert b.hook_fact.problems == [] and b.hook_fact.person_id == "p1"
    # the headline and proof are still the measured findings, never the hook
    assert b.proof is not None and b.proof.id == "f1"


def test_unbacked_hook_is_cut_with_a_database() -> None:
    b = build_brief(_db_shaped(backed=False), defaults=defaults(), now=NOW)
    assert b.hook is None and any("no_backing_record" in c for c in b.cut_lines)


def test_named_message_cites_the_hook() -> None:
    res = run(FakeLLM({"copywriter.write": _draft(cite=True)}), _db_shaped())
    assert res.output["decision"] == "write", res.output.get("reasons")
    hook_claims = [c for c in res.output["message"]["claims"] if c.get("fact_id") == HOOK_ID]
    assert hook_claims == [
        {"claim_text": HOOK_LINE, "about": "prospect", "fact_id": HOOK_ID, "finding_id": "h1"}
    ]
    assert res.output["information"]["hook_finding_id"] == "h1"


def test_uncited_hook_line_is_rewritten_then_escalated() -> None:
    uncited = _draft(cite=False)
    res = run(FakeLLM({"copywriter.write": uncited, "copywriter.rewrite": uncited}), _db_shaped())
    assert res.output["decision"] == "escalate"
    assert "copy:hook_not_cited" in res.output["self_check"]["first_failures"]


def test_case_mode_hooks_need_no_record() -> None:
    """The eval harness (no database) keeps today's behaviour: the hook is used, no citation required."""
    res = run(FakeLLM({"copywriter.write": CANNED["cw-003"]}), case_input("cw-003"))
    assert res.output["decision"] == "write"


def test_ensure_hook_findings_backs_each_hook_once(session, clock) -> None:
    from tests.guardrails.builders import build_world

    w = build_world(session, clock)
    press = w.finding  # a stored finding the profiler built a company-level hook from
    day = (clock.now() - timedelta(days=5)).date().isoformat()
    w.person.card = {
        "card_version": "pp-1.0",
        "hooks": [
            {"id": "H1", "text": "Company news", "source": f"F:{press.id}", "source_url": "x", "date": day},
            {
                "id": "H2",
                "text": "Posted on LinkedIn on 5 Nov: hiring",
                "source": "B1",
                "date": day,
                "source_url": "https://www.linkedin.com/posts/feras-1",
            },
            {"id": "H3", "text": "unsourced", "source": "B2", "date": day, "source_url": ""},
        ],
    }
    session.flush()
    ids = ensure_hook_findings(session, w.person, campaign_id=w.campaign.id, clock=clock)
    assert ids["H1"] == press.id and "H3" not in ids
    made = session.get_one(Finding, ids["H2"])
    assert made.kind == "hook" and made.person_id == w.person.id and made.company_id == w.company.id
    assert made.source_url.endswith("feras-1") and made.observed_at.date().isoformat() == day
    assert made.extra["from_card"] is True and made.stale_after is not None
    again = ensure_hook_findings(session, w.person, campaign_id=w.campaign.id, clock=clock)
    assert again == ids
    assert len(session.scalars(select(Finding).where(Finding.kind == "hook")).all()) == 1
    rows = [
        {
            "id": made.id,
            "kind": "hook",
            "person_id": w.person.id,
            "source_url": made.source_url,
            "metric_key": made.metric_key,
        }
    ]
    assert backing_finding_id(w.person.card["hooks"][1], rows, w.person.id) == made.id
    # an uncertain identity keeps no hooks (PP-005): nothing is stored
    other: Person = w.other_person
    other.card = {"identity_uncertain": True, "hooks": w.person.card["hooks"]}
    assert ensure_hook_findings(session, other, campaign_id=w.campaign.id, clock=clock) == {}
