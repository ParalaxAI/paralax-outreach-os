"""Write the Buyer Mapper's live result: ``Person`` + ``Lead`` rows for the Contact Finder to verify next.
Idempotent; adds and flushes, the caller commits.

Per person handed over (BM-032 complete, not escalated):
- ``Person``: ``full_name`` and ``title`` as the source wrote them, ``profile_url`` (a LinkedIn URL is stored
  in
  its canonical form so erasure by LinkedIn URL finds it), ``language_pref`` "ar" for an Arabic-only name, and
  ``card``: ``name_ar``, ``honorific``, ``name_key`` plus ``card["buyer_map"]`` (the whole map row: role, also
  roles, wave, relevance sentence, identity and role confidence, match keys, sources, flags, version). Keys
  other agents keep in the card are left alone.
- ``Lead`` (this campaign, this campaign company): ``buying_role``, ``wave``, ``relevance`` (a number: the
  role's
  weight in the decision x role confidence, ``RELEVANCE``), state ``new``. An existing lead is updated only
  while it is still ``new``.
- a LinkedIn profile URL also becomes an UNVERIFIED ``linkedin`` contact point (source = the URL,
  ``collected_at`` = now) so the Contact Finder can verify it (CF-029); nothing else is stored as a contact.
- a ``buyer_mapper.person_mapped`` event with a salted identity hash (company + name key) and no name, so the
  same human is never re-added after erasure or do-not-contact (BM-035; research.py).

Escalated people (an "Sheikh" honorific, an unsettled employer conflict; BM-026, BM-039) get a ``Person`` with
``card["buyer_map"]["held"]`` and a ``manual_review`` human task, and NO lead until a human sets
``card["buyer_map"]["escalation_cleared"] = true`` and the company is re-mapped. People with an incomplete row
(no title) stay with the Buyer Mapper (logged only). No named person at all: the company-level contact (Person
+ wave-1 lead) is ensured (BM-036).

Locked rules re-checked here whatever the agent said (defence in depth): the company must be on the approved
target list and not suppressed; an erased person is never written to; a suppressed person, LinkedIn URL or
identity hash is never (re-)added.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.base import AgentResult
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import CampaignCompany, ContactPoint, Event, HumanTask, Lead, Person

AGENT = "buyer_mapper"


class _KBDefaults:
    """defaults.yaml, read lazily (``get(dotted)``) for the persist-side re-checks."""

    def get(self, key: str, default: Any = None) -> Any:
        from paralax.agents.buyer_mapper.checks import _d

        return _d(key, default)


KB_DEFAULTS = _KBDefaults()
RELEVANCE = {"signer": 1.0, "runs_function": 0.9, "feels_pain": 0.7, "influencer": 0.5}
ROLE_CONFIDENCE_FACTOR = {"certain": 1.0, "probable": 0.8, "uncertain": 0.6}


def relevance_score(row: Mapping[str, Any]) -> float:
    base = RELEVANCE.get(str(row.get("buying_role")), 0.5)
    return round(base * ROLE_CONFIDENCE_FACTOR.get(str(row.get("role_confidence")), 0.6), 3)


def _is_li(url: str) -> bool:
    return "linkedin.com" in (url or "").lower()


def _canon_url(url: str) -> str:
    from paralax.domain.normalize import normalize_linkedin

    return normalize_linkedin(url) if _is_li(url) else (url or "")


def _blocked_hashes(session: Session, company_id: str) -> set[str]:
    from paralax.domain.lead_states import may_receive_outreach
    from paralax.domain.suppression import is_suppressed

    blocked: set[str] = set()
    for p in session.scalars(select(Person).where(Person.company_id == company_id)):
        leads = list(session.scalars(select(Lead).where(Lead.person_id == p.id)))
        dnc = any(not may_receive_outreach(x.state) and x.state != "won" for x in leads)
        if p.erased_at is not None or dnc or is_suppressed(session, person_id=p.id):
            blocked.add(p.id)
    if not blocked:
        return set()
    out: set[str] = set()
    for e in session.scalars(
        select(Event).where(Event.type == "buyer_mapper.person_mapped", Event.entity_id.in_(blocked))
    ):
        h = (e.payload or {}).get("identity_hash")
        if h:
            out.add(str(h))
    return out


def _find_person(
    session: Session, company_id: str, row: Mapping[str, Any], ref: Mapping[str, Any]
) -> Person | None:
    if ref.get("person_id"):
        p = session.get(Person, str(ref["person_id"]))
        if p is not None:
            return p
    url = _canon_url(str(row.get("profile_url") or ""))
    q = select(Person).where(Person.company_id == company_id, Person.is_company_contact.is_(False))
    people = list(session.scalars(q))
    if url and _is_li(url):
        for p in people:
            if p.profile_url == url:
                return p
    for p in people:
        if p.erased_at is None and (p.card or {}).get("name_key") == row.get("name_key"):
            return p
    return None


def _company_contact(session: Session, cc: CampaignCompany, clock: Clock) -> tuple[Person, Lead]:
    p = session.scalars(
        select(Person).where(Person.company_id == cc.company_id, Person.is_company_contact.is_(True)).limit(1)
    ).first()
    if p is None:
        p = Person(company_id=cc.company_id, full_name="", title="", is_company_contact=True)
        session.add(p)
        session.flush()
    lead = session.scalars(
        select(Lead).where(Lead.campaign_id == cc.campaign_id, Lead.person_id == p.id)
    ).first()
    if lead is None:
        lead = Lead(
            campaign_id=cc.campaign_id,
            person_id=p.id,
            campaign_company_id=cc.id,
            buying_role="company_contact",
            wave=1,
            state="new",
            state_changed_at=clock.now(),
        )
        session.add(lead)
        session.flush()
    return p, lead


def persist(
    session: Session, result: AgentResult | Mapping[str, Any], *, campaign_id: str, clock: Clock
) -> dict[str, Any]:
    from paralax.agents.buyer_mapper.engine import handover_ready
    from paralax.agents.buyer_mapper.research import identity_hash
    from paralax.domain.suppression import is_suppressed

    out = result.output if isinstance(result, AgentResult) else result
    ret: dict[str, Any] = {
        "trail_refs": {},  # the agent's person ref -> Person id (agent trail)
        "person_ids": [],
        "lead_ids": [],
        "created_people": 0,
        "created_leads": 0,
        "updated": 0,
        "escalated": [],
        "held": [],
        "refused": [],
        "company_contact_lead_id": None,
    }
    cc_id = out.get("campaign_company_id")
    if not cc_id or out.get("mode") != "campaign" or out.get("decision") not in ("map", "escalate"):
        return ret
    cc = session.get_one(CampaignCompany, str(cc_id))
    if cc.campaign_id != campaign_id:
        raise ValueError("the campaign company belongs to another campaign")
    if not cc.in_approved_target_list or is_suppressed(session, company_id=cc.company_id):
        ret["refused"].append({"id": cc.id, "reason": "company_not_approved_or_suppressed"})
        return ret
    now = clock.now()
    blocked = _blocked_hashes(session, cc.company_id)
    handed = set(map(str, out.get("handed_over") or []))
    refs = out.get("db_refs") or {}
    for row in out.get("people") or []:
        pid = str(row.get("person_id"))
        escalate = row.get("decision") == "escalate"
        complete = handover_ready({**row, "decision": "map"}, KB_DEFAULTS)  # BM-032 re-checked (locked)
        if not escalate and (pid not in handed or not complete):
            ret["held"].append(pid)
            continue
        if escalate and not str(row.get("full_name") or "").strip():
            ret["held"].append(pid)
            continue
        key = str(row.get("name_key") or "")
        url = _canon_url(str(row.get("profile_url") or ""))
        if key and identity_hash(cc.company_id, key) in blocked:
            ret["refused"].append({"id": pid, "reason": "erased_or_do_not_contact"})
            continue
        if url and _is_li(url) and is_suppressed(session, contact_values=[("linkedin", url)]):
            ret["refused"].append({"id": pid, "reason": "suppressed_linkedin"})
            continue
        person = _find_person(session, cc.company_id, row, refs.get(pid) or {})
        if person is not None and (
            person.erased_at is not None or is_suppressed(session, person_id=person.id)
        ):
            ret["refused"].append({"id": pid, "reason": "erased_or_suppressed_person"})
            continue
        created = person is None
        if created:
            person = Person(company_id=cc.company_id, is_company_contact=False)
            session.add(person)
        bm = {
            k: row.get(k)
            for k in (
                "buying_role",
                "also_roles",
                "wave",
                "relevance",
                "identity_confidence",
                "role_confidence",
                "how_judged",
                "company_match_keys",
                "mobilizer_signals",
                "sources",
                "flags",
                "decision",
                "version",
            )
        }
        old_bm = dict((person.card or {}).get("buyer_map") or {})
        bm["escalation_cleared"] = bool(old_bm.get("escalation_cleared"))
        bm["mapped_at"] = now.isoformat()
        bm["held"] = "escalated" if escalate else None
        li_src = next((s for s in row.get("sources") or [] if s.get("type") == "linkedin_profile"), None)
        if li_src is not None and _is_li(str(row.get("profile_url") or "")):
            bm["linkedin_read"] = {"company_link": True, "current": True}
        person.full_name = str(row.get("full_name") or "")[:200]
        person.title = str(row.get("title") or "")[:200]
        person.profile_url = url[:500]
        if not person.full_name and row.get("name_ar"):
            person.language_pref = "ar"
        card = dict(person.card or {})
        card.update(
            {
                "name_ar": row.get("name_ar") or card.get("name_ar"),
                "honorific": row.get("honorific") or card.get("honorific"),
                "name_key": key,
                "buyer_map": bm,
            }
        )
        person.card = card
        session.flush()
        ret["person_ids"].append(person.id)
        ret["trail_refs"][pid] = person.id
        ret["created_people"] += created
        ret["updated"] += not created
        record_event(
            session,
            entity_type="person",
            entity_id=person.id,
            type="buyer_mapper.person_mapped",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={"identity_hash": identity_hash(cc.company_id, key) if key else None, "created": created},
            clock=clock,
        )
        if escalate:
            ret["escalated"].append(person.id)
            open_task = session.scalars(
                select(HumanTask).where(
                    HumanTask.kind == "manual_review",
                    HumanTask.status == "open",
                    HumanTask.reason.like(f"%{person.id}%"),
                )
            ).first()
            if open_task is None:
                why = ", ".join(row.get("flags") or []) or "conflicting sources"
                session.add(
                    HumanTask(
                        kind="manual_review",
                        campaign_id=campaign_id,
                        reason=(
                            f"Buyer Mapper escalation (BM-039) for person {person.id} at company "
                            f"{cc.company_id}: {why}. Review, then set card.buyer_map.escalation_cleared and "
                            "re-map the company."
                        ),
                    )
                )
                session.flush()
            continue
        lead = session.scalars(
            select(Lead).where(Lead.campaign_id == campaign_id, Lead.person_id == person.id)
        ).first()
        if lead is None:
            lead = Lead(
                campaign_id=campaign_id,
                person_id=person.id,
                campaign_company_id=cc.id,
                buying_role=str(row.get("buying_role")),
                wave=int(row.get("wave") or 1),
                relevance=relevance_score(row),
                state="new",
                state_changed_at=now,
            )
            session.add(lead)
            ret["created_leads"] += 1
        elif lead.state == "new":
            lead.buying_role = str(row.get("buying_role"))
            lead.wave = int(row.get("wave") or lead.wave)
            lead.relevance = relevance_score(row)
        session.flush()
        ret["lead_ids"].append(lead.id)
        if url and _is_li(url):
            cp = session.scalars(
                select(ContactPoint).where(
                    ContactPoint.person_id == person.id,
                    ContactPoint.channel == "linkedin",
                    ContactPoint.value_normalized == url,
                )
            ).first()
            if cp is None:
                session.add(
                    ContactPoint(
                        person_id=person.id,
                        company_id=cc.company_id,
                        channel="linkedin",
                        value_normalized=url[:300],
                        source=str(row.get("profile_url") or url)[:500],
                        collected_at=now,
                        verification="unverified",
                    )
                )
                session.flush()
    if (out.get("company_contact") or {}).get("created"):
        _, lead = _company_contact(session, cc, clock)
        ret["company_contact_lead_id"] = lead.id
    record_event(
        session,
        entity_type="campaign_company",
        entity_id=cc.id,
        type="buyer_mapper.persisted",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=campaign_id,
        payload={k: v for k, v in ret.items() if k not in ("person_ids", "lead_ids")}
        | {"people": len(ret["person_ids"]), "leads": len(ret["lead_ids"])},
        clock=clock,
    )
    return ret


def after_hook(jctx: Any, job: Any, result: Any, applied: dict[str, Any]) -> dict[str, Any]:
    """Pipeline glue for ``register_after_hook("buyer_mapper", after_hook)``: persist the map, then queue the
    LinkedIn pass for new people whose profile still needs a read (their leads exist now). The integrator
    decides when the Contact Finder runs (``enqueue_contact_finder`` below is the one-line helper)."""
    from paralax.orchestrator.queue import enqueue

    s, clock = jctx.session, jctx.clock
    out = result.output if hasattr(result, "output") else dict(result or {})
    persisted = persist(s, result, campaign_id=job.campaign_id, clock=clock)
    follow: list[str] = []
    cc_id = out.get("campaign_company_id")
    if cc_id and out.get("linkedin_followup") and out.get("pass") != "linkedin" and persisted["lead_ids"]:
        enqueue(
            s,
            kind=f"agent.{AGENT}",
            payload={"input": {"campaign_company_id": cc_id, "pass": "linkedin"}},
            idempotency_key=f"agent.{AGENT}:{cc_id}:linkedin:{job.id}",
            campaign_id=job.campaign_id,
            company_id=out.get("company_id"),
            clock=clock,
        )
        follow.append("linkedin_pass")
    return {"persisted": persisted, "follow_up": follow}


def enqueue_contact_finder(
    session: Session, *, campaign_company_id: str, campaign_id: str, clock: Clock, key: str
) -> Any:
    """Queue the Contact Finder for a mapped company (the next step; idempotent on ``key``)."""
    from paralax.orchestrator.queue import enqueue

    cc = session.get_one(CampaignCompany, campaign_company_id)
    return enqueue(
        session,
        kind="agent.contact_finder",
        payload={"input": {"campaign_company_id": campaign_company_id}},
        idempotency_key=f"agent.contact_finder:{campaign_company_id}:{key}",
        campaign_id=campaign_id,
        company_id=cc.company_id,
        clock=clock,
    )
