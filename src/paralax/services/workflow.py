"""How Paralax works, step by step, with live counts (owner request, 12 Nov 2026). Read-only.

The order follows the campaign pipeline (the ``orchestrator/pipeline.py`` docstring): brief, research plan,
Market Mapper, Qualifier, Proxy Researcher, Report Builder, target-list approval, Buyer Mapper,
Contact Finder,
Person Profiler, Channel Strategist, Copywriter, message-sample approval, sending through every safety check,
Conversation Manager, then waves 2 and 3. The Analyst watches all of it. Who sits at which desk,
their names and live status come from ``services.office``; the counts from ``services.analytics``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.models import Approval, Campaign, HumanTask, Message, Person, Report
from paralax.services import analytics, office


@dataclass(frozen=True)
class Step:
    who: str  # an agent name, or "you"
    title: str
    what: str
    count_key: str = ""  # a key in _counts() below
    count_label: str = ""
    approval: str = ""  # approval kind for a step where you decide


STEPS: tuple[Step, ...] = (
    Step(
        "you",
        "Write the brief",
        "Who to target, the offer, the numbers you are happy to claim, the sender. "
        "Nothing starts until you approve it.",
        "campaigns",
        "campaigns",
        "brief",
    ),
    Step(
        "proxy_researcher",
        "Plan the research",
        "Chooses how to research this industry and follows your "
        "instructions. You approve the plan; re-plans with methods you already approved go through.",
        approval="research_plan",
    ),
    Step(
        "market_mapper",
        "Find the companies",
        "Turns the brief into industries and the companies in them, without duplicates.",
        "discovered",
        "companies found",
    ),
    Step(
        "qualifier",
        "Score each company",
        "Size and buying intent from evidence only (no evidence, no points), then a priority: P1, P2 or P3.",
        "qualified",
        "rated P1/P2",
    ),
    Step(
        "proxy_researcher",
        "Research P1 and P2 companies",
        "Reviews, website, booking flow and enquiry tests: "
        "how each company treats its customers. Every finding is stored with its source.",
    ),
    Step(
        "report_builder",
        "Write the reports",
        "An industry view and one page per company, from stored findings only.",
        "reports",
        "reports",
    ),
    Step(
        "you",
        "Approve the target list",
        "You pick which researched companies may be contacted.",
        "approved",
        "approved targets",
        "target_list",
    ),
    Step(
        "buyer_mapper",
        "Find the right people",
        "The people at each approved company, their role in buying and which wave they are in.",
        "people",
        "people found",
    ),
    Step(
        "contact_finder",
        "Find and verify contact details",
        "A verified WhatsApp number, email or LinkedIn per person, with where it came from and when.",
        "reachable",
        "with a verified contact",
    ),
    Step(
        "person_profiler",
        "Profile each person",
        "A short card with sourced talking points, so two people at "
        "the same company never get the same message.",
        "cards",
        "person cards",
    ),
    Step(
        "channel_strategist",
        "Choose the channel",
        "Which channels to use for each person, and in what order.",
    ),
    Step(
        "copywriter",
        "Write one message per person",
        "Evidence-backed, earns a reply before it asks. Drafts that break a rule are held, never sent.",
        "drafts",
        "messages written",
    ),
    Step(
        "you",
        "Approve the message sample",
        "You read a sample of the drafts before any goes out.",
        approval="message_sample",
    ),
    Step(
        "channel_operator",
        "Send safely",
        "Every message passes all 9 safety checks (approvals, do-not-contact, evidence, "
        "account health, target, content, decisions, UAE rules, campaign options) and goes out only "
        "Mon–Fri in UAE hours, at most 1 WhatsApp a day and 2 a week per person.",
        "reached",
        "people reached",
    ),
    Step(
        "conversation_manager",
        "Handle the replies",
        "Reads every reply, honours STOP at once on every channel, "
        "answers or hands over to you, and books meetings.",
        "replied",
        "people replied",
    ),
    Step(
        "you",
        "Take over conversations",
        "Replies that need a person land in Replies.",
        "takeovers",
        "waiting for you",
    ),
)
SINGULAR = {
    "campaigns": "campaign",
    "companies found": "company found",
    "reports": "report",
    "approved targets": "approved target",
    "people found": "person found",
    "person cards": "person card",
    "messages written": "message written",
    "people reached": "person reached",
    "people replied": "person replied",
}
WAVES = (
    "Waves 2 and 3: more people at the same company. Wave 2 starts 3 working days after the company's first "
    "message; wave 3 eight days after that, and only if nobody there has replied."
)


def _counts(db: Session) -> dict[str, int]:
    s = analytics.summary(db)
    s.pop("_facts", None)
    c = {st["key"]: st["n"] for st in s["companies"]}
    p = {st["key"]: st["n"] for st in s["people"]}

    def n(stmt: Any) -> int:
        return int(db.scalar(stmt) or 0)

    cards = sum(1 for (card,) in db.execute(select(Person.card)) if card)
    return {
        "campaigns": n(select(func.count(Campaign.id))),
        "discovered": c["discovered"],
        "qualified": c["qualified"],
        "approved": c["approved"],
        "reports": n(select(func.count(func.distinct(Report.campaign_company_id)))),
        "people": p["found"],
        "reachable": p["reachable"],
        "cards": cards,
        "drafts": n(select(func.count(Message.id)).where(Message.direction == "out")),
        "reached": p["reached"],
        "replied": p["replied"],
        "meetings": p["meeting"],
        "won": p["won"],
        "takeovers": n(select(func.count(HumanTask.id)).where(HumanTask.status == "open")),
    }


def workflow(db: Session, now: datetime) -> dict[str, Any]:
    counts = _counts(db)
    state = office.office_state(db, now)
    desks = {d["name"]: d for d in state["desks"]}
    pending = dict(
        db.execute(
            select(Approval.kind, func.count()).where(Approval.status == "pending").group_by(Approval.kind)
        ).all()
    )
    steps = []
    for i, st in enumerate(STEPS, 1):
        desk = desks.get(st.who)
        steps.append(
            {
                "n": i,
                "you": st.who == "you",
                "agent": st.who if desk else None,
                "first_name": desk["first_name"] if desk else "You",
                "role": desk["role"] if desk else "Your decision",
                "team": desk["team"] if desk else "you",
                "status": desk["status"] if desk else None,
                "status_words": desk["status_words"] if desk else "",
                "title": st.title,
                "what": st.what,
                "count": (count := counts.get(st.count_key) if st.count_key else None),
                "count_label": SINGULAR.get(st.count_label, st.count_label) if count == 1 else st.count_label,
                "waiting": int(pending.get(st.approval, 0)) if st.approval else 0,
                "approval_href": f"/approvals?kind={st.approval}" if st.approval else "",
            }
        )
    analyst = desks["analyst"]
    return {
        "steps": steps,
        "waves": WAVES,
        "analyst": analyst,
        "decisions_waiting": int(pending.get("decision", 0)),
        "outcome": {"meetings": counts["meetings"], "won": counts["won"], "reached": counts["reached"]},
        "teams": state["teams"],
    }
