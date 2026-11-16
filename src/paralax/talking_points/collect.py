"""``talking_points.collect``: dated, cited talking points for one approved company and its named people.

Three sources, cheapest first:

1. **News search** (capability ``web_search``; Exa, or Brave): one query for the company and one per
   named person (``"<full name>" "<company>"``), inside the per-company and per-day query caps.
2. **The company's own news / blog / press page** (capability ``web_fetch``): the homepage's news links (or
   ``/news``, ``/blog``, ``/press`` when it links to none), parsed for dated posts (``website_news``).
3. **LinkedIn profile + recent posts** (capability ``linkedin_profile``, ONLY through the registry's
   ``BudgetedProfileReader``: 50 reads a day per account, Sales Navigator gap stated, approved targets only,
   ``notify`` off; decisions D1, G1, G2), only with the campaign's ``linkedin_profile_reading`` switch on.
   The read is cached on ``person.card["linkedin_read"]`` (minimised: 15-word post excerpts, no sensitive
   posts) so the Person Profiler reuses it instead of spending a second read.

Rules for every point (whatever the source):
- it needs a source URL AND a publication date, or it is not stored ("no point without URL + date");
- not future-dated; not older than ``store_max_age_days``;
- older than ``hook_max_age_days`` (90; G3/G5, PP-020, CW-005) = stale: stored as ``public_fact`` with
  ``extra.stale`` and lower confidence, never as a ``hook``;
- public professional information only: the Person Profiler's sensitive / personal lexicon drops it
  (PP-007, PP-024), and nothing about a person is attributed unless the source names them;
- a news result must name the company (or its domain) to count as about the company.

Stored as ``Finding`` rows (``method="talking_points"``, ``kind`` "hook" | "public_fact", ``source_url``,
``observed_at`` = the publication date, ``stale_after`` = publication + 90 days, ``company_id`` and, for a
person's point, ``person_id``; ``extra.source_type`` is a Person Profiler source type, so its live loader
reads them as sources). Idempotent per (company, person, URL). Events: ``talking_points.collected``
(company) every run; ``talking_points.none_found`` (company, and each named person without a usable
point) with the reasons, for the Copywriter's company-level fallback.

Adds and flushes; the caller commits.
"""

from __future__ import annotations

import copy
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event

METHOD = "talking_points"
METRIC_KEY = "talking_point"
ACTOR = "talking_points"
LINKEDIN_VIA = "linkedin_profile"  # extra.read_via on a LinkedIn post finding (the profiler reads the cache)
CACHE_KEY = "linkedin_read"
READING_AGENT = (
    "person_profiler"  # reads are made for the person card, inside the profiler's share of the cap
)
SN_GAP = (
    "recent posts and their dates for the person card's talking points are not in Sales Navigator data "
    "(PP-002)"
)
WAIT_REASONS = frozenset({"daily_read_cap_reached", "daily_activity_budget_reached", "cap_reached"})
FRESH_CONFIDENCE, STALE_PENALTY = 0.9, 0.15  # G5: stale lowers confidence
_LEGAL_SUFFIX = re.compile(
    r"\b(l\.?l\.?c|fz-?llc|fzco|fze|dmcc|est|establishment|trading|co|company|group|ltd|limited|inc|"
    r"plc|psc|pjsc|llp)\b\.?",
    re.I,
)
REASON_TEXT = {
    "not_configured": "not configured",
    "disabled": "switched off in talking-points config",
    "daily_query_cap_reached": "daily search cap reached",
    "no_results": "no news results",
    "no_dated_results": "results had no publication date",
    "not_about_company": "results did not name the company",
    "no_website": "no company website on file",
    "homepage_unreachable": "homepage could not be read",
    "robots_disallowed": "robots.txt does not allow it",
    "no_news_page": "no news / blog / press page found",
    "no_posts": "news page had no posts",
    "no_dated_posts": "news page posts had no dates",
    "linkedin_profile_reading_off": "LinkedIn profile reading is off for this campaign",
    "no_profile_urls": "no LinkedIn profile URL for the named people",
    "reader_not_budgeted": "LinkedIn reader is not the budgeted reader (refused)",
    "no_posts_found": "no posts on the profiles read",
    "error": "failed",
}


# ------------------------------------------------------------------------------------------- config


@lru_cache(maxsize=1)
def _base_config() -> dict[str, Any]:
    return yaml.safe_load((Path(__file__).with_name("config.yaml")).read_text(encoding="utf-8")) or {}


def _merge(a: dict[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, Mapping) and isinstance(out.get(k), dict) else v
    return out


def load_config(overrides: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return _merge(_base_config(), overrides or {})


# ------------------------------------------------------------------------------------------- points


@dataclass
class Point:
    source: str  # web_search | company_website | linkedin
    source_type: str  # a Person Profiler source type (sources.allowed_types)
    url: str
    published: date | None
    title: str
    summary: str = ""
    person_id: str | None = None
    post_kind: str = ""
    publisher: str = ""
    language: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Run:
    reasons: dict[str, str] = field(default_factory=dict)  # source -> reason code (or "ok")
    dropped: Counter = field(default_factory=Counter)
    points: list[Point] = field(default_factory=list)
    queries: int = 0
    fetches: int = 0
    linkedin_reads: int = 0
    linkedin_reused: int = 0
    person_reasons: dict[str, list[str]] = field(default_factory=dict)


def _clip(text: str, n: int) -> str:
    return " ".join((text or "").split()[:n])


def _core_name(name: str) -> str:
    core = _LEGAL_SUFFIX.sub(" ", name or "")
    return " ".join(re.sub(r"[^\w\s&'-]", " ", core).split()).lower()


def _mentions(text: str, needle: str) -> bool:
    n = " ".join((needle or "").lower().split())
    return bool(n) and n in " ".join((text or "").lower().split())


def _domain(url: str) -> str:
    from paralax.domain.normalize import normalize_domain

    return normalize_domain(url) or ""


# ------------------------------------------------------------------------------------------- sources


def _adapter(adapters: Mapping[str, Any] | None, capability: str, **kw: Any) -> Any:
    if adapters is not None and capability in adapters:
        return adapters[capability]
    from paralax.adapters.registry import get_adapter

    return get_adapter(capability, **kw)


def _queries_today(session: Session, now: datetime) -> int:
    from paralax.db.models import AdapterCall

    start = datetime.combine(now.astimezone(UTC).date(), time(0), tzinfo=UTC)
    return int(
        session.scalar(
            select(func.count(AdapterCall.id)).where(
                AdapterCall.capability == "web_search", AdapterCall.started_at >= start
            )
        )
        or 0
    )


def _news(
    session: Session, run: Run, co: Any, people: list[Any], cfg: dict[str, Any], kw: dict[str, Any]
) -> None:
    from paralax.adapters.impl._common import AdapterNotConfigured

    c = cfg.get("web_search") or {}
    if not c.get("enabled", True):
        run.reasons["web_search"] = "disabled"
        return
    try:
        searcher = _adapter(kw.pop("adapters"), "web_search", **kw)
    except AdapterNotConfigured:
        run.reasons["web_search"] = "not_configured"
        return
    now = kw["clock"].now()
    room = int(c.get("max_queries_per_day", 200)) - _queries_today(session, now)
    queries: list[tuple[str, Any]] = [(f'"{co.name}"', None)]
    if c.get("person_queries", True):
        for p in people[: int(c.get("max_people_per_company", 3))]:
            queries.append((f'"{p.full_name}" "{co.name}"', p))
    queries = queries[: max(0, min(int(c.get("max_queries_per_company", 4)), room))]
    if not queries:
        run.reasons["web_search"] = "daily_query_cap_reached"
        return
    domain = (co.normalized_domain or _domain(co.website or "")).lower()
    core = _core_name(co.name)
    got = undated = off_topic = 0
    for q, person in queries:
        results = searcher.search_news(
            q,
            country=str(co.country or ""),
            count=int(c.get("results_per_query", 10)),
            max_age_days=int(cfg.get("store_max_age_days", 365)),
        )
        run.queries += 1
        for r in results:
            got += 1
            blob = f"{r.title} {r.description}"
            on_site = bool(domain) and _domain(r.url) == domain
            if c.get("require_company_mention", True) and not (
                on_site or _mentions(blob, core) or _mentions(blob, co.name) or (domain and domain in r.url)
            ):
                off_topic += 1
                run.dropped["not_about_company"] += 1
                continue
            if r.published_at is None:
                undated += 1
            pid = person.id if person is not None and _mentions(blob, person.full_name) else None
            run.points.append(
                Point(
                    source="web_search",
                    source_type="company_website" if on_site else "press_trade_media",
                    url=r.url,
                    published=r.published_at.date() if r.published_at else None,
                    title=r.title,
                    summary=r.description,
                    person_id=pid,
                    publisher=r.publisher,
                    language=r.language,
                    extra={"query": q},
                )
            )
    if not got:
        run.reasons["web_search"] = "no_results"
    elif off_topic == got:
        run.reasons["web_search"] = "not_about_company"
    elif undated + off_topic == got:
        run.reasons["web_search"] = "no_dated_results"
    else:
        run.reasons["web_search"] = "ok"


def _website(run: Run, co: Any, people: list[Any], cfg: dict[str, Any], kw: dict[str, Any]) -> None:
    from paralax.adapters.capabilities.web_fetch import RobotsDisallowed
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.talking_points.website_news import news_links, parse_listing, post_date

    c = cfg.get("website") or {}
    if not c.get("enabled", True):
        run.reasons["website"] = "disabled"
        return
    home = (co.website or "").strip() or (f"https://{co.normalized_domain}/" if co.normalized_domain else "")
    if not home:
        run.reasons["website"] = "no_website"
        return
    if not home.startswith(("http://", "https://")):
        home = "https://" + home
    try:
        fetcher = _adapter(kw.pop("adapters"), "web_fetch", **kw)
    except AdapterNotConfigured:
        run.reasons["website"] = "not_configured"
        return
    budget = int(c.get("max_fetches_per_company", 4))

    def fetch(url: str) -> Any:
        run.fetches += 1
        try:
            return fetcher.fetch(url)
        except RobotsDisallowed:
            return "robots"

    page = fetch(home)
    if page == "robots":
        run.reasons["website"] = "robots_disallowed"
        return
    if page.status >= 400:
        run.reasons["website"] = "homepage_unreachable"
        return
    words = [str(w).lower() for w in c.get("link_words") or []]
    listings = news_links(page, words)
    guessed = not listings
    if guessed:
        base = page.final_url or page.url
        listings = [urljoin(base, p) for p in c.get("guess_paths") or []]
    posts = []
    found_page = False
    for url in listings:
        if run.fetches >= budget:
            break
        lp = fetch(url)
        if lp == "robots" or lp.status >= 400:
            continue
        found_page = True
        posts += parse_listing(lp)
    if not found_page:
        run.reasons["website"] = "no_news_page"
        return
    if not posts:
        run.reasons["website"] = "no_posts"
        return
    seen: set[str] = set()
    extra_fetches = int(c.get("max_post_fetches", 3))
    dated = 0
    for wp in posts:
        if wp.url in seen:
            continue
        seen.add(wp.url)
        published = wp.published
        if published is None and extra_fetches > 0:
            extra_fetches -= 1
            pp = fetch(wp.url)
            if pp != "robots" and pp.status < 400:
                published = post_date(pp)
        dated += published is not None
        blob = f"{wp.title} {wp.excerpt}"
        pid = next((p.id for p in people if _mentions(blob, p.full_name)), None)
        run.points.append(
            Point(
                source="company_website",
                source_type="company_website",
                url=wp.url,
                published=published,
                title=wp.title,
                summary=_clip(wp.excerpt, 25),
                person_id=pid,
                publisher=_domain(wp.url),
                extra={"listing_url": wp.listing_url, "guessed_path": guessed},
            )
        )
    run.reasons["website"] = "ok" if dated else "no_dated_posts"


def _minimised(profile: Mapping[str, Any], posts: list[dict[str, Any]]) -> dict[str, Any]:
    keep_pos = ("company", "title", "start", "company_id_match")
    return {
        "name": str(profile.get("name") or ""),
        "first_name": str(profile.get("first_name") or ""),
        "last_name": str(profile.get("last_name") or ""),
        "name_ar": str(profile.get("name_ar") or ""),
        "headline": _clip(str(profile.get("headline") or ""), 25),
        "provider_id": str(profile.get("provider_id") or ""),
        "current_positions": [
            {k: w.get(k) for k in keep_pos if w.get(k) not in (None, "")}
            for w in (profile.get("current_positions") or [])[:3]
            if isinstance(w, Mapping)
        ],
        "work_experience": [
            {k: w.get(k) for k in ("company", "title", "start", "current") if w.get(k) not in (None, "")}
            for w in (profile.get("work_experience") or [])[:6]
            if isinstance(w, Mapping)
        ],
        "posts": posts,
    }


def _has_content(profile: Mapping[str, Any]) -> bool:
    return any(
        profile.get(k)
        for k in ("name", "first_name", "headline", "current_positions", "work_experience", "posts")
    )


def _linkedin(
    session: Session,
    run: Run,
    co: Any,
    camp: Any,
    people: list[tuple[Any, Any]],
    cfg: dict[str, Any],
    kw: dict[str, Any],
) -> None:
    from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
    from paralax.adapters.impl._common import AdapterNotConfigured
    from paralax.agents.person_profiler.rules import as_date, classify_content, kb_defaults
    from paralax.orchestrator.linkedin_budget import ProfileReadRefused
    from paralax.services.campaign_options import option

    c = cfg.get("linkedin") or {}
    if not c.get("enabled", True):
        run.reasons["linkedin"] = "disabled"
        return
    if not option(camp, "linkedin_profile_reading"):
        run.reasons["linkedin"] = "linkedin_profile_reading_off"
        return
    # Each read takes one of the account's 50 daily lookups and only so many people are read per company,
    # so the people with the fewest dated points so far (web search, website) are read first; wave order
    # breaks ties.
    dated = Counter(pt.person_id for pt in run.points if pt.person_id and pt.published is not None)
    ranked = sorted(
        enumerate([(p, lead) for p, lead in people if p.profile_url]),
        key=lambda item: (dated.get(item[1][0].id, 0), item[0]),
    )
    with_url = [pair for _, pair in ranked][: int(c.get("max_people_per_company", 3))]
    if not with_url:
        run.reasons["linkedin"] = "no_profile_urls"
        return
    now = kw["clock"].now()
    reuse = timedelta(days=int(c.get("reuse_days", 14)))
    reader: Any = None
    any_posts = False
    d = kb_defaults()
    for person, lead in with_url:
        cache = dict((person.card or {}).get(CACHE_KEY) or {})
        read_at = _parse_dt(cache.get("read_at"))
        if read_at is not None and now - read_at <= reuse and cache.get("profile"):
            run.linkedin_reused += 1
            posts = list((cache.get("profile") or {}).get("posts") or [])
            via = str(cache.get("via") or "unipile")
        else:
            if reader is None:
                try:
                    reader = _adapter(
                        kw.get("adapters"),
                        "linkedin_profile",
                        **{k: v for k, v in kw.items() if k != "adapters"},
                    )
                except AdapterNotConfigured as exc:
                    run.reasons["linkedin"] = "not_configured"
                    run.person_reasons.setdefault(person.id, []).append(f"linkedin: {str(exc)[:120]}")
                    return
                if not isinstance(reader, BudgetedProfileReader):
                    run.reasons["linkedin"] = "reader_not_budgeted"
                    return
            try:
                profile = reader.read_profile(
                    person.profile_url,
                    agent=READING_AGENT,
                    lead_id=lead.id,
                    sn_gap=SN_GAP,
                    job_id=kw.get("job_id"),
                )
            except ProfileReadRefused as exc:
                run.person_reasons.setdefault(person.id, []).append(f"linkedin: {exc.reason}")
                if exc.reason in WAIT_REASONS:
                    run.reasons["linkedin"] = exc.reason
                    return  # the cap is used up: wait for tomorrow, never another reader (D1)
                continue
            except Exception as exc:  # noqa: BLE001 - a failed read is recorded; the other sources stand
                run.person_reasons.setdefault(person.id, []).append(f"linkedin: error {type(exc).__name__}")
                continue
            run.linkedin_reads += 1
            via = reader.implementation
            profile = dict(profile or {})
            mask = [co.name, person.full_name]
            posts = []
            for p in profile.get("posts") or []:
                if not isinstance(p, Mapping):
                    continue
                text = str(p.get("text") or p.get("excerpt") or "")
                if classify_content(text, d, mask_names=mask)[0]:
                    run.dropped["sensitive_or_personal"] += 1
                    continue  # never cached, never stored (PP-006, PP-007)
                day = as_date(p.get("date"))
                posts.append(
                    {
                        "url": str(p.get("url") or ""),
                        "date": day.isoformat() if day else None,
                        "kind": str(p.get("kind") or "authored"),
                        "text": _clip(text, 15),
                    }
                )
            if _has_content(profile):
                person.card = {
                    **(person.card or {}),
                    CACHE_KEY: {
                        "read_at": now.isoformat(),
                        "via": via,
                        "account_read": True,
                        "profile": _minimised(profile, posts),
                    },
                }
        for p in posts:
            any_posts = True
            day = as_date(p.get("date"))
            kind = str(p.get("kind") or "authored")
            run.points.append(
                Point(
                    source="linkedin",
                    source_type="own_public_comment" if kind == "comment" else "own_professional_post",
                    url=str(p.get("url") or ""),
                    published=day,
                    title=str(p.get("text") or ""),
                    person_id=person.id,
                    post_kind=kind,
                    publisher="linkedin.com",
                    extra={"read_via": LINKEDIN_VIA, "via": via},
                )
            )
    run.reasons.setdefault("linkedin", "ok" if any_posts else "no_posts_found")


def _parse_dt(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ------------------------------------------------------------------------------------------- storing


def _store(
    session: Session,
    run: Run,
    cc: Any,
    co: Any,
    names: dict[str, str],
    cfg: dict[str, Any],
    now: datetime,
    job_id: str | None,
) -> dict[str, Any]:
    from paralax.agents.person_profiler.rules import classify_content, kb_defaults
    from paralax.db.models import Finding

    hook_days = int(cfg.get("hook_max_age_days", 90))
    store_days = int(cfg.get("store_max_age_days", 365))
    d = kb_defaults()
    today = now.date()
    keep: dict[tuple[str, str | None], Point] = {}
    for p in run.points:
        url = (p.url or "").strip()
        if not url.startswith(("http://", "https://")):
            run.dropped["no_url"] += 1
            continue
        if p.published is None:
            run.dropped["undated"] += 1
            continue
        age = (today - p.published).days
        if age < 0:
            run.dropped["future_dated"] += 1
            continue
        if age > store_days:
            run.dropped["too_old"] += 1
            continue
        text = f"{p.title} {p.summary}"
        mask = [co.name] + ([names[p.person_id]] if p.person_id in names else [])
        if p.source != "linkedin" and classify_content(text, d, mask_names=mask)[0]:
            run.dropped["sensitive_or_personal"] += 1
            continue
        if not p.title.strip():
            run.dropped["no_text"] += 1
            continue
        key = (url, p.person_id)
        if key in keep:
            continue
        if p.person_id and (url, None) in keep:
            del keep[(url, None)]  # the same item about the person beats the company-level copy
        if not p.person_id and any(k[0] == url for k in keep):
            continue
        keep[key] = p
    ordered = sorted(keep.values(), key=lambda p: p.published, reverse=True)
    per_person: Counter = Counter()
    company_n = 0
    chosen: list[Point] = []
    for p in ordered:
        if company_n >= int(cfg.get("max_points_per_company", 12)):
            run.dropped["over_company_cap"] += 1
            continue
        if p.person_id and per_person[p.person_id] >= int(cfg.get("max_points_per_person", 5)):
            run.dropped["over_person_cap"] += 1
            continue
        per_person[p.person_id] += 1
        company_n += 1
        chosen.append(p)

    stored, hooks, stale = [], 0, 0
    for p in chosen:
        assert p.published is not None
        age = (today - p.published).days
        is_stale = age > hook_days
        published = datetime.combine(p.published, time(0), tzinfo=UTC)
        extra = {
            "source_type": p.source_type,
            "source": p.source,
            "published_at": p.published.isoformat(),
            "collected_at": now.isoformat(),
            "age_days": age,
            "stale": is_stale,
            "summary": _clip(p.summary, 25),
            "publisher": p.publisher,
            "language": p.language,
            "campaign_company_id": cc.id,
            **({"post_kind": p.post_kind} if p.post_kind else {}),
            **p.extra,
        }
        row = session.scalars(
            select(Finding).where(
                Finding.company_id == co.id,
                Finding.method == METHOD,
                Finding.source_url == p.url[:1000],
                Finding.person_id.is_(None) if p.person_id is None else Finding.person_id == p.person_id,
            )
        ).first()
        if row is None:
            row = Finding(
                campaign_id=cc.campaign_id,
                company_id=co.id,
                person_id=p.person_id,
                method=METHOD,
                metric_key=METRIC_KEY,
                source_url=p.url[:1000],
                captured_by=f"{ACTOR}:{job_id}" if job_id else ACTOR,
                kind="hook",
                observed_at=published,
                text="",
            )
            session.add(row)
        row.kind = "public_fact" if is_stale else "hook"
        row.text = _clip(p.title, 25)
        row.observed_at = published
        row.stale_after = published + timedelta(days=hook_days)
        row.confidence = round(FRESH_CONFIDENCE - (STALE_PENALTY if is_stale else 0.0), 2)
        row.extra = extra
        stale += is_stale
        hooks += not is_stale
        stored.append(p)
    session.flush()
    return {"stored": len(stored), "hooks": hooks, "stale": stale, "points": stored}


# ------------------------------------------------------------------------------------------- entry


def _people(session: Session, cc: Any) -> list[tuple[Any, Any]]:
    from paralax.db.models import Lead, Person
    from paralax.domain.suppression import is_suppressed

    out = []
    for lead in session.scalars(
        select(Lead).where(Lead.campaign_company_id == cc.id).order_by(Lead.wave, Lead.created_at, Lead.id)
    ):
        p = session.get(Person, lead.person_id)
        if p is None or p.is_company_contact or p.erased_at is not None or not p.full_name.strip():
            continue
        if lead.state == "do_not_contact" or is_suppressed(session, person_id=p.id):
            continue
        out.append((p, lead))
    return out


def _recent_run(session: Session, company_id: str, campaign_id: str, since: datetime) -> bool:
    from paralax.db.models import Event

    return (
        session.scalars(
            select(Event.id).where(
                Event.entity_type == "company",
                Event.entity_id == company_id,
                Event.campaign_id == campaign_id,
                Event.type == "talking_points.collected",
                Event.occurred_at >= since,
            )
        ).first()
        is not None
    )


def _summary(reasons: Mapping[str, str], dropped: Mapping[str, int], stale: int, hook_days: int) -> str:
    parts = [
        f"{src.replace('_', ' ')}: {REASON_TEXT.get(code, code.replace('_', ' '))}"
        for src, code in reasons.items()
        if code != "ok"
    ]
    if stale:
        parts.append(f"{stale} point(s) older than {hook_days} days (stale, not used as hooks)")
    for k in ("undated", "no_url", "sensitive_or_personal", "not_about_company"):
        if dropped.get(k):
            parts.append(f"{dropped[k]} item(s) dropped: {k.replace('_', ' ')}")
    return "; ".join(parts) or "sources answered but held no dated point"


def collect_talking_points(
    session: Session,
    campaign_company_id: str,
    *,
    clock: Clock,
    job_id: str | None = None,
    adapters: Mapping[str, Any] | None = None,
    config: Mapping[str, Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Collect and store talking points for one company on the APPROVED target list. Returns a summary
    (``stored``, ``hooks``, ``stale``, ``reasons`` per source, ``dropped`` counts, ``none_found``...)."""
    from paralax.db.models import Campaign, CampaignCompany, Company
    from paralax.domain.suppression import is_suppressed

    cfg = load_config(config)
    cc = session.get(CampaignCompany, campaign_company_id)
    if cc is None:
        return {"skipped": "unknown_campaign_company"}
    co = session.get_one(Company, cc.company_id)
    camp = session.get_one(Campaign, cc.campaign_id)
    now = clock.now()
    base = {"campaign_company_id": cc.id, "company_id": co.id}
    if not cc.in_approved_target_list:
        return {**base, "skipped": "not_on_approved_target_list"}
    if is_suppressed(session, company_id=co.id):
        return {**base, "skipped": "company_suppressed"}
    if not force and _recent_run(
        session, co.id, cc.campaign_id, now - timedelta(days=int(cfg["refresh_days"]))
    ):
        return {**base, "skipped": "collected_recently"}

    people = _people(session, cc)
    run = Run()
    kw = {"session": session, "campaign_id": cc.campaign_id, "clock": clock, "job_id": job_id}
    for name, fn in (
        (
            "web_search",
            lambda: _news(session, run, co, [p for p, _ in people], cfg, {**kw, "adapters": adapters}),
        ),
        ("website", lambda: _website(run, co, [p for p, _ in people], cfg, {**kw, "adapters": adapters})),
        ("linkedin", lambda: _linkedin(session, run, co, camp, people, cfg, {**kw, "adapters": adapters})),
    ):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - one failed source never loses the others' points
            run.reasons[name] = "error"
            run.dropped[f"{name}_error:{type(exc).__name__}"] += 1

    names = {p.id: p.full_name for p, _ in people}
    res = _store(session, run, cc, co, names, cfg, now, job_id)
    hook_days = int(cfg.get("hook_max_age_days", 90))
    usable_people = {
        p.person_id for p in res["points"] if p.person_id and (now.date() - p.published).days <= hook_days
    }
    company_hooks = sum(1 for p in res["points"] if (now.date() - p.published).days <= hook_days)
    dropped = dict(run.dropped)
    payload = {
        "campaign_company_id": cc.id,
        "stored": res["stored"],
        "hooks": res["hooks"],
        "stale": res["stale"],
        "reasons": dict(run.reasons),
        "dropped": dropped,
        "queries": run.queries,
        "fetches": run.fetches,
        "linkedin_reads": run.linkedin_reads,
        "linkedin_reused": run.linkedin_reused,
        "people": len(people),
        "people_with_points": sorted(usable_people),
        "hook_max_age_days": hook_days,
    }
    record_event(
        session,
        entity_type="company",
        entity_id=co.id,
        type="talking_points.collected",
        actor_type="system",
        actor_id=ACTOR,
        campaign_id=cc.campaign_id,
        payload=payload,
        job_id=job_id,
        clock=clock,
    )
    summary = _summary(run.reasons, dropped, res["stale"], hook_days)
    if not company_hooks:
        record_event(
            session,
            entity_type="company",
            entity_id=co.id,
            type="talking_points.none_found",
            actor_type="system",
            actor_id=ACTOR,
            campaign_id=cc.campaign_id,
            payload={
                "campaign_company_id": cc.id,
                "reasons": dict(run.reasons),
                "dropped": dropped,
                "stale": res["stale"],
                "summary": summary,
            },
            job_id=job_id,
            clock=clock,
        )
    for p, lead in people:
        if p.id in usable_people:
            continue
        record_event(
            session,
            entity_type="person",
            entity_id=p.id,
            type="talking_points.none_found",
            actor_type="system",
            actor_id=ACTOR,
            campaign_id=cc.campaign_id,
            payload={
                "campaign_company_id": cc.id,
                "lead_id": lead.id,
                "company_points": company_hooks,
                "reasons": dict(run.reasons),
                "person_reasons": run.person_reasons.get(p.id, []),
                "summary": (f"no dated point about this person in the last {hook_days} days; " + summary),
            },
            job_id=job_id,
            clock=clock,
        )
    session.flush()
    return {**payload, "none_found": not company_hooks, "summary": summary}


def collect_talking_points_safely(
    session: Session, campaign_company_id: str, *, clock: Clock, job_id: str | None = None, **kw: Any
) -> dict[str, Any]:
    """``collect_talking_points`` for a pipeline step: never raises (a failure is recorded as a
    ``talking_points.failed`` event and the step carries on with whatever the profiler can find)."""
    try:
        return collect_talking_points(session, campaign_company_id, clock=clock, job_id=job_id, **kw)
    except Exception as exc:  # noqa: BLE001
        from paralax.db.models import CampaignCompany

        cc = session.get(CampaignCompany, campaign_company_id)
        record_event(
            session,
            entity_type="company",
            entity_id=cc.company_id if cc else campaign_company_id,
            type="talking_points.failed",
            actor_type="system",
            actor_id=ACTOR,
            campaign_id=cc.campaign_id if cc else None,
            payload={
                "campaign_company_id": campaign_company_id,
                "error": type(exc).__name__,
                "detail": str(exc)[:300],
            },
            job_id=job_id,
            clock=clock,
        )
        return {"campaign_company_id": campaign_company_id, "failed": type(exc).__name__}


def collect_for_campaign(
    session: Session, campaign_id: str, *, clock: Clock, job_id: str | None = None, **kw: Any
) -> dict[str, Any]:
    """Every approved company of the campaign (``_approved`` order); one failure never stops the others."""
    from paralax.db.models import CampaignCompany

    ccs = session.scalars(
        select(CampaignCompany)
        .where(CampaignCompany.campaign_id == campaign_id, CampaignCompany.in_approved_target_list.is_(True))
        .order_by(CampaignCompany.id)
    )
    return {
        cc.id: collect_talking_points_safely(session, cc.id, clock=clock, job_id=job_id, **kw) for cc in ccs
    }
