"""Pluggable signal sources for the Qualifier's live path.

Each source turns something public into signals in the test-set schema (``id``, ``signal_type``, ``value``,
``source_url``, ``published_at``, ``observed_at``, ``excerpt``, ``match_key`` ...) and/or pages for the LLM
extraction step. Week 1 sources:

- ``supplied``: signals handed in with the job (``input.signals``), e.g. by another agent or a human.
- ``company_record``: the Market Mapper's size signals on the company row (branches, Places rating count).
- ``company_website``: the company's own site (home, careers/jobs, about/branches pages), read-only through
the
  ``web_fetch`` adapter; plus one deterministic observation of its enquiry paths (WhatsApp link, live chat,
  online booking, contact form).
- ``job_post_urls``: job-post URLs supplied with the job (``input.job_post_urls``), fetched one by one.
- ``job_boards``: NOT AVAILABLE in week 1 (no job-board adapter). Registered so it shows in the run log; a
  LinkedIn/Bayt/Indeed adapter plugs in by replacing it with ``register_signal_source``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from paralax.domain.normalize import normalize_domain

CAREERS_WORDS = (
    "career",
    "jobs",
    "job-",
    "vacanc",
    "join-us",
    "join us",
    "hiring",
    "work-with-us",
    "وظائف",
    "انضم",
)
ABOUT_WORDS = ("about", "branch", "location", "our-team", "team", "showroom", "stores", "من نحن", "فروع")
MM_KIND_TO_SIGNAL = {
    "branches": "branch_count",
    "listings": "listings_count",
    "places_user_rating_count": "review_count",
    "agents_listed": "agents_listed",
    "practitioners_listed": "practitioners_listed",
    "stores": "store_count",
    "headcount": "headcount",
}


@dataclass
class SourceEnv:
    company: dict[str, Any]
    inp: Mapping[str, Any]
    today: date
    now_iso: str
    adapters: Mapping[str, Any]
    run_log: list[dict[str, Any]]
    languages: tuple[str, ...]


@dataclass
class SourceResult:
    signals: list[dict[str, Any]] = field(default_factory=list)
    pages: list[dict[str, Any]] = field(default_factory=list)  # {"kind", "url", "text", "page"}
    notes: list[str] = field(default_factory=list)


class SignalSource(Protocol):
    name: str

    def collect(self, env: SourceEnv) -> SourceResult: ...


def _fetcher(env: SourceEnv) -> Any | None:
    try:
        return env.adapters["web_fetch"]
    except Exception as exc:  # noqa: BLE001 - optional tool
        env.run_log.append({"capability": "web_fetch", "action": "unavailable", "error": str(exc)[:200]})
        return None


def _fetch(env: SourceEnv, fetcher: Any, url: str) -> Any | None:
    from paralax.adapters.capabilities.web_fetch import RobotsDisallowed

    try:
        page = fetcher.fetch(url)
    except RobotsDisallowed:
        env.run_log.append({"capability": "web_fetch", "action": "robots_disallowed", "url": url})
        return None
    except Exception as exc:  # noqa: BLE001 - one bad page never fails the run
        env.run_log.append(
            {
                "capability": "web_fetch",
                "action": "error",
                "url": url,
                "error": f"{type(exc).__name__}: {exc}"[:200],
            }
        )
        return None
    env.run_log.append({"capability": "web_fetch", "action": "fetch", "url": url, "status": page.status})
    return page if page.status < 400 else None


class SuppliedSignals:
    name = "supplied"

    def collect(self, env: SourceEnv) -> SourceResult:
        sigs = [dict(s) for s in env.inp.get("signals") or [] if isinstance(s, Mapping)]
        return SourceResult(signals=sigs, notes=[f"{len(sigs)} supplied"])


class CompanyRecord:
    name = "company_record"

    def collect(self, env: SourceEnv) -> SourceResult:
        out = SourceResult()
        raw = (env.company.get("size_signals") or {}).get("signals") or []
        for i, s in enumerate(raw, 1):
            st = MM_KIND_TO_SIGNAL.get(str(s.get("kind")))
            if not st or s.get("value") is None:
                continue
            sig = {
                "id": f"R{i}",
                "signal_type": st,
                "value": s.get("value"),
                "source_url": s.get("source_url") or None,
                "observed_at": s.get("observed_at") or env.now_iso,
                "match_key": "Market Mapper row (place id / own domain)",
                "excerpt": f"{s.get('kind')}: {s.get('value')}",
            }
            if st == "review_count":
                sig["via"] = "places_api_userRatingCount"
            out.signals.append(sig)
        out.notes.append(f"{len(out.signals)} from the mapped row")
        return out


class CompanyWebsite:
    name = "company_website"

    def collect(self, env: SourceEnv) -> SourceResult:
        from paralax.adapters.capabilities.web_fetch import extract_contacts, extract_links

        out = SourceResult()
        site = env.company.get("website")
        if not site:
            out.notes.append("no own website")
            return out
        fetcher = _fetcher(env)
        if fetcher is None:
            out.notes.append("web_fetch unavailable")
            return out
        home = _fetch(env, fetcher, site)
        if home is None:
            out.notes.append("home page not readable")
            return out
        out.pages.append({"kind": "home", "url": home.final_url or site, "text": home.text})
        env.run_log.append(
            {
                "capability": "web_fetch",
                "action": "search",
                "what": "careers_links",
                "languages": list(env.languages),
            }
        )
        careers = about = None
        for link in extract_links(home):
            low = f"{link.url} {link.text}".casefold()
            if not link.internal:
                continue
            if careers is None and any(w in low for w in CAREERS_WORDS):
                careers = link.url
            elif about is None and any(w in low for w in ABOUT_WORDS):
                about = link.url
        for kind, url in (("careers", careers), ("about", about)):
            if url:
                p = _fetch(env, fetcher, url)
                if p is not None:
                    out.pages.append({"kind": kind, "url": p.final_url or url, "text": p.text})
        c = extract_contacts(home)
        paths = [
            f"WhatsApp link: {'yes' if c.whatsapp else 'no'}",
            f"live chat: {', '.join(c.live_chat) if c.live_chat else 'none'}",
            f"online booking: {', '.join(c.booking_providers) or ('yes' if c.has_booking else 'no')}",
            f"contact form: {'yes' if c.has_contact_form else 'no'}",
        ]
        out.signals.append(
            {
                "id": "W1",
                "signal_type": "website_observation",
                "source_url": home.final_url or site,
                "observed_at": home.fetched_at.isoformat(),
                "excerpt": "enquiry paths on the home page: " + "; ".join(paths),
                "match_key": f"own website: {normalize_domain(site)}",
            }
        )
        if not careers:
            out.notes.append("no careers page linked")
        return out


class JobPostUrls:
    name = "job_post_urls"

    def collect(self, env: SourceEnv) -> SourceResult:
        out = SourceResult()
        urls = [str(u) for u in env.inp.get("job_post_urls") or [] if u]
        if not urls:
            return out
        fetcher = _fetcher(env)
        if fetcher is None:
            out.notes.append("web_fetch unavailable")
            return out
        for u in urls:
            p = _fetch(env, fetcher, u)
            if p is not None:
                out.pages.append({"kind": "job_post", "url": p.final_url or u, "text": p.text})
        out.notes.append(f"{len(out.pages)} of {len(urls)} job-post pages read")
        return out


class JobBoards:
    """Placeholder until a job-board adapter exists (LinkedIn Jobs, Bayt, Indeed; English and Arabic)."""

    name = "job_boards"
    available = False

    def collect(self, env: SourceEnv) -> SourceResult:
        env.run_log.append(
            {
                "capability": "job_boards",
                "action": "unavailable",
                "note": "no job-board adapter in week 1; only the company's own careers page and supplied "
                "job-post URLs are read",
            }
        )
        return SourceResult(notes=["not available (week 1)"])


_SOURCES: list[SignalSource] = [
    SuppliedSignals(),
    CompanyRecord(),
    CompanyWebsite(),
    JobPostUrls(),
    JobBoards(),
]


def signal_sources() -> list[SignalSource]:
    return list(_SOURCES)


def register_signal_source(source: SignalSource, *, replace: str | None = None) -> None:
    """Add a source (or replace the one named ``replace``, e.g. ``job_boards`` once its adapter exists)."""
    name = replace or source.name
    for i, s in enumerate(_SOURCES):
        if s.name == name:
            _SOURCES[i] = source
            return
    _SOURCES.append(source)
