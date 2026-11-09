"""Acceptance rule for the Buyer Mapper's handover (what Agent 7, the Contact Finder, checks before it works
on a lead): "every person has a name, a title, a current company matching the target, a profile link and a
role" (SOP; BM-032, locked), and nobody erased or on the do-not-contact list (BM-035). Recorded as a
``HandoverCheck`` (buyer_mapper -> contact_finder)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from paralax.agents.handover import check_handover
from paralax.core.clock import Clock
from paralax.db.models import CampaignCompany, Lead, Person

FROM_AGENT = "buyer_mapper"
ROLES = ("signer", "runs_function", "feels_pain", "influencer")


def lead_handover_failures(session: Session, lead_id: str) -> list[str]:
    from paralax.domain.suppression import is_suppressed

    lead = session.get(Lead, lead_id)
    if lead is None:
        return ["unknown lead"]
    person = session.get(Person, lead.person_id)
    cc = session.get(CampaignCompany, lead.campaign_company_id)
    fails: list[str] = []
    if person is None or person.erased_at is not None:
        return ["person missing or erased"]
    if cc is None or not cc.in_approved_target_list:
        fails.append("company not on the approved target list")
    if person.is_company_contact:
        return fails + is_suppressed(session, person_id=person.id)
    bm = dict((person.card or {}).get("buyer_map") or {})
    if not person.full_name.strip():
        fails.append("no name")
    if not person.title.strip():
        fails.append("no title")
    if cc is not None and person.company_id != cc.company_id:
        fails.append("person's company is not the target")
    if not bm.get("company_match_keys"):
        fails.append("no company match key (BM-021)")
    if not person.profile_url.strip():
        fails.append("no profile link (BM-033)")
    if lead.buying_role not in ROLES or lead.wave not in (1, 2, 3):
        fails.append(f"role/wave {lead.buying_role!r}/{lead.wave!r}")
    if not str(bm.get("relevance") or "").strip():
        fails.append("no relevance (BM-012)")
    if (bm.get("identity_confidence") or {}).get("level") not in ("high", "medium", "low"):
        fails.append("no identity confidence (BM-028)")
    if not bm.get("sources"):
        fails.append("no sources")
    if bm.get("held"):
        fails.append(f"held: {bm['held']}")
    if lead.state == "do_not_contact":
        fails.append("lead is do-not-contact")
    return fails + is_suppressed(session, person_id=person.id)


def check_lead_handover(
    session: Session, lead_id: str, *, clock: Clock, to_agent: str = "contact_finder"
) -> bool:
    return check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent=to_agent,
        subject_type="lead",
        subject_id=lead_id,
        check_fn=lambda: lead_handover_failures(session, lead_id),
        clock=clock,
    )
