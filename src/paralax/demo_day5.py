"""The Day-5 world on fakes: the Day-2 dealers plus a team page that names Al Saqer's owner, and a FakeLLM
that also answers the Buyer Mapper (names lifted off the page) and writes first touches to NAMED people from
their person card (first name, one cited hook, the role's angle). Nothing touches the network.

    brief → research → Report Builder → target list → Buyer Mapper (named people) → Contact Finder (their
    emails verified; company contacts as before) → Person Profiler (cards with sourced hooks) → Copywriter
    (a named first touch citing the hook) → sample → seed mailbox

``install_fakes`` binds the Day-2 fakes to the Day-2 agents AND the Buyer Mapper and Person Profiler;
``qualify_agents`` seeds TEST QUALIFICATION eval runs for all of them (not real evals). Used by
``tests/e2e/test_day5_named_first_touch.py``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax import demo_day2
from paralax.core.clock import Clock
from paralax.demo_day2 import START, Dealer, World
from paralax.llm import FakeLLM

LLM_LABEL = demo_day2.LLM_LABEL  # same fake model config: one qualification covers every fake agent
DAY5_AGENTS = (*demo_day2.AGENTS, "buyer_mapper", "person_profiler")

# Who each dealer's own team page names (name, title). Only Al Saqer publishes one.
TEAM: dict[str, list[tuple[str, str]]] = {"saqer": [("Khalid Al Saqer", "Owner")]}

# A press article about Al Saqer (test data): the Person Profiler turns it into a sourced, recent hook.
PRESS_URL = "https://gulfnews.example/motoring/al-saqer-new-showroom"
PRESS_TEXT = "Al Saqer Used Cars opens a new showroom in Sharjah to handle more buyer enquiries"
PRESS_DATE = (START - timedelta(days=12)).date()


def _team_html(d: Dealer) -> str:
    rows = "".join(f"<p>{name}, {title}</p>" for name, title in TEAM.get(d.key, []))
    return f"<html><body><h1>Our team at {d.name}</h1>{rows}</body></html>"


class World5(World):
    """The Day-2 world with team pages and a FakeLLM for the Buyer Mapper and named first touches."""

    def __init__(self, dealers: Sequence[Dealer] = demo_day2.DUBAI_SHARJAH, now: datetime = START) -> None:
        super().__init__(dealers, now)

    def pages(self) -> dict[str, str]:
        pages = super().pages()
        for d in self.dealers:
            if not d.domain or d.key not in TEAM:
                continue
            base = f"https://{d.domain}"
            home = pages[base].replace("<nav>", '<nav><a href="/team">Our team</a> ', 1)
            pages[base] = pages[base + "/"] = home
            pages[base + "/team"] = _team_html(d)
        return pages

    def llm(self) -> FakeLLM:
        llm = super().llm()
        llm.responses["buyer_mapper.extract_people"] = self._extract_people
        llm.responses["copywriter.write"] = first_touch
        llm.responses["copywriter.rewrite"] = first_touch
        return llm

    def _extract_people(self, *, system: str, user: str, schema: Any) -> dict[str, Any]:
        """What a careful reader lifts off the team pages: names and titles exactly as written."""
        people = []
        for url in re.findall(r"^=== page: (\S+)$", user, flags=re.MULTILINE):
            if not url.rstrip("/").endswith("/team"):
                continue
            for d in self.dealers:
                if d.domain and d.domain in url:
                    people += [
                        {"name": n, "title": t, "source_url": url, "excerpt": ""}
                        for n, t in TEAM.get(d.key, [])
                    ]
        return {"people": people}


def first_touch(*, system: str, user: str, schema: Any) -> dict[str, Any]:
    """Jab 1. To a named person with a card: their first name, the ONE hook from the card as a cited personal
    line tied to why we write (CW-005, CW-029), what we measured among how many peers (no result), and the
    signer's angle (CW-006). Anyone else (a company inbox, no first name): the Day-2 company-level message."""
    p = json.loads(user)
    person = p.get("person") or {}
    if person.get("is_company_contact") or not person.get("first_name"):
        return demo_day2.first_touch(system=system, user=user, schema=schema)
    company = p["company"]["name"]
    first = person["first_name"]
    sender = (p.get("sender") or {}).get("name") or demo_day2.DEMO_SENDER_NAME
    signature = (p.get("sender") or {}).get("signature") or f"{sender}, Paralax"
    facts = list(p.get("facts") or [])
    by_id = {str(f.get("id")): f for f in facts}
    fact_id = p.get("headline_fact_id") or p.get("proof_fact_id") or (facts[0]["id"] if facts else None)
    headline = by_id.get(str(fact_id), {})
    peers = next((f for f in facts if f.get("kind") == "peer_count"), None)
    among = f"{int(peers['value'])} UAE used-car dealers" if peers and peers.get("value") else "UAE dealers"
    what = demo_day2._measured_what(str(headline.get("text") or ""))
    claim = f"We compared {among} on {what}, {company} included."
    claims: list[dict[str, Any]] = [{"claim_text": claim, "about": "prospect", "fact_id": fact_id}]
    hook = p.get("hook") or {}
    personal, hook_used = "", None
    said = str(hook.get("text") or "").split(": ", 1)[-1].strip().rstrip(".")
    said = re.sub(r"\bthe company\b", company, said, flags=re.IGNORECASE)
    if hook.get("fact_id") and said and not re.search(r"\d", said):
        line = f"I read that {said}."
        personal = f"{line} More showrooms mean more enquiries. "
        claims.append({"claim_text": line, "about": "prospect", "fact_id": hook["fact_id"]})
        hook_used = hook.get("source_url")
    question = (  # the role's angle (CW-006): the owner sees the rank, a manager their team's result
        f"As the owner, would you like to see where {company} stands?"
        if person.get("role") == "signer"
        else "Since you run the team that answers buyers, would you like to see the result?"
    )
    body = f"Hi {first},\n\nThis is {sender} from Paralax. {personal}{claim}\n\n{question}\n\n{signature}"
    return {
        "subject": f"{company} vs other UAE dealers",
        "body": body,
        "language": "en",
        "claims": claims,
        "rule_ids": ["CW-005", "CW-006", "CW-011", "CW-029"],
        "hook_used": hook_used,
        "angle": "rank",
        "framing": "neutral",
    }


def add_press_finding(session: Session, *, campaign_id: str, company_id: str, clock: Clock) -> Any:
    """TEST DATA: a press article about the company, stored as a public fact the Person Profiler reads."""
    from paralax.db.models import Finding

    f = Finding(
        campaign_id=campaign_id,
        company_id=company_id,
        kind="public_fact",
        method="press",
        metric_key="press_article",
        text=PRESS_TEXT,
        observed_at=datetime.combine(PRESS_DATE, datetime.min.time(), tzinfo=START.tzinfo),
        source_url=PRESS_URL,
        captured_by="test_data",
        extra={"source_type": "press_trade_media", "published_at": PRESS_DATE.isoformat(), "language": "en"},
    )
    session.add(f)
    session.flush()
    return f


def install_fakes(world: World5) -> None:
    from paralax.agents.registry import agent_job_handler

    for name in DAY5_AGENTS:
        agent_job_handler(
            name,
            llm_factory=lambda jctx, job: world.llm(),
            adapters_factory=lambda jctx, job: world.adapters(jctx.clock),
        )


def restore_handlers() -> None:
    from paralax.agents.registry import agent_job_handler

    for name in DAY5_AGENTS:
        agent_job_handler(name)


def qualify_agents(session: Session, clock: Clock, agents: Sequence[str] = DAY5_AGENTS) -> None:
    """TEST QUALIFICATION, not a real eval: a passing EvalRun per agent for the FakeLLM's model config."""
    from paralax.agents.knowledge import KnowledgeBase, register_version
    from paralax.db.models import EvalRun

    model_hash = FakeLLM(label=LLM_LABEL).model_config_hash()
    for name in agents:
        pv = register_version(session, KnowledgeBase.load(name), clock)
        session.add(
            EvalRun(
                agent=name,
                playbook_version_id=pv.id,
                model_config_hash=model_hash,
                score=1.0,
                passed=True,
                results={"test_qualification": True, "note": "fakes only; not a real eval"},
                run_at=clock.now(),
            )
        )
    session.flush()
