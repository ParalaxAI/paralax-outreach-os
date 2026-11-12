"""Write the Person Profiler's live result onto ``people.card``, idempotently. Adds and flushes; the caller
commits (call it from the pipeline's after-run hook, in the job's transaction).

Per card: the profiler's fields (``rules.CARD_FIELDS``) replace the previous profiler fields on
``Person.card``;
keys other agents keep there (``channel_plan``, ``primary_channel``, ``name_ar``, ``public_slug``,
``sources``,
``left_company``, ...) are left as they are. ``Person.language_pref`` follows the card when it is ``en`` or
``ar``.

Guardrails re-checked here, whatever the agent said (defence in depth):
- an erased person is never written to (PP-008, guardrail 7);
- a suppressed or Do-not-contact person, and every person in ``deleted``, keeps only the suppression hash
  (PP-008, locked); the person is suppressed on every channel if not already;
- a card with an uncertain identity is stored without hooks (PP-005); a hook with no source URL, older than
  ``hooks.max_age_days`` or with a sensitive word is dropped and ``usable_hook_count`` recounted (PP-020,
  PP-026);
- fields outside the card schema are never stored (PP-006).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.agents.base import AgentResult
from paralax.agents.person_profiler.engine import AGENT, suppression_hash
from paralax.agents.person_profiler.rules import (
    CARD_FIELDS,
    HOOK_FIELDS,
    as_date,
    classify_content,
    kb_defaults,
)
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Person

MAX_HOOK_AGE_DAYS = 90  # = defaults hooks.max_age_days (PP-020); the Copywriter uses the same limit (CW-005)


def _clean_card(card: Mapping[str, Any], *, now_date: Any, company: str, name: str) -> dict[str, Any]:
    out = {k: card[k] for k in CARD_FIELDS if k in card}
    hooks = []
    for h in out.get("hooks") or []:
        d = as_date(h.get("date"))
        if not h.get("source_url") or d is None or (now_date - d) > timedelta(days=MAX_HOOK_AGE_DAYS):
            continue
        if classify_content(str(h.get("text") or ""), kb_defaults(), mask_names=[company, name])[0]:
            continue
        hooks.append({k: h[k] for k in HOOK_FIELDS if k in h})
    if out.get("identity_uncertain"):
        hooks = []
    for i, h in enumerate(hooks, start=1):
        h["rank"] = i
    out["hooks"] = hooks
    out["usable_hook_count"] = sum(h.get("reason") != "weak" for h in hooks)
    return out


def persist(
    session: Session, result: AgentResult | Mapping[str, Any], *, campaign_id: str, clock: Clock
) -> dict[str, Any]:
    from paralax.db.models import Company
    from paralax.domain.suppression import is_suppressed, suppress_person_everywhere

    out = result.output if isinstance(result, AgentResult) else result
    ret: dict[str, Any] = {"cards": [], "deleted": [], "refused": [], "moved": []}
    if out.get("mode") != "campaign" or out.get("campaign_id") not in (None, campaign_id):
        return ret
    company = session.get(Company, str(out.get("company_id") or "")) if out.get("company_id") else None
    now = clock.now()

    for pid in out.get("deleted") or []:
        person = session.get(Person, str(pid))
        if person is None:
            continue
        if person.erased_at is None:
            person.card = {"suppression_hash": suppression_hash(person.id)}
        if not is_suppressed(session, person_id=person.id):
            suppress_person_everywhere(
                session,
                person.id,
                "profiling_objection",
                source=AGENT,
                created_by=f"agent:{AGENT}",
                clock=clock,
                campaign_id=campaign_id,
            )
        session.flush()
        ret["deleted"].append(person.id)
        record_event(
            session,
            entity_type="person",
            entity_id=person.id,
            type="person_profiler.card_deleted",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={"rule": "PP-008"},
            clock=clock,
        )

    for pid, card in (out.get("cards") or {}).items():
        person = session.get(Person, str(pid))
        if person is None or person.erased_at is not None:
            ret["refused"].append({"person_id": pid, "reason": "erased_or_missing"})
            continue
        if is_suppressed(session, person_id=person.id):
            person.card = {"suppression_hash": suppression_hash(person.id)}
            ret["refused"].append({"person_id": pid, "reason": "suppressed"})
            continue
        clean = _clean_card(
            card, now_date=now.date(), company=company.name if company else "", name=person.full_name
        )
        kept = {
            k: v for k, v in (person.card or {}).items() if k not in CARD_FIELDS and k != "suppression_hash"
        }
        person.card = {**kept, **clean}
        if clean.get("language_pref") in ("en", "ar"):
            person.language_pref = clean["language_pref"]
        session.flush()
        ret["cards"].append(person.id)
        record_event(
            session,
            entity_type="person",
            entity_id=person.id,
            type="person_profiler.card_built",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={
                "decision": clean.get("decision"),
                "usable_hook_count": clean.get("usable_hook_count"),
                "flags": clean.get("flags") or [],
                "card_version": clean.get("card_version"),
            },
            clock=clock,
        )

    for n in out.get("notify") or []:  # PP-035: a job change closes the card and tells the Buyer Mapper
        record_event(
            session,
            entity_type="person",
            entity_id=str(n.get("person_id")),
            type="person_profiler.person_moved",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={"to_agent": n.get("to_agent"), "reason": n.get("reason")},
            clock=clock,
        )
        ret["moved"].append(str(n.get("person_id")))
    session.flush()
    return ret
