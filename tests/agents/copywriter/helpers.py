from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

from paralax.agents.base import AdapterLookup, AgentContext
from paralax.agents.copywriter.agent import Copywriter  # registers the agent and its hard checks
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.core.clock import FrozenClock
from paralax.db.models import Finding

KB = KnowledgeBase.load("copywriter")
NOW = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)


def case(case_id: str) -> dict[str, Any]:
    return copy.deepcopy(next(c for c in KB.cases if c["id"] == case_id))


def case_input(case_id: str) -> dict[str, Any]:
    return case(case_id)["input"]


def defaults(overrides: dict[str, tuple[Any, str]] | None = None) -> EffectiveDefaults:
    return EffectiveDefaults(
        agent="copywriter", base=copy.deepcopy(KB.defaults), overrides=dict(overrides or {})
    )


def make_ctx(
    llm: Any,
    *,
    session: Any = None,
    clock: Any = None,
    eff: EffectiveDefaults | None = None,
    job_id: str | None = None,
    campaign_id: str | None = None,
) -> AgentContext:
    return AgentContext(
        session=session,
        clock=clock or FrozenClock(NOW),
        settings=None,
        campaign_id=campaign_id,
        job_id=job_id,
        adapters=AdapterLookup({}),
        llm=llm,
        knowledge=KB,
        defaults=eff or defaults(),
        agent_name="copywriter",
        mode="dry_run",
        playbook_version_id="pv-test",
    )


def run(llm: Any, inp: dict[str, Any], **kw: Any):
    return Copywriter().run(make_ctx(llm, **kw), inp)


# ------------------------------------------------------------------------------- database world (Acme Motors)

ACME_CLAIM = (
    "We enquired as buyers at 40 UAE dealers on WhatsApp and timed the first reply, Acme Motors included."
)


def add_peer_finding(world: Any, count: int = 40) -> Finding:
    return world.add_finding(
        kind="observed",
        method="report_builder",
        metric_key="peer_count",
        value_num=float(count),
        unit="",  # Gate 3 compares units: "40 UAE dealers" reads as unit "uae"; a count carries none
        text=f"{count} UAE used-car dealers in the peer set",
        source_url="https://evidence.paralax.test/peers",
    )


def acme_draft(finding_id: str) -> dict[str, Any]:
    return {
        "subject": "Acme Motors vs 40 UAE dealers",
        "body": (
            f"Hi Feras,\n\n{ACME_CLAIM}\n\nYour result surprised us. Want me to send where Acme Motors ranks?"
            "\n\nRonit, Paralax"
        ),
        "language": "en",
        "claims": [{"claim_text": ACME_CLAIM, "about": "prospect", "fact_id": finding_id}],
        "rule_ids": ["CW-011", "CW-019"],
        "hook_used": None,
        "angle": "rank",
        "framing": "neutral",
    }


def acme_input(world: Any, **extra: Any) -> dict[str, Any]:
    return {
        "lead_id": world.lead.id,
        "step": "jab1",
        "channel": "email",
        "batch_id": world.batch.id,
        "sender": {"name": "Ronit"},
        **extra,
    }


def days_ago(n: int) -> datetime:
    return NOW - timedelta(days=n)
