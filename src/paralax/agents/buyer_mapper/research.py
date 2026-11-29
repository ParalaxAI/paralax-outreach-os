"""Live research for the Buyer Mapper: where the observations come from. Read-only by construction.

Sources, in order:
1. people already mapped at the company (re-map on change, BM-014): their stored sources, title and lead;
2. observations handed in with the job (``input.observations``: a human, a Sales Navigator export the owner
   made by hand, another agent), validated like any other;
3. the company's own public pages (BM-017 strength 2): the home page and up to ``MAX_TEAM_PAGES`` team /
   about / leadership pages (English and Arabic link words, BM-019), fetched with GET through ``web_fetch``
   (no login, no form, robots.txt honoured) at ``pacing.max_requests_per_domain_per_minute``. The LLM only
   lifts names and titles off the page text; a name that is not on the page is dropped, a title that is not
   verbatim on the page becomes "no title" (BM-005).

Not used (BM-016): the DMCC directory, leaked or bought data, LinkedIn search or export through any account,
direct linkedin.com fetches. LinkedIn profiles are read only by the engine through the budgeted reader.

Do-not-contact (BM-035, locked): erased people keep no name, so every person the Buyer Mapper maps leaves a
salted identity hash (company + name key) in a ``buyer_mapper.person_mapped`` event. A person later erased,
suppressed or moved to do-not-contact blocks that hash, so the same human found again on a new page is never
re-added.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from paralax.agents.buyer_mapper import engine as E
from paralax.agents.buyer_mapper.names import fold, parse_name

MAX_TEAM_PAGES = 3
MAX_PAGE_CHARS = 8000
TEAM_WORDS = (
    "team",
    "about",
    "leadership",
    "management",
    "our-people",
    "people",
    "who-we-are",
    "doctors",
    "board",
    "من نحن",
    "فريق",
    "الإدارة",
    "فريقنا",
)
SLEEP: Callable[[float], None] = time.sleep  # tests replace it


class ExtractedPerson(BaseModel):
    name: str = Field(description="the person's name exactly as written on the page")
    name_ar: str = Field("", description="the Arabic name exactly as written, if the page gives one")
    title: str = Field("", description="the job title exactly as written on the page; empty if none")
    source_url: str = Field(description="the URL of the page the name is on")
    excerpt: str = Field("", description="<= 15 words quoted from the page about this person's work")


class PeopleOnPage(BaseModel):
    people: list[ExtractedPerson] = Field(default_factory=list)
    # The AI's own one-line reason, shown quoted in the agent trail (owner, 29 Nov 2026).
    why: str = Field(
        "", description="one short sentence: why these people matter for the problem, or none found"
    )


def identity_hash(company_id: str, name_key: str) -> str:
    from paralax.domain.suppression import hash_value

    return hash_value("person", f"bm:{company_id}:{name_key}")


@dataclass
class Collected:
    observations: list[E.Obs] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    blocked_hashes: set[str] = field(default_factory=set)
    blocked_urls: set[str] = field(default_factory=set)
    suppressed: Callable[[E.Obs], list[str]] | None = None


def campaign_view(session: Any, camp: Any, inp: Mapping[str, Any]) -> dict[str, Any]:
    """The campaign as the engine reads it: the function (BM-002), the D1 switch (read, never changed), and
    any do-not-contact names supplied with the job."""
    from paralax.db.models import Brief
    from paralax.services.campaign_options import campaign_options

    opts = dict(campaign_options(camp))
    fn = str(inp.get("function") or "")
    offer_type = str(inp.get("offer_type") or "")
    how = "input"
    if not fn and not offer_type:
        brief = session.get(Brief, camp.approved_brief_id) if camp.approved_brief_id else None
        text = fold(f"{getattr(brief, 'offer', '')} {getattr(brief, 'direction', '')}")
        if any(w in text for w in ("bookkeeping", "accounting", "accounts", "vat", "payroll")):
            fn = "finance"
        elif any(w in text for w in ("booking", "appointment", "front desk", "reception", "patient")):
            fn = "front_desk"
        else:
            fn = "sales"
        how = "brief keywords"
    return {
        "function": fn,
        "offer_type": offer_type,
        "function_from": how,
        "options": opts,
        "do_not_contact": list(inp.get("do_not_contact") or []),
    }


def _existing(session: Any, company_id: str, campaign_id: str, out: Collected) -> None:
    from paralax.db.models import Event, Lead, Person
    from paralax.domain.lead_states import may_receive_outreach
    from paralax.domain.suppression import is_suppressed

    people = list(
        session.scalars(
            select(Person).where(Person.company_id == company_id, Person.is_company_contact.is_(False))
        )
    )
    blocked_ids: set[str] = set()
    for p in people:
        leads = list(session.scalars(select(Lead).where(Lead.person_id == p.id)))
        dnc = any(not may_receive_outreach(lead.state) and lead.state != "won" for lead in leads)
        if p.erased_at is not None or dnc or is_suppressed(session, person_id=p.id):
            blocked_ids.add(p.id)
            if p.profile_url:
                out.blocked_urls.add(p.profile_url)
            continue
        card = dict(p.card or {})
        bm = dict(card.get("buyer_map") or {})
        lead = next((x for x in leads if x.campaign_id == campaign_id), None)
        srcs = [dict(s) for s in bm.get("sources") or [] if isinstance(s, Mapping)]
        if not srcs and p.profile_url:
            srcs = [
                {
                    "type": "linkedin_profile" if "linkedin.com" in p.profile_url else "company_website",
                    "url": p.profile_url,
                }
            ]
        for s in srcs:  # what an earlier read established about LinkedIn stays known
            if s.get("type") == "linkedin_profile" and bm.get("linkedin_read"):
                s.update(
                    {
                        k: v
                        for k, v in bm["linkedin_read"].items()
                        if k in ("company_link", "current", "company", "started")
                    }
                )
        out.observations.append(
            E.Obs(
                id=f"db:{p.id}",
                name=p.full_name,
                title=p.title or None,
                sources=[E.Src.from_dict(s, f"db:{p.id}-s{i}") for i, s in enumerate(srcs, 1)],
                name_ar=str(card.get("name_ar") or ""),
                db_person_id=p.id,
                lead_id=lead.id if lead is not None else None,
                escalation_cleared=bool(bm.get("escalation_cleared")),
            )
        )
    if blocked_ids:
        evs = session.scalars(
            select(Event).where(Event.type == "buyer_mapper.person_mapped", Event.entity_id.in_(blocked_ids))
        )
        for e in evs:
            h = (e.payload or {}).get("identity_hash")
            if h:
                out.blocked_hashes.add(str(h))
    out.notes.append(
        f"{len(out.observations)} already mapped, {len(blocked_ids)} blocked (erased / do-not-contact)"
    )


def _grounded(text: str, page: str) -> bool:
    t = " ".join(fold(text).split())
    return bool(t) and t in page


def _owner_pages(ctx: Any, company: Any, get: Any) -> list[Any]:
    """Pages the owner told us to read for this company (chat steering), with the instruction as the cause."""
    from paralax.services import steering, trail

    if ctx.session is None:
        return []
    out = []
    for url, note_id in steering.extra_urls(ctx.session, ctx.campaign_id, company.id):
        with ctx.trail.because(trail.note(note_id)):
            page = get(url)
        if page is not None:
            out.append(page)
    return out


def _website(ctx: Any, company: Any, campaign: Mapping[str, Any], env: E.Env, out: Collected) -> None:
    from paralax.adapters.capabilities.web_fetch import RobotsDisallowed, extract_links

    site = company.website or (f"https://{company.normalized_domain}" if company.normalized_domain else "")
    if not site:
        _listings(ctx, company, campaign, env, out)
        return
    try:
        fetcher = ctx.adapters["web_fetch"]
    except Exception as exc:  # noqa: BLE001 - optional tool
        env.log("web_fetch_unavailable", error=str(exc)[:200])
        out.notes.append("web_fetch unavailable")
        return
    per_min = max(1, int(env.d.get("pacing.max_requests_per_domain_per_minute") or 2))
    fetched = 0

    def get(url: str) -> Any:
        nonlocal fetched
        if fetched:
            SLEEP(60.0 / per_min)  # human pace (BM-015)
        fetched += 1
        try:
            page = fetcher.fetch(url)
        except RobotsDisallowed:
            env.log("fetch", url=url, result="robots_disallowed")
            return None
        except Exception as exc:  # noqa: BLE001 - one bad page never fails the run
            env.log("fetch", url=url, result=f"error {type(exc).__name__}")
            return None
        env.log("fetch", url=url, status=page.status, method="GET")
        return page if page.status < 400 else None

    home = get(site)
    if home is None:
        out.notes.append("home page not readable")
        return
    pages = [home]
    team: list[str] = []
    for link in extract_links(home):
        low = fold(f"{link.url} {link.text}")
        if link.internal and link.url not in team and any(w in low for w in TEAM_WORDS):
            team.append(link.url)
    for url in team[:MAX_TEAM_PAGES]:
        p = get(url)
        if p is not None:
            pages.append(p)
    pages += _owner_pages(ctx, company, get)
    _extract(
        ctx, company, campaign, env, out, pages, src_type="company_website", prefix="web", label="website"
    )


def _extract(
    ctx: Any,
    company: Any,
    campaign: Mapping[str, Any],
    env: E.Env,
    out: Collected,
    pages: list[Any],
    *,
    src_type: str,
    prefix: str,
    label: str,
) -> None:
    """The LLM lifts names and titles off already-fetched pages; code keeps only what is verbatim on them."""
    body = "\n\n".join(f"=== page: {p.final_url or p.url}\n{(p.text or '')[:MAX_PAGE_CHARS]}" for p in pages)
    fn = campaign.get("function") or "sales"
    try:
        res = ctx.llm.complete_json(
            "buyer_mapper.extract_people",
            system=(
                "You read a company's own public web pages and list the people named on them who work for "
                "the company, with their job titles. Copy names and titles exactly as written (English or "
                "Arabic); "
                "never translate, transliterate, guess a title or add a person who is not named. Leave the "
                "title empty when the page gives none. Do not record personal details (family, nationality, "
                "photos, social accounts)."
            ),
            user=f"Company: {company.name}. Function of interest: {fn}.\n\n{body}",
            schema=PeopleOnPage,
            model_tier="fast",
        )
    except Exception as exc:  # noqa: BLE001 - no model: the run goes on with the other sources
        env.log("extract_people_unavailable", error=type(exc).__name__)
        out.notes.append("people extraction unavailable (no model)")
        return
    texts = {(p.final_url or p.url): " ".join(fold(p.text or "").split()) for p in pages}
    when = {(p.final_url or p.url): p.fetched_at.isoformat() for p in pages}
    kept = dropped = 0
    for i, x in enumerate(res.people, 1):
        page = texts.get(x.source_url)
        if page is None or not (_grounded(x.name, page) or (x.name_ar and _grounded(x.name_ar, page))):
            dropped += 1
            continue
        title = x.title if x.title and _grounded(x.title, page) else None
        excerpt = (
            x.excerpt if x.excerpt and len(x.excerpt.split()) <= 15 and _grounded(x.excerpt, page) else ""
        )
        out.observations.append(
            E.Obs(
                id=f"{prefix}{i}",
                name=x.name if _grounded(x.name, page) else "",
                name_ar=x.name_ar if x.name_ar and _grounded(x.name_ar, page) else "",
                title=title,
                sources=[
                    E.Src(
                        sid=f"{prefix}{i}-s1",
                        type=src_type,
                        url=x.source_url,
                        observed_at=when.get(x.source_url),
                        excerpt=excerpt,
                    )
                ],
            )
        )
        kept += 1
    out.notes.append(f"{label}: {len(pages)} page(s), {kept} people kept, {dropped} not on the page dropped")


MARKETPLACE_HOSTS = (
    "dubicars.com",
    "dubizzle.com",
    "bayut.com",
    "propertyfinder.ae",
    "yellowpages.ae",
    "connect.ae",
    "practo.com",
    "okadoc.com",
)
MAX_LISTING_PAGES = 2


def _listings(ctx: Any, company: Any, campaign: Mapping[str, Any], env: E.Env, out: Collected) -> None:
    """A company with no website of its own: read its dealer / broker / clinic page on a known marketplace
    (BM-017 strength 4, source type ``marketplace_profile``). A social page is not read: it is not on the
    allowed list and rarely loads without a login."""
    from paralax.adapters.capabilities.web_fetch import RobotsDisallowed
    from paralax.domain.normalize import normalize_domain

    urls = [
        str(s.get("url"))
        for s in company.sources or []
        if isinstance(s, Mapping)
        and s.get("url")
        and any(h in normalize_domain(str(s.get("url"))) for h in MARKETPLACE_HOSTS)
    ][:MAX_LISTING_PAGES]
    if not urls:
        out.notes.append("no own website and no marketplace page recorded")
        return
    try:
        fetcher = ctx.adapters["web_fetch"]
    except Exception as exc:  # noqa: BLE001 - optional tool
        env.log("web_fetch_unavailable", error=str(exc)[:200])
        out.notes.append("web_fetch unavailable")
        return
    per_min = max(1, int(env.d.get("pacing.max_requests_per_domain_per_minute") or 2))
    pages: list[Any] = []
    for n, url in enumerate(urls):
        if n:
            SLEEP(60.0 / per_min)  # human pace (BM-015)
        try:
            page = fetcher.fetch(url)
        except RobotsDisallowed:
            env.log("fetch", url=url, result="robots_disallowed")
            continue
        except Exception as exc:  # noqa: BLE001 - one bad page never fails the run
            env.log("fetch", url=url, result=f"error {type(exc).__name__}")
            continue
        env.log("fetch", url=url, status=page.status, method="GET")
        if page.status < 400:
            pages.append(page)
    if not pages:
        out.notes.append("no own website; the marketplace page was not readable")
        return
    _extract(
        ctx,
        company,
        campaign,
        env,
        out,
        pages,
        src_type="marketplace_profile",
        prefix="mkt",
        label="marketplace",
    )


def name_from_profile_url(url: str) -> str:
    """A person's name from a LinkedIn /in/ link, or "" when the link does not carry two plain name words.
    ``linkedin.com/in/feras-al-khan-1a2b3c`` -> "Feras Al Khan". Only a label for a human to confirm."""
    import re
    from urllib.parse import unquote, urlsplit

    parts = urlsplit(url if "//" in url else f"https://{url}")
    if "linkedin.com" not in parts.netloc.casefold():
        return ""
    m = re.match(r"^/in/([^/?#]+)", unquote(parts.path))
    if not m:
        return ""
    words = [w for w in re.split(r"[-_.]+", m.group(1)) if w]
    while words and re.search(r"\d", words[-1]):  # the trailing id token ("1a2b3c", "123")
        words.pop()
    if len(words) < 2 or any(not re.fullmatch(r"[^\W\d_]+", w) for w in words):
        return ""
    return " ".join(w.capitalize() for w in words)


def _seeded(company: Any, out: Collected, env: E.Env) -> None:
    """The owner's own list (services.company_import) can carry a LinkedIn profile and a designation per row.
    That is the owner's knowledge of who matters at the company, so it seeds a person: the title is the
    owner's designation, the profile link is read like any other (budgeted, current position needed). The
    name comes from the link only, so the person is held for a human to confirm it (flag
    ``name_from_profile_link``)."""
    from paralax.domain.normalize import normalize_linkedin

    seeded = skipped = 0
    for i, s in enumerate(company.sources or [], 1):
        if not isinstance(s, Mapping) or s.get("type") != "owner_import":
            continue
        link, title = str(s.get("linkedin") or "").strip(), str(s.get("designation") or "").strip()
        if not link and not title:
            continue
        name = name_from_profile_url(link) if link else ""
        if not name:
            skipped += 1  # a title or a link we cannot turn into a person: nothing is invented
            continue
        out.observations.append(
            E.Obs(
                id=f"seed{i}",
                name=name,
                title=title or None,
                sources=[
                    E.Src(sid=f"seed{i}-s1", type="linkedin_profile", url=normalize_linkedin(link) or link)
                ],
                seeded=True,
            )
        )
        seeded += 1
    if seeded or skipped:
        env.log("owner_list_seed", seeded=seeded, skipped=skipped, rules=["BM-016", "BM-012"])
        out.notes.append(
            f"owner list: {seeded} person(s) seeded, {skipped} row(s) without a usable profile link"
        )


def collect(
    ctx: Any, *, cc: Any, company: Any, campaign: Mapping[str, Any], inp: Mapping[str, Any], env: E.Env
) -> Collected:
    from paralax.domain.suppression import is_suppressed

    out = Collected()
    session = ctx.session
    _existing(session, company.id, cc.campaign_id, out)
    if str(inp.get("pass") or "map") != "linkedin":
        _seeded(company, out, env)
    for raw in inp.get("observations") or []:
        if isinstance(raw, Mapping):
            o = E.Obs.from_dict({**raw, "id": f"in:{raw.get('id') or len(out.observations) + 1}"})
            out.observations.append(o)
    if str(inp.get("pass") or "map") != "linkedin":
        _website(ctx, company, campaign, env, out)

    def suppressed(o: E.Obs) -> list[str]:
        hits: list[str] = []
        key = parse_name(o.name, name_ar=o.name_ar, d=env.d).key
        if key and identity_hash(company.id, key) in out.blocked_hashes:
            hits.append("suppressed:person:identity")
        if o.db_person_id:
            hits += is_suppressed(session, person_id=o.db_person_id)
        from paralax.domain.normalize import normalize_linkedin

        for s in o.sources:
            if s.type == "linkedin_profile" and s.url:
                if normalize_linkedin(s.url) in out.blocked_urls:
                    hits.append("suppressed:linkedin:erased")
                hits += is_suppressed(session, contact_values=[("linkedin", s.url)])
            if s.phone and s.type not in ("company_website", "marketplace_profile"):
                hits += is_suppressed(session, contact_values=[("phone", s.phone)])
            if s.email:
                hits += is_suppressed(session, contact_values=[("email", s.email)])
        return sorted(set(hits))

    out.suppressed = suppressed
    return out
