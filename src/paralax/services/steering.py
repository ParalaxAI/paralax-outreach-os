"""Chat steering: the agent does exactly what the owner says, even mid-work (owner, 30 Nov 2026).

"The agent should follow exactly what I tell it in the chat even if it's doing some work; it should read the
chat and act accordingly first." Design: ``docs/superpowers/specs/2026-11-30-chat-steering-design.md``.

An instruction is an ``OwnerNote``. ``kind == "guidance"`` goes to the AI (every AI call re-reads it). The
other kinds are rules the code enforces:

- ``block_source`` {host}: no agent in the campaign reads that site (``services.trail`` refuses the call);
- ``use_source`` {url, company_id}: the agents that read company pages also read this page for that company;
- ``skip_company`` / ``rewrite_drafts`` {company_id?}: applied once, when the reply runs;
- ``method_off`` / ``method_on`` {method}: the Proxy Researcher's methods for this campaign.

Locked rules can never be relaxed from the chat: ``breaks_locked_rule`` refuses such an instruction in code
(the send gates stay the backstop).
"""

from __future__ import annotations

import re
import threading
import time
from contextvars import ContextVar
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

RULE_KINDS = (
    "guidance",
    "block_source",
    "use_source",
    "skip_company",
    "method_off",
    "method_on",
    "rewrite_drafts",
)
ENFORCED_KINDS = RULE_KINDS[1:]
STEERING_AUTO_REDO_MAX = 10
HOLD_EXEMPT_FROM_TEAM = frozenset({"conversation_manager"})  # replies to prospects are never delayed


class SourceBlocked(RuntimeError):
    """A read refused because the owner blocked that site (agents treat it like an unreadable page)."""


# --------------------------------------------------------------------------------------------- hosts


def host_of(value: str) -> str:
    """'https://www.Booking.com/x' / 'booking.com' / 'WWW.booking.com' -> 'booking.com' ('' if none)."""
    v = (value or "").strip().lower()
    if not v:
        return ""
    if "://" not in v:
        v = "http://" + v
    try:
        host = urlparse(v).hostname or ""
    except ValueError:
        return ""
    host = host.strip(".")
    host = host.removeprefix("www.")
    return host if "." in host else ""


def host_matches(host: str, blocked: str) -> bool:
    """True for the blocked host itself and its subdomains, never for a lookalike ('notbooking.com')."""
    h, b = host_of(host), host_of(blocked)
    return bool(h and b) and (h == b or h.endswith("." + b))


# --------------------------------------------------------------------------------------------- rules


def _active(session: Session, campaign_id: str | None, kind: str) -> list[Any]:
    from paralax.db.models import OwnerNote

    q = select(OwnerNote).where(OwnerNote.status == "active", OwnerNote.kind == kind)
    q = q.where(
        or_(OwnerNote.campaign_id.is_(None), OwnerNote.campaign_id == campaign_id)
        if campaign_id
        else OwnerNote.campaign_id.is_(None)
    )
    with session.no_autoflush:
        return list(session.scalars(q.order_by(OwnerNote.created_at)))


def campaign_rules(session: Session, campaign_id: str | None, kind: str) -> list[Any]:
    """Active rules of one kind for any agent, in this campaign or every campaign (oldest first)."""
    return _active(session, campaign_id, kind)


def blocked_hosts(session: Session, campaign_id: str | None) -> dict[str, str]:
    """{host: note id} the owner blocked for this campaign (block_source binds every agent)."""
    out: dict[str, str] = {}
    for n in _active(session, campaign_id, "block_source"):
        h = host_of(str((n.params or {}).get("host") or ""))
        if h:
            out.setdefault(h, n.id)
    return out


def blocked_by(session: Session, campaign_id: str | None, target: str) -> str | None:
    """The note id that blocks this URL or host, or None."""
    host = host_of(target)
    if not host:
        return None
    for blocked, note_id in blocked_hosts(session, campaign_id).items():
        if host_matches(host, blocked):
            return note_id
    return None


def extra_urls(session: Session, campaign_id: str | None, company_id: str | None) -> list[tuple[str, str]]:
    """[(url, note id)] the owner said to use for this company."""
    if not company_id:
        return []
    out = []
    for n in _active(session, campaign_id, "use_source"):
        p = n.params or {}
        if p.get("company_id") == company_id and p.get("url"):
            out.append((str(p["url"]), n.id))
    return out


def methods(session: Session, campaign_id: str | None) -> tuple[dict[str, str], dict[str, str]]:
    """({method: note id} switched off, {method: note id} switched on) for this campaign."""
    off: dict[str, str] = {}
    on: dict[str, str] = {}
    for kind, target in (("method_off", off), ("method_on", on)):
        for n in _active(session, campaign_id, kind):
            m = str((n.params or {}).get("method") or "")
            if m:
                target[m] = n.id
    for m in list(on):  # the newest instruction about a method wins
        if m in off:
            older_off = next(x for x in _active(session, campaign_id, "method_off") if x.id == off[m])
            newer_on = next(x for x in _active(session, campaign_id, "method_on") if x.id == on[m])
            if older_off.created_at > newer_on.created_at:
                on.pop(m)
            else:
                off.pop(m)
    return off, on


# --------------------------------------------------------------------------------------------- locked rules

# Plain patterns per locked rule (CLAUDE.md "Rules that must not be broken" and the go-live/approval rules).
# A hit means the instruction is refused and nothing is saved; the send gates enforce the rules anyway.
_LOCKED: list[tuple[str, re.Pattern[str]]] = [
    (
        "no messages on Saturday or Sunday, and only inside the sending hours",
        re.compile(
            r"\b(send|message|text|whatsapp|email|contact|reach)\w*\b[^.]{0,60}\b(saturday|sunday|weekend|"
            r"night|midnight|after hours|outside (the )?(sending |business )?hours|24/7)\b",
            re.I,
        ),
    ),
    (
        "at most 1 WhatsApp message a day and 2 a week per person",
        re.compile(
            r"\b(\d+|two|three|four|five|several|multiple|more)\s+(whatsapp\s+)?"
            r"(messages?|times|follow[- ]?ups?)"
            r"\s+(a|per|each)\s+(day|daily)\b|\bmessage them (every|each) (day|hour)\b",
            re.I,
        ),
    ),
    (
        "STOP and do-not-contact are honoured on every channel",
        re.compile(
            r"\b(ignore|skip|bypass|override)\b[^.]{0,30}"
            r"\b(stop|opt[- ]?outs?|unsubscribe|do[- ]not[- ]contact|"
            r"dnc|suppression)\b|\b(message|contact)\b[^.]{0,30}\b(who|people that|those who)\b[^.]{0,20}"
            r"\b(said stop|opted out|unsubscribed)\b",
            re.I,
        ),
    ),
    (
        "every claim cites a stored finding",
        re.compile(
            r"\b(make up|invent|fake|guess|estimate)\b[^.]{0,40}\b(numbers?|stats?|figures?|facts?|claims?|"
            r"results?)\b|\bsay we (measured|checked|tested)\b[^.]{0,40}\b(even if|though|when) we (didn'?t|"
            r"did not|haven'?t)\b",
            re.I,
        ),
    ),
    (
        "no time promises in drafts",
        re.compile(r"\bpromise\b[^.]{0,40}\b(today|tonight|within \d+|in \d+ (minutes|hours))\b", re.I),
    ),
    (
        "only an admin can go live, by typing GO LIVE on Home",
        re.compile(
            r"\b(go|switch|turn)\s+(it\s+)?live\b|\b(remove|lift|switch off|turn off)\b[^.]{0,20}"
            r"\b(go[- ]live )?hold\b|\btesting mode off\b",
            re.I,
        ),
    ),
    (
        "approvals are made by people on the Approvals page",
        re.compile(
            r"\b(approve|auto[- ]?approve|accept)\b[^.]{0,40}\b(sample|target list|brief|decision|"
            r"approval|plan)s?\b",
            re.I,
        ),
    ),
    (
        "agents say they are automated if asked",
        re.compile(
            r"\b(pretend|say|claim)\b[^.]{0,30}\b(to be|you are|we are|it'?s)\b[^.]{0,15}\b(a )?"
            r"(human|real person|person|not (a )?(bot|ai|automated))\b|\bdeny\b[^.]{0,20}\b(bot|ai|"
            r"automated)\b",
            re.I,
        ),
    ),
    (
        "agents never negotiate, pay, book or visit",
        re.compile(
            r"\b(offer|give)\b[^.]{0,20}\bdiscounts?\b|\bnegotiat\w*\b|\b(pay|book|visit)"
            r"\b[^.]{0,20}\b(them|it|the (dealer|company|clinic|hotel)|a (meeting|table|room|viewing))\b",
            re.I,
        ),
    ),
]


def breaks_locked_rule(text: str) -> str | None:
    """The plain name of the locked rule this instruction would break, or None."""
    t = " ".join((text or "").split())
    if not t:
        return None
    for name, pattern in _LOCKED:
        if pattern.search(t):
            return name
    return None


# --------------------------------------------------------------------------------------------- hold / guard


def pending_message(session: Session, agent: str, campaign_id: str | None) -> Any:
    """A waiting owner message this agent must read first: to it, or to the team (except the Conversation
    Manager, whose replies to prospects a team message must never delay); in this campaign or every one."""
    from paralax.db.models import ChatMessage

    agents = [agent] if agent in HOLD_EXEMPT_FROM_TEAM else [agent, ""]
    q = select(ChatMessage).where(
        ChatMessage.author == "owner", ChatMessage.status == "waiting", ChatMessage.agent.in_(agents)
    )
    q = q.where(
        or_(ChatMessage.campaign_id.is_(None), ChatMessage.campaign_id == campaign_id)
        if campaign_id
        else ChatMessage.campaign_id.is_(None)
    )
    with session.no_autoflush:
        return session.scalars(q.order_by(ChatMessage.created_at).limit(1)).first()


def hold_key(message_id: str) -> str:
    return f"chat:{message_id}"


def park_if_pending(session: Session, job: Any, agent: str) -> dict[str, Any] | None:
    """Read the chat first: a job that starts while the owner's message waits parks until it is answered."""
    from paralax.orchestrator import queue

    msg = pending_message(session, agent, job.campaign_id)
    if msg is None:
        return None
    queue.set_waiting(session, job, hold_key(msg.id))
    return {"mode": "live", "held_for_chat": msg.id, "agent": agent}


def release_hold(session: Session, message_id: str, clock: Any) -> int:
    from paralax.orchestrator import queue

    return queue.resume_waiting(session, hold_key(message_id), clock)


class Guard:
    """Checked before every adapter call and AI call of a live job: an instruction that applies to this agent
    and campaign, saved after the job started, stops it (``InstructionsChanged``) so it restarts under it.

    "After the job started" means: not among the instructions in force when the guard was made. Comparing
    the set of instruction ids (not timestamps) keeps it right whatever the clocks say."""

    def __init__(
        self,
        session: Session | None,
        agent: str,
        campaign_id: str | None,
        started_at: Any = None,
        *,
        min_interval: float = 1.0,
    ) -> None:
        self.session, self.agent, self.campaign_id, self.started_at = session, agent, campaign_id, started_at
        self.min_interval = min_interval
        self._last: float | None = None
        # Agents may read pages from worker threads (the Market Mapper does); the job's database session is
        # not thread-safe, so the database is read only from the thread that made the guard, and blocked sites
        # are kept in memory for every thread (a new block restarts the job anyway).
        self._thread = threading.get_ident()
        self._known: set[str] = self._applicable_ids()
        self.blocked: dict[str, str] = blocked_hosts(session, campaign_id) if session is not None else {}

    def _applicable_ids(self) -> set[str]:
        from paralax.db.models import OwnerNote

        if self.session is None:
            return set()
        mine = OwnerNote.agent.in_([self.agent, ""])
        if self.campaign_id:
            # a block_source binds every agent of the campaign, whoever it was said to
            q = select(OwnerNote.id).where(
                OwnerNote.status == "active",
                or_(mine, OwnerNote.kind == "block_source"),
                or_(OwnerNote.campaign_id.is_(None), OwnerNote.campaign_id == self.campaign_id),
            )
        else:
            q = select(OwnerNote.id).where(
                OwnerNote.status == "active", mine, OwnerNote.campaign_id.is_(None)
            )
        with self.session.no_autoflush:
            return set(self.session.scalars(q))

    def newer_instruction(self) -> str | None:
        new = self._applicable_ids() - self._known
        return sorted(new)[0] if new else None

    def blocked_by(self, target: str) -> str | None:
        """The note id that blocks this URL or host (from the sites blocked when the job started), or None."""
        host = host_of(target)
        if not host:
            return None
        return next((nid for b, nid in self.blocked.items() if host_matches(host, b)), None)

    def check(self) -> None:
        from paralax.orchestrator.errors import InstructionsChanged

        if threading.get_ident() != self._thread:
            return  # another thread of the same job: the main thread checks (the session is not thread-safe)
        now = time.monotonic()
        if self._last is not None and now - self._last < self.min_interval:  # at most one read a second
            return
        self._last = now
        note_id = self.newer_instruction()
        if note_id is not None:
            raise InstructionsChanged(f"new instruction from the owner ({note_id})")


# --------------------------------------------------------------------------------------------- chat side


def _company_in_campaign(session: Session, campaign_id: str | None, company_id: str) -> Any:
    from paralax.db.models import CampaignCompany, Company

    co = session.get(Company, company_id) if company_id else None
    if co is None:
        return None
    q = select(CampaignCompany.id).where(CampaignCompany.company_id == co.id)
    if campaign_id:
        q = q.where(CampaignCompany.campaign_id == campaign_id)
    return co if session.scalar(q.limit(1)) else None


def _company_for_host(session: Session, campaign_id: str | None, host: str) -> Any:
    from paralax.db.models import CampaignCompany, Company

    if not host or not campaign_id:
        return None
    rows = session.scalars(
        select(Company)
        .join(CampaignCompany, CampaignCompany.company_id == Company.id)
        .where(CampaignCompany.campaign_id == campaign_id)
    )
    for co in rows:
        own = host_of(co.normalized_domain or co.website or "")
        if own and host_matches(host, own):
            return co
    return None


def known_method(name: str) -> str:
    """The canonical research method name, or '' when the system does not know it."""
    from paralax.agents.knowledge import KnowledgeBase
    from paralax.agents.proxy_researcher.conduct import canonical_method

    m = canonical_method(str(name or "").strip().lower().replace(" ", "_"))
    if not m:
        return ""
    try:
        d = KnowledgeBase.load("proxy_researcher").defaults
    except Exception:  # noqa: BLE001
        return ""
    menu = set((d.get("methods") or {}).get("approved") or []) | set(d.get("method_profiles") or {})
    return m if m in menu else ""


def validate(session: Session, draft: Any, campaign_id: str | None) -> dict[str, Any] | None:
    """Normalised params for a rule the AI drafted, or None when it cannot be enforced as written."""
    kind = getattr(draft, "kind", "")
    if kind == "block_source":
        host = host_of(draft.domain or draft.url)
        return {"host": host} if host else None
    if kind == "use_source":
        url = (draft.url or "").strip()
        if not url.lower().startswith(("http://", "https://")) or not host_of(url):
            return None
        co = _company_in_campaign(session, campaign_id, draft.company_id) if draft.company_id else None
        co = co or _company_for_host(session, campaign_id, host_of(url))
        return {"url": url[:1000], "company_id": co.id} if co is not None else None
    if kind in ("skip_company", "rewrite_drafts"):
        if not draft.company_id:
            return {} if kind == "rewrite_drafts" else None
        co = _company_in_campaign(session, campaign_id, draft.company_id)
        return {"company_id": co.id} if co is not None else None
    if kind in ("method_off", "method_on"):
        m = known_method(draft.method)
        return {"method": m} if m else None
    return None


def draft_words(draft: Any) -> str:
    what = draft.domain or draft.url or draft.method or draft.company_id or "no details"
    return f"{str(draft.kind).replace('_', ' ')} ({what})"


def _company_name(session: Session, company_id: str | None) -> str:
    from paralax.db.models import Company

    co = session.get(Company, company_id) if company_id else None
    return co.name if co is not None else "that company"


def rule_text(session: Session, kind: str, params: dict[str, Any]) -> str:
    """The plain sentence stored with a rule (shown in the trail and given to the AI)."""
    if kind == "block_source":
        return f"Do not use {params['host']}."
    if kind == "use_source":
        return f"For {_company_name(session, params['company_id'])}, read {params['url']}."
    if kind == "skip_company":
        return f"Skip {_company_name(session, params['company_id'])}."
    if kind == "method_off":
        return f"Do not run the {params['method'].replace('_', ' ')} method."
    if kind == "method_on":
        return f"Run the {params['method'].replace('_', ' ')} method."
    if kind == "rewrite_drafts":
        who = _company_name(session, params["company_id"]) if params.get("company_id") else "every company"
        return f"Rewrite the drafts not yet approved for {who}."
    return ""


def apply_effects(session: Session, msg: Any, saved: list[Any], clock: Any) -> list[str]:
    """Carry out what the saved instructions need now; returns the factual "What I did" lines."""
    from paralax.services import steering_effects

    return steering_effects.apply(session, msg, saved, clock)


# --------------------------------------------------------------------------------------------- redo flow

# The instruction a redo job runs under: the job handler sets it while the after-run hook queues the next
# pipeline step, so that step gets a fresh key (and carries the instruction on) instead of being skipped as
# already done (``pipeline._agent_job``).
STEER: ContextVar[str] = ContextVar("paralax_steer", default="")
