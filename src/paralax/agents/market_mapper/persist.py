"""Write the Market Mapper's result as domain rows, idempotently. Adds and flushes; the caller commits.

- ``Industry``: one row per mapped industry, keyed by (campaign, name = the industry id, e.g.
``used_car_dealers``).
- ``Company`` (global): found by normalized domain, then by any Google place id, then by an E.164 phone plus
the
  same normalized name; otherwise created. Existing rows gain new phones, sources and size signals (union).
- ``CampaignCompany``: unique per (campaign, company); its industry is set once and never changed (MM-031).
- ``Person``: the company-level contact (``is_company_contact=True``, ``full_name=""``) when the row has a
contact.
- ``Lead``: wave 1, buying_role ``company_contact``, state ``new``.
- ``ContactPoint``: one per (person, channel, value), with the verification computed by the agent.
- Merge events (MM-027) are recorded once, when the campaign company is first created.

Findings are not written here (``apply_result`` writes an agent's findings); the Market Mapper keeps its size
signals on the company row (MM-032: the Qualifier scores them).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from paralax.agents.base import AgentResult
from paralax.agents.market_mapper.names import basic
from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import (
    CampaignCompany,
    Company,
    CompanySourceObservation,
    ContactPoint,
    Industry,
    Lead,
    Person,
)

log = logging.getLogger(__name__)

AGENT = "market_mapper"
BUYING_ROLE = "company_contact"
FIRST_WAVE = 1


def _output(result: AgentResult | Mapping[str, Any]) -> Mapping[str, Any]:
    return result.output if isinstance(result, AgentResult) else result


def _dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v
    if isinstance(v, str) and v:
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _union(existing: list[Any], new: list[Any], key: Any) -> list[Any]:
    out = list(existing or [])
    have = {key(x) for x in out}
    for x in new or []:
        k = key(x)
        if k not in have:
            out.append(x)
            have.add(k)
    return out


class _CompanyIndex:
    """Global company lookup (normalized domain, Google place id, phone + name), loaded once per persist
    call."""

    def __init__(self, session: Session, companies: Any = None) -> None:
        self.by_domain: dict[str, Company] = {}
        self.by_place: dict[str, Company] = {}
        self.by_phone_name: dict[tuple[str, str], Company] = {}
        self.by_listing: dict[str, Company] = {}
        for c in companies if companies is not None else session.scalars(select(Company)):
            self.add(c)

    def add(self, c: Company) -> None:
        if c.normalized_domain:
            self.by_domain.setdefault(c.normalized_domain, c)
        ext = c.external_ids or {}
        for pid in [ext.get("google_place_id"), *(ext.get("google_place_ids") or [])]:
            if pid:
                self.by_place.setdefault(str(pid), c)
        for urls in (ext.get("listing_urls") or {}).values():
            for u in urls or []:
                self.by_listing.setdefault(str(u), c)
        name = basic(c.name)
        for p in c.phones or []:
            self.by_phone_name.setdefault((str(p), name), c)

    def find(self, row: Mapping[str, Any]) -> Company | None:
        dom = row.get("website_domain")
        if dom and dom in self.by_domain:
            return self.by_domain[dom]
        for pid in (row.get("external_ids") or {}).get("google_place_ids") or []:
            if pid in self.by_place:
                return self.by_place[pid]
        name = basic(row.get("name"))
        for p in row.get("phones") or []:
            hit = self.by_phone_name.get((p["e164"], name))
            if hit is not None:
                return hit
        for urls in ((row.get("external_ids") or {}).get("listing_urls") or {}).values():
            for u in urls or []:
                if u in self.by_listing:
                    return self.by_listing[u]
        return None


def _upsert_company(session: Session, index: _CompanyIndex, row: Mapping[str, Any]) -> tuple[Company, bool]:
    domain = row.get("website_domain")
    if domain and session.get_bind().dialect.name == "postgresql":
        # Serialize new identity decisions as well as updates; the in-memory index predates this lock.
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": "company-domain:" + domain},
        )
        existing = session.scalar(
            select(Company).where(Company.normalized_domain == domain).order_by(Company.id).limit(1)
        )
        if existing:
            index.add(existing)
    c = index.find(row)
    created = c is None
    if c is None:
        c = Company(
            name=row["name"][:300],
            normalized_domain=row.get("website_domain") or None,
            website=row.get("website") or "",
            phones=[],
            address=row.get("address") or "",
            city=row.get("city") or "",
            country=row.get("country") or "AE",
            external_ids={},
            size_signals={},
            sources=[],
        )
        session.add(c)
    if not c.website and row.get("website"):
        c.website = row["website"]
    if not c.normalized_domain and row.get("website_domain"):
        c.normalized_domain = row["website_domain"]
    c.phones = _union(list(c.phones or []), [p["e164"] for p in row.get("phones") or []], key=str)
    c.sources = _union(
        list(c.sources or []), list(row.get("sources") or []), key=lambda s: (s.get("kind"), s.get("url"))
    )
    ext = dict(c.external_ids or {})
    new_ids = (row.get("external_ids") or {}).get("google_place_ids") or []
    ext["google_place_ids"] = _union(list(ext.get("google_place_ids") or []), list(new_ids), key=str)
    if ext["google_place_ids"]:
        ext.setdefault("google_place_id", ext["google_place_ids"][0])
    if row.get("name_ar"):
        ext.setdefault("name_ar", row["name_ar"])
    new_listings = (row.get("external_ids") or {}).get("listing_urls") or {}
    if new_listings:  # MM-044: the company's pages on listing platforms, by platform
        have = {k: list(v or []) for k, v in (ext.get("listing_urls") or {}).items()}
        for platform, urls in new_listings.items():
            have[platform] = _union(have.get(platform, []), list(urls or []), key=str)
        ext["listing_urls"] = have
    c.external_ids = ext
    sig = dict(c.size_signals or {})
    sig["signals"] = _union(
        list(sig.get("signals") or []),
        [s for s in row.get("size_signal") or [] if s.get("kind") != "none_found"],
        key=lambda s: (s.get("kind"), s.get("source_url"), s.get("value")),
    )
    for k in ("branches", "group", "is_group", "emirate", "primary_type", "profile_urls", "flags"):
        if row.get(k) not in (None, [], ""):
            sig[k] = row[k]
    c.size_signals = sig
    session.flush()
    index.add(c)
    return c, created


def _merge_summary(
    row: Mapping[str, Any], merges_by_ref: Mapping[str, list[dict[str, Any]]]
) -> dict[str, Any] | None:
    """ONE event per company describing how its listings were merged.

    A place returned by several searches gets the same listing ref each time, so the raw merge list repeats
    the same merge many times over; it is de-duplicated here. Repeat hits of the very same listing are
    counted, not listed as merges."""
    refs = list(dict.fromkeys(str(r) for r in (row.get("refs") or []) + [row.get("ref")] if r))
    seen: set[int] = set()
    merges: list[dict[str, Any]] = []
    for ref in refs:
        for m in merges_by_ref.get(ref, []):
            if id(m) not in seen:
                seen.add(id(m))
                merges.append(m)
    if not merges:
        return None
    kept = str(row.get("ref") or merges[0].get("kept"))
    others = sorted({str(x) for m in merges for x in (m.get("merged") or []) if str(x) != kept})
    repeats = sum(1 for m in merges for x in (m.get("merged") or []) if str(x) == kept)
    return {
        "kept": kept,
        "merged": others,
        "repeat_hits": repeats,
        "rules": sorted({str(m.get("rule")) for m in merges if m.get("rule")}),
        "keys": sorted({str(k) for m in merges for k in (m.get("keys") or [])}),
        "similarity": max((m["similarity"] for m in merges if m.get("similarity") is not None), default=None),
    }


def _company_contact(session: Session, company: Company, language: str) -> Person:
    p = session.scalars(
        select(Person).where(Person.company_id == company.id, Person.is_company_contact.is_(True)).limit(1)
    ).first()
    if p is None:
        p = Person(
            company_id=company.id, full_name="", title="", is_company_contact=True, language_pref=language
        )
        session.add(p)
        session.flush()
    return p


def persist(
    session: Session, result: AgentResult | Mapping[str, Any], *, campaign_id: str, clock: Clock
) -> dict[str, Any]:
    """Write the companies of a Market Mapper result. Returns the ids the pipeline chains on.

    ``{"campaign_id", "industry_ids": {industry: id}, "company_ids", "campaign_company_ids", "person_ids",
    "lead_ids", "contact_point_ids", "rows": [{"ref", "company_id", "campaign_company_id", "industry_id",
    "person_id", "lead_id"}], "created": {table: count}}``. Running it twice writes nothing new.
    """
    out = _output(result)
    created = {
        k: 0 for k in ("industries", "companies", "campaign_companies", "people", "leads", "contact_points")
    }
    ret: dict[str, Any] = {
        "campaign_id": campaign_id,
        "industry_ids": {},
        "company_ids": [],
        "campaign_company_ids": [],
        "person_ids": [],
        "lead_ids": [],
        "contact_point_ids": [],
        "rows": [],
        "created": created,
        "trail_refs": {},  # the agent's row ref -> company id (agent trail)
    }
    if out.get("brief", {}).get("accepted") is False:
        return ret
    reasons = {str(x.get("id")): str(x.get("reason") or "") for x in out.get("industries") or []}
    index = _CompanyIndex(session)
    merges_by_ref: dict[str, list[dict[str, Any]]] = {}
    for m in (out.get("dedupe") or {}).get("merges") or []:
        merges_by_ref.setdefault(str(m.get("kept")), []).append(m)

    def industry(name: str) -> Industry:
        if name in ret["industry_ids"]:
            return session.get_one(Industry, ret["industry_ids"][name])
        row = session.scalars(
            select(Industry).where(Industry.campaign_id == campaign_id, Industry.name == name).limit(1)
        ).first()
        if row is None:
            row = Industry(campaign_id=campaign_id, name=name, reason=reasons.get(name, ""))
            session.add(row)
            session.flush()
            created["industries"] += 1
        elif not row.reason and reasons.get(name):
            row.reason = reasons[name]
        ret["industry_ids"][name] = row.id
        return row

    for row in out.get("companies") or []:
        ind = industry(str(row.get("industry_id") or "unassigned"))
        company, new_company = _upsert_company(session, index, row)
        created["companies"] += new_company
        for source in row.get("sources") or []:
            observed = _dt(source.get("retrieved_at"))
            kind, url = str(source.get("kind") or ""), str(source.get("url") or "")
            if not kind or not observed:
                continue
            existing = session.scalar(
                select(CompanySourceObservation.id)
                .where(
                    CompanySourceObservation.company_id == company.id,
                    CompanySourceObservation.source == kind,
                    CompanySourceObservation.source_url == url,
                    CompanySourceObservation.observed_at == observed,
                )
                .limit(1)
            )
            if not existing:
                session.add(
                    CompanySourceObservation(
                        company_id=company.id,
                        source=kind,
                        source_url=url,
                        observed_at=observed,
                        attributes={"campaign_id": campaign_id},
                    )
                )
        cc = session.scalars(
            select(CampaignCompany).where(
                CampaignCompany.campaign_id == campaign_id, CampaignCompany.company_id == company.id
            )
        ).first()
        if cc is None:
            cc = CampaignCompany(
                campaign_id=campaign_id, company_id=company.id, industry_id=ind.id, status="mapped"
            )
            session.add(cc)
            session.flush()
            created["campaign_companies"] += 1
            merge_event = _merge_summary(row, merges_by_ref)
            if merge_event is not None:
                record_event(
                    session,
                    entity_type="company",
                    entity_id=company.id,
                    type="market_mapper.merged",
                    actor_type="agent",
                    actor_id=AGENT,
                    campaign_id=campaign_id,
                    payload=merge_event,
                    clock=clock,
                )
            if row.get("review_with"):
                record_event(
                    session,
                    entity_type="company",
                    entity_id=company.id,
                    type="market_mapper.dedupe_review",
                    actor_type="agent",
                    actor_id=AGENT,
                    campaign_id=campaign_id,
                    payload={"ref": row.get("ref"), "review_with": row.get("review_with")},
                    clock=clock,
                )
        elif cc.industry_id is None:
            cc.industry_id = ind.id
        rec: dict[str, Any] = {
            "ref": row.get("ref"),
            "company_id": company.id,
            "campaign_company_id": cc.id,
            "industry_id": cc.industry_id,
            "person_id": None,
            "lead_id": None,
        }
        ret["company_ids"].append(company.id)
        ret["trail_refs"][str(row.get("ref"))] = company.id
        ret["campaign_company_ids"].append(cc.id)

        contacts = [x for x in row.get("contacts") or [] if x.get("value")]
        if not contacts:  # no enrichment ran: the public phones are still the company's contacts
            contacts = [
                {
                    "channel": "phone",
                    "value": p["e164"],
                    "source": p.get("seen_at_url", ""),
                    "verification": "unverified",
                    "publicly_listed": True,
                }
                for p in row.get("phones") or []
            ]
        if contacts:
            had = session.scalars(
                select(Person.id).where(Person.company_id == company.id, Person.is_company_contact.is_(True))
            ).first()
            person = _company_contact(
                session, company, "ar" if row.get("name_ar") and not row.get("name") else "en"
            )
            created["people"] += had is None
            lead = session.scalars(
                select(Lead).where(Lead.campaign_id == campaign_id, Lead.person_id == person.id)
            ).first()
            if lead is None:
                lead = Lead(
                    campaign_id=campaign_id,
                    person_id=person.id,
                    campaign_company_id=cc.id,
                    buying_role=BUYING_ROLE,
                    wave=FIRST_WAVE,
                    state="new",
                    state_changed_at=clock.now(),
                )
                session.add(lead)
                session.flush()
                created["leads"] += 1
            for x in contacts:
                channel, value = str(x["channel"]), str(x["value"])
                cp = session.scalars(
                    select(ContactPoint).where(
                        ContactPoint.person_id == person.id,
                        ContactPoint.channel == channel,
                        ContactPoint.value_normalized == value,
                    )
                ).first()
                if cp is None:
                    cp = ContactPoint(
                        person_id=person.id,
                        company_id=company.id,
                        channel=channel,
                        value_normalized=value[:300],
                        source=str(x.get("source") or "")[:500],
                        verification=str(x.get("verification") or "unverified"),
                        verified_at=_dt(x.get("verified_at")),
                        verifier=str(x.get("verifier") or "")[:64],
                        publicly_listed=bool(x.get("publicly_listed")),
                    )
                    session.add(cp)
                    session.flush()
                    created["contact_points"] += 1
                elif x.get("verified_at") and x.get("verification") and cp.verification == "unverified":
                    cp.verification = str(x["verification"])
                    cp.verified_at = _dt(x.get("verified_at"))
                    cp.verifier = str(x.get("verifier") or "")[:64]
                ret["contact_point_ids"].append(cp.id)
            rec.update({"person_id": person.id, "lead_id": lead.id})
            ret["person_ids"].append(person.id)
            ret["lead_ids"].append(lead.id)
        ret["rows"].append(rec)

    session.flush()
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign_id,
        type="market_mapper.persisted",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=campaign_id,
        payload={"created": created, "companies": len(ret["company_ids"])},
        clock=clock,
    )
    _tell_owner(session, out, campaign_id=campaign_id, clock=clock)
    return ret


def _tell_owner(session: Session, out: Mapping[str, Any], *, campaign_id: str, clock: Clock) -> None:
    """Post the run's source summary in the Market Mapper's chat (which platforms were read, how many
    companies came from each). Telling the owner must never fail the persist step."""
    note = str(out.get("owner_update") or "").strip()
    if not note:
        return
    try:
        from paralax.services.agent_chat import post_update

        post_update(session, agent=AGENT, campaign_id=campaign_id, body=note, clock=clock)
    except Exception:  # noqa: BLE001 - the chat is a courtesy; the companies are already written
        log.warning("market_mapper: could not post the source summary to the owner chat", exc_info=True)
