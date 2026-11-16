"""The Buyer Mapper engine: observations of people at one company -> the per-company map (playbook output
schema). Deterministic; every number comes from ``defaults.yaml``. Used by the eval (test-set shapes) and the
live path alike.

Per observation, in this order (the first that applies decides an exclusion):
1. do-not-contact / erased (BM-035, locked): never read, never re-added;
2. sources: forbidden types are dropped, a person known only from them is ``source_forbidden`` (BM-016);
3. LinkedIn profiles that still need reading go through the reader only when the campaign switch is on
   (Unipile first, Apify only when Unipile can't get the profile; a used-up cap means wait) (BM-015/016);
4. merge observations of one human (shared profile URL or contact detail, or the same name key at the target)
   (BM-023/024);
5. currency (BM-022), the target company (BM-021: another current employer and nothing tying the person to the
   target = ``wrong_company``; a generic company name needs a strong key), identity points and level
   (BM-027/028/029, BM-018 cap);
6. the role from the title (BM-004 to BM-010, BM-030), then at least one company match key (BM-021).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from paralax.agents.buyer_mapper import roles as R
from paralax.agents.buyer_mapper.names import (
    NameInfo,
    dnc_keys,
    fold,
    is_common,
    names_a_person,
    parse_name,
    shares_family_name,
)
from paralax.domain.normalize import normalize_domain, normalize_linkedin, normalize_phone

AGENT = "buyer_mapper"
LINKEDIN = "linkedin_profile"
PREVIEW = "search_engine_preview"  # owner decision G2 (domain.contacts.LINKEDIN_SEARCH_PREVIEW)
SN_GAP = "current position and company link are needed to confirm identity at the target (BM-016)"
SOURCE_RANK = {  # BM-017 strength order, for the profile link when there is no LinkedIn (BM-033)
    "official_register": 0,
    "company_website": 1,
    "company_press_release": 1,
    LINKEDIN: 2,
    "independent_press": 3,
    "marketplace_profile": 4,
    "google_review_reply_signed": 5,
}
PERSON_KEYS = (  # the output schema per person (BM-034: nothing else)
    "person_id",
    "full_name",
    "name_ar",
    "name_key",
    "honorific",
    "title",
    "company_id",
    "company_match_keys",
    "profile_url",
    "buying_role",
    "also_roles",
    "wave",
    "relevance",
    "identity_confidence",
    "role_confidence",
    "how_judged",
    "mobilizer_signals",
    "sources",
    "flags",
    "decision",
    "version",
)
EXCLUSION_REASONS = (
    "not_current",
    "wrong_company",
    "generic_name_no_second_signal",
    "irrelevant_role",
    "individual_contributor",
    "dnc_or_erased",
    "below_threshold",
    "surname_only",
    "source_forbidden",
)
SENIOR_FALLBACK_NOTE = "BM-009 exception (owner decision 10 Nov 2026)"
FN_PHRASE = {
    "sales": "how fast enquiries and leads are answered",
    "front_desk": "how patient bookings and front-desk enquiries are handled",
    "finance": "the bookkeeping and the monthly accounts",
}


def as_date(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    try:
        if len(s) == 7:  # YYYY-MM
            return date.fromisoformat(s + "-01")
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def iso(v: Any) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime | date):
        return v.isoformat()
    return str(v)


def months_between(a: date, b: date) -> float:
    return (b - a).days / 30.4375


# --------------------------------------------------------------------------------------------- data


@dataclass
class Src:
    sid: str
    type: str
    url: str = ""
    observed_at: str | None = None
    published_at: str | None = None
    company_link: bool | None = None
    current: bool | None = None
    company: str = ""
    started: str | None = None
    ended: str | None = None
    location: str = ""
    phone: str = ""
    email: str = ""
    copy_of: str | None = None
    signed_name: str = ""
    visibility: str = ""
    via: str = ""
    excerpt: str = ""
    read: bool = False  # filled by a reader in this run

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], sid: str) -> Src:
        return cls(
            sid=str(raw.get("sid") or sid),
            type=str(raw.get("type") or ""),
            url=str(raw.get("url") or ""),
            observed_at=iso(raw.get("observed_at")),
            published_at=iso(raw.get("published_at")),
            company_link=raw.get("company_link") if isinstance(raw.get("company_link"), bool) else None,
            current=raw.get("current") if isinstance(raw.get("current"), bool) else None,
            company=str(raw.get("company") or ""),
            started=iso(raw.get("started")),
            ended=iso(raw.get("ended")),
            location=str(raw.get("location") or ""),
            phone=str(raw.get("phone") or ""),
            email=str(raw.get("email") or ""),
            copy_of=str(raw["copy_of"]) if raw.get("copy_of") else None,
            signed_name=str(raw.get("signed_name") or ""),
            visibility=str(raw.get("visibility") or ""),
            via=str(raw.get("via") or ""),
            excerpt=str(raw.get("excerpt") or ""),
        )

    def needs_read(self) -> bool:
        """A LinkedIn profile whose current position is not known yet (not read in this or an earlier run)."""
        if self.type != LINKEDIN or self.via == PREVIEW:
            return False
        return self.company_link is None and self.current is None and not self.company and not self.read

    def as_out(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "sid": self.sid,
            "type": self.type,
            "url": self.url,
            "observed_at": self.observed_at,
        }
        if self.published_at:
            out["published_at"] = self.published_at
        if self.copy_of:
            out["copy_of"] = self.copy_of
        shows = self.shows()
        if shows:
            out["shows"] = shows  # BM-022: what this source actually showed, in plain words
        if self.via:
            out["via"] = self.via  # how it was read (e.g. a profile preview vs a full read)
        return out

    def shows(self) -> str:
        """One plain sentence on what this source showed (only what its fields say; nothing assumed)."""
        bits: list[str] = []
        if self.type == LINKEDIN:
            if self.current is True:
                bits.append("a current position")
            elif self.current is False:
                bits.append("a past position")
            if self.company:
                bits.append(f"at {self.company}")
            if self.company_link is True:
                bits.append("tied to this company")
            elif self.company_link is False:
                bits.append("not tied to this company")
            if self.started:
                bits.append(f"since {self.started}")
            if self.ended:
                bits.append(f"until {self.ended}")
            if self.visibility:
                bits.append(f"profile visibility {self.visibility}")
        if self.signed_name:
            bits.append(f"signed by {self.signed_name}")
        if self.email or self.phone:
            bits.append("a published contact detail")
        if self.excerpt:
            bits.append(f"excerpt: {self.excerpt[:160]}")
        return ", ".join(bits)


@dataclass
class Obs:
    id: str
    name: str
    title: str | None
    sources: list[Src]
    name_ar: str = ""
    erased_at: str | None = None
    db_person_id: str | None = None
    lead_id: str | None = None
    mobilizer_signals: list[dict[str, Any]] = field(default_factory=list)
    escalation_cleared: bool = False
    # seeded from the owner's own list: the name was read off a profile link, not written by anyone, so a
    # human confirms it before the person is handed over
    seeded: bool = False

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Obs:
        oid = str(raw.get("id") or "")
        srcs = [
            Src.from_dict(s, f"{oid}-s{i}")
            for i, s in enumerate(raw.get("sources") or [], 1)
            if isinstance(s, Mapping)
        ]
        return cls(
            id=oid,
            name=str(raw.get("name") or ""),
            title=(str(raw["title"]) if raw.get("title") not in (None, "") else None),
            sources=srcs,
            name_ar=str(raw.get("name_ar") or ""),
            erased_at=iso(raw.get("erased_at")),
            db_person_id=raw.get("db_person_id"),
            lead_id=raw.get("lead_id"),
            mobilizer_signals=[dict(x) for x in raw.get("mobilizer_signals") or [] if isinstance(x, Mapping)],
            escalation_cleared=bool(raw.get("escalation_cleared")),
        )


@dataclass
class CompanyIn:
    id: str
    name: str
    website: str = ""
    phones: list[str] = field(default_factory=list)
    emirate: str = ""
    area: str = ""
    priority: int | None = None
    group: str = ""
    buying_unit: str = ""

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> CompanyIn:
        pr = raw.get("priority")
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            website=str(raw.get("website") or ""),
            phones=[str(p) for p in raw.get("phones") or []],
            emirate=str(raw.get("emirate") or ""),
            area=str(raw.get("area") or ""),
            priority=int(pr) if isinstance(pr, int | float | str) and str(pr).isdigit() else None,
            group=str(raw.get("group") or ""),
            buying_unit=str(raw.get("buying_unit") or ""),
        )

    @property
    def domain(self) -> str:
        return normalize_domain(self.website) if self.website else ""

    def as_map(self) -> dict[str, Any]:
        return {"group": self.group, "buying_unit": self.buying_unit, "name": self.name}


Reader = Callable[[Obs, Src], tuple[str, Any]]  # -> (call name, result | Exception)


@dataclass
class Env:
    """Run context. ``readers`` is the ordered LinkedIn reader chain [(name, fn)], empty when the switch is
    off or nothing is bound; ``li_block`` says why there is none (logged)."""

    today: date
    d: Any
    linkedin_switch: bool = True
    readers: list[tuple[str, Callable[[Obs, Src], Mapping[str, Any]]]] = field(default_factory=list)
    li_block: str = ""
    dnc_names: list[str] = field(default_factory=list)
    dnc_name_keys: set[str] = field(default_factory=set)
    is_suppressed: Callable[[Obs], list[str]] | None = None
    # live: a read needs the person's lead (approved target, will be messaged); None = may read now
    read_block: Callable[[Obs], str | None] | None = None
    read_later: list[str] = field(default_factory=list)  # people whose profile is read in a follow-up pass
    run_log: list[dict[str, Any]] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def log(self, action: str, **kw: Any) -> None:
        self.run_log.append({"action": action, **kw})


class ReadDeferred(Exception):
    """The reader refused because of the cap or the daily budget: wait, never fall back to Apify."""


class ReadRefused(Exception):
    """Any other refusal (switch off, lead not reachable, not approved): no read, no fallback."""


# --------------------------------------------------------------------------------------------- helpers


def _host(url: str) -> str:
    try:
        h = (urlsplit(url if "://" in url else "http://" + url).hostname or "").lower()
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def _is_linkedin_url(url: str) -> bool:
    return _host(url).endswith("linkedin.com")


def _company_names(company: CompanyIn) -> list[str]:
    return [n for n in {fold(company.name), fold(company.group)} if n]


_LEGAL = {
    "llc",
    "l l c",
    "fze",
    "fzco",
    "fzc",
    "fzllc",
    "dmcc",
    "est",
    "establishment",
    "trading",
    "co",
    "ltd",
}


def _brand(text: str) -> str:
    words = [w for w in re.sub(r"[^\w\s]+", " ", fold(text)).split() if w]
    while words and words[-1] in _LEGAL:
        words.pop()
    return " ".join(words)


def _names_target(text: str, company: CompanyIn) -> bool:
    t = _brand(text)
    return bool(t) and t == _brand(company.name)


def _is_generic(company: CompanyIn, d: Any) -> bool:
    words = R._find  # noqa: SLF001 - same word matching as titles
    name = fold(company.name)
    return any(words(name, g) for g in d.get("matching.generic_name_terms") or [])


@dataclass
class SrcEval:
    src: Src
    points: int = 0
    counted: bool = False
    current: bool = True
    stale: bool = False
    keys: set[str] = field(default_factory=set)
    other_employer: str = ""
    ended_at_target: bool = False
    informative: bool = True  # False for a LinkedIn profile that was not (or may not be) read
    note: str = ""


def _eval_source(s: Src, company: CompanyIn, env: Env) -> SrcEval:
    d = env.d
    pts = d.get("confidence.points") or {}
    ev = SrcEval(src=s)
    dom = company.domain
    h = _host(s.url)
    if dom and h and (h == dom or h.endswith("." + dom)):
        ev.keys.add("domain")
    if s.phone and company.phones:
        if normalize_phone(s.phone) in {normalize_phone(p) for p in company.phones}:
            ev.keys.add("phone")
    if s.email and dom and s.email.lower().endswith("@" + dom):
        ev.keys.add("domain")
    if company.area and s.location and fold(company.area) in fold(s.location):
        ev.keys.add("area")
    if s.company and _names_target(s.company, company):
        loc = fold(s.location)
        if loc and company.emirate and fold(company.emirate) in loc:
            ev.keys.add("brand_emirate")
    t = s.type
    if t in ("company_website", "company_press_release"):
        ev.points = int(pts.get("company_website_or_own_press", 4))
    elif t == "official_register":
        ev.points = int(pts.get("official_register", 4))
    elif t == "marketplace_profile":
        ev.points = int(pts.get("marketplace_profile", 2))
    elif t == "google_review_reply_signed":
        ev.keys.add("company_page")  # posted by the business on its own listing (BM-018)
        if names_a_person(s.signed_name or "", d):
            ev.points = int(pts.get("google_signed_reply", 2))
        else:
            ev.note = "signature does not name a person (BM-018)"
    elif t == "independent_press":
        pub = as_date(s.published_at)
        max_m = float(d.get("sources.press_current_max_months") or 24)
        if pub is not None and months_between(pub, env.today) > max_m:
            ev.current, ev.stale = False, True
            ev.note = f"press older than {max_m:.0f} months (BM-022)"
        else:
            ev.points = int(pts.get("independent_press_within_24m", 2))
    elif t == LINKEDIN:
        if s.via == PREVIEW and not env.linkedin_switch:
            pass  # a search preview is not a read (G2): allowed with the switch off too
        elif not env.linkedin_switch:
            ev.note = "linkedin_profile_reading is off: kept as an unread link, not counted (BM-016)"
            ev.informative = False
            return ev
        if s.needs_read():
            ev.note = "profile not read"
            ev.informative = False
            return ev
        other = s.company and not _names_target(s.company, company)
        if s.ended or s.current is False:
            if not other:
                ev.ended_at_target, ev.current = True, False
                ev.points = int(pts.get("target_position_ended", -6))
            else:
                ev.current = False
            ev.counted = True
            return ev
        if other:
            ev.other_employer = s.company
            return ev
        if s.company_link:
            ev.points = int(pts.get("linkedin_profile_linked_to_company_page", 3))
            ev.keys.add("company_page")
        else:
            ev.points = int(pts.get("linkedin_profile_name_only", 1))
    ev.counted = ev.points != 0 or ev.current
    return ev


def _relevance(role: str, title: str | None, company: CompanyIn, function: str, excerpt: str = "") -> str:
    phrase = FN_PHRASE.get(function, FN_PHRASE["sales"])
    who = f"{title} at {company.name}" if title else f"at {company.name}"
    if role == "signer":
        return f"As {who}, signs off any spend on {phrase}."
    if role == "runs_function":
        return f"As {who}, runs the team responsible for {phrase}, so the problem lands on their desk."
    if role == "feels_pain":
        if not title and excerpt:
            return (
                f"The company's own page says they '{excerpt}' at {company.name}; "
                f"deals with {phrase} day to day."
            )
        return f"As {who}, handles {phrase} hands-on every day."
    return f"As {who}, would be asked for an opinion before {company.name} changes {phrase}."


def defaults_hash(d: Any) -> str:
    base = getattr(d, "base", None)
    pol = getattr(d, "policies", None)
    blob = json.dumps(
        {"base": base if base is not None else dict(d), "policies": pol or {}}, sort_keys=True, default=str
    )
    return hashlib.sha256(blob.encode()).hexdigest()


# --------------------------------------------------------------------------------------------- the map


@dataclass
class Person:
    obs: Obs
    members: list[str]
    info: NameInfo
    sources: list[Src]


def _merge(obs: list[Obs], company: CompanyIn, env: Env) -> tuple[list[Person], list[list[str]]]:
    """BM-023: one human = a shared profile URL, a shared contact detail, or the same name key AND both tied
    to the target (an observation naming another current employer never merges by name)."""
    parent = list(range(len(obs)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    infos = [parse_name(o.name, name_ar=o.name_ar, d=env.d) for o in obs]

    def ids(o: Obs) -> set[str]:
        out = set()
        for s in o.sources:
            if s.type == LINKEDIN and s.url:
                out.add("li:" + normalize_linkedin(s.url))
            if s.phone and s.type not in ("company_website", "marketplace_profile"):
                out.add("ph:" + (normalize_phone(s.phone) or s.phone))
            if s.email:
                out.add("em:" + s.email.lower())
        return out

    def at_target(o: Obs) -> bool:
        return not any(s.company and not _names_target(s.company, company) for s in o.sources)

    for i in range(len(obs)):
        for j in range(i + 1, len(obs)):
            same_id = bool(ids(obs[i]) & ids(obs[j]))
            same_key = (
                len(infos[i].tokens) >= 2
                and infos[i].key == infos[j].key
                and at_target(obs[i])
                and at_target(obs[j])
            )
            if same_id or same_key:
                parent[find(j)] = find(i)
    groups: dict[int, list[int]] = {}
    for i in range(len(obs)):
        groups.setdefault(find(i), []).append(i)
    people, merged = [], []
    for _root, members in sorted(groups.items()):
        lead = obs[members[0]]
        name_ar = next((obs[m].name_ar for m in members if obs[m].name_ar), "")
        title = lead.title if lead.title else next((obs[m].title for m in members if obs[m].title), None)
        srcs: list[Src] = []
        for m in members:
            srcs += obs[m].sources
        merged_obs = Obs(
            id=lead.id,
            name=lead.name,
            title=title,
            sources=srcs,
            name_ar=name_ar,
            erased_at=lead.erased_at,
            db_person_id=next((obs[m].db_person_id for m in members if obs[m].db_person_id), None),
            lead_id=next((obs[m].lead_id for m in members if obs[m].lead_id), None),
            mobilizer_signals=[x for m in members for x in obs[m].mobilizer_signals],
            escalation_cleared=any(obs[m].escalation_cleared for m in members),
            # held for a human only while the name rests on the profile link alone: a second sighting
            # that writes the name (the company's own site, say) confirms it
            seeded=all(obs[m].seeded for m in members),
        )
        people.append(
            Person(
                merged_obs,
                [obs[m].id for m in members],
                parse_name(lead.name, name_ar=name_ar, d=env.d),
                srcs,
            )
        )
        if len(members) > 1:
            merged.append([obs[m].id for m in members])
            env.log(
                "merge",
                people=[obs[m].id for m in members],
                reason="shared identifier or same name key at the target",
                rules=["BM-023", "BM-024"],
            )
    return people, merged


def _read_linkedin(o: Obs, s: Src, env: Env) -> None:
    """BM-015/BM-016: one quiet profile lookup per person, Unipile first; Apify only when Unipile can't get
    the profile; a used-up cap or budget means wait."""
    if not env.readers:
        env.log("linkedin_not_read", person=o.id, reason=env.li_block or "no_reader", rules=["BM-016"])
        return
    why = env.read_block(o) if env.read_block is not None else None
    if why:
        env.read_later.append(o.id)
        env.log("linkedin_read_later", person=o.id, reason=why, rules=["BM-015", "BM-016"])
        return
    for name, fn in env.readers:
        env.calls.append({"call": f"{name}_linkedin_profile", "person": o.id, "notify": False})
        env.log(
            "profile_lookup", person=o.id, via=name, notify=False, sn_gap=SN_GAP, rules=["BM-015", "BM-016"]
        )
        try:
            res = dict(fn(o, s) or {})
        except ReadDeferred as exc:
            env.log("profile_lookup_deferred", person=o.id, via=name, reason=str(exc), rules=["BM-016"])
            return  # wait for the next day; never Apify because of the cap
        except ReadRefused as exc:
            env.log("profile_lookup_refused", person=o.id, via=name, reason=str(exc), rules=["BM-016"])
            return
        except Exception as exc:  # noqa: BLE001 - a reader error = "can't get the profile": try the next
            env.log("profile_lookup_error", person=o.id, via=name, error=type(exc).__name__)
            continue
        if _apply_profile(s, res):
            return
        env.log("profile_lookup_no_profile", person=o.id, via=name)


def _apply_profile(s: Src, res: Mapping[str, Any]) -> bool:
    """Keep only name, title, company, position dates and URL (defaults.linkedin_profile_reading.keep_fields).
    False when the reader did not get a profile with a current position."""
    if str(res.get("result") or "found") in ("not_found", "error", "unavailable"):
        return False
    positions = [p for p in res.get("current_positions") or [] if isinstance(p, Mapping)]
    if not positions:
        return False
    s.read = True
    linked = [p for p in positions if p.get("company_link")]
    first = linked[0] if linked else positions[0]
    s.current = True
    s.company_link = bool(first.get("company_link"))
    s.company = str(first.get("company") or "")
    if first.get("started"):
        s.started = iso(first.get("started"))
    return True


def map_company(
    company: CompanyIn,
    observations: list[Obs],
    campaign: Mapping[str, Any],
    env: Env,
    *,
    version: Mapping[str, Any],
) -> dict[str, Any]:
    d = env.d
    function = R.function_for(campaign)
    out: dict[str, Any] = {
        "company_id": company.id,
        "buying_unit": company.buying_unit or None,
        "function": function,
        "people": [],
        "group_level": [],
        "excluded": [],
        "merged": [],
        "company_contact": None,
        "flags": [],
        "flags_by_person": {},
        "sources_counted_once": [],
        "decision": "map",
        "decision_log": [],
        "version": dict(version),
    }
    out["wave_schedule"] = {"w1": None, "w2_from": None, "w3_eligible_from": None, "w3_condition": "no_reply"}
    langs = list(d.get("pacing.languages") or ["en", "ar"])
    env.log("function", function=function, rules=["BM-002"])
    scope = [int(x) for x in d.get("scope.priorities_mapped") or [1, 2]]
    if company.priority not in scope:
        out["decision"] = "out_of_scope"
        env.log("scope", priority=company.priority, decision="not mapped", rules=["BM-001"])
        out.update(run_log=env.run_log, calls=env.calls, languages_searched=[])
        return out
    env.log(
        "search",
        what="people",
        languages=langs,
        seniority_filter=False,
        buying_unit=company.buying_unit or None,
        rules=["BM-005", "BM-019", "BM-001"],
    )
    out["languages_searched"] = langs

    def exclude(pid: str, reason: str, why: str, rules: list[str]) -> None:
        out["excluded"].append({"observation_id": pid, "reason": reason})
        out["decision_log"].append(
            {"person": pid, "decision": "exclude", "reason": reason, "why": why, "rules": rules}
        )

    # 1. only sources we may use (BM-016, locked)
    allowed = set(d.get("sources.allowed") or [])
    usable: list[Obs] = []
    for o in observations:
        for s in o.sources:
            if s.type not in allowed:
                env.log("source_dropped", person=o.id, type=s.type, rules=["BM-016"])
        o.sources = [s for s in o.sources if s.type in allowed]
        if not o.sources:
            exclude(o.id, "source_forbidden", "known only from a source we may not use", ["BM-016"])
            continue
        usable.append(o)

    # 2. one human, one person (BM-023)
    grouped, merged = _merge(usable, company, env)

    # 3. do-not-contact and erasure (locked), per HUMAN: one suppressed sighting blocks every sighting of
    #    them, and nothing is read for them
    dnc = env.dnc_name_keys | dnc_keys(env.dnc_names, d)
    by_id = {o.id: o for o in usable}
    people: list[Person] = []
    for p in grouped:
        members = [by_id[m] for m in p.members]
        hit = p.info.key in dnc if p.info.key else False
        for o in members:
            key = parse_name(o.name, name_ar=o.name_ar, d=d).key
            hit = hit or bool(o.erased_at) or bool(key and key in dnc)
            hit = hit or bool(env.is_suppressed(o) if env.is_suppressed is not None else [])
        if hit:
            for o in members:
                exclude(
                    o.id, "dnc_or_erased", "on the do-not-contact list or erased; never re-added", ["BM-035"]
                )
            merged = [g for g in merged if g[0] != p.members[0]]
            continue
        people.append(p)
    out["merged"] = merged

    for p in people:  # a source without a read date was read for this run
        for s in p.sources:
            s.observed_at = s.observed_at or env.today.isoformat()

    # 4. LinkedIn reads (only profiles not yet read; one per person)
    for p in people:
        need = [s for s in p.sources if s.needs_read()]
        if not need:
            continue
        if not env.linkedin_switch:
            env.log("linkedin_not_read", person=p.obs.id, reason="switch_off", rules=["BM-016"])
            continue
        _read_linkedin(p.obs, need[0], env)

    generic = _is_generic(company, d)
    all_infos = [p.info for p in people]
    shift_by = int(d.get("confidence.common_name_level_shift") or 2)
    lv = d.get("confidence.levels") or {}
    min_high, min_med, min_low = int(lv["high"]["min"]), int(lv["medium"]["min"]), int(lv["low"]["min"])
    strong = {int(x) for x in lv["high"].get("requires_any_source_worth") or [3, 4]}
    any_stale_only = False
    fallback: list[tuple[int, int, dict[str, Any]]] = []

    for p in people:
        o = p.obs
        evs = [_eval_source(s, company, env) for s in p.sources]
        by_sid = {e.src.sid: e for e in evs}
        # copies count once (BM-029)
        for e in evs:
            orig = e.src.copy_of
            if orig and orig in by_sid and by_sid[orig].counted:
                e.points, e.counted = 0, False
                e.note = f"copy of {orig}: counted once (BM-029)"
                out["sources_counted_once"].append([orig, e.src.sid])
        # another current employer and nothing tying the person to the target (BM-021, BM-023)
        keys = set().union(*(e.keys for e in evs if e.current))
        others = sorted({e.other_employer for e in evs if e.other_employer})
        tied = bool(keys) or any(
            e.src.type in ("company_website", "company_press_release", "official_register") for e in evs
        )
        if others and not tied:
            exclude(o.id, "wrong_company", f"current employer is {others[0]}", ["BM-021", "BM-023"])
            continue
        # currency (BM-022)
        current_evs = [e for e in evs if e.current and not e.other_employer and e.informative]
        if not current_evs:
            if any(e.stale for e in evs):
                any_stale_only = True
            exclude(o.id, "not_current", "no source shows a current role at the target", ["BM-022"])
            continue
        if generic and not (keys & {"domain", "company_page", "phone", "area"}):
            exclude(
                o.id, "generic_name_no_second_signal", "generic company name and no second signal", ["BM-021"]
            )
            continue
        # identity points (BM-028)
        pts_cfg = d.get("confidence.points") or {}
        points = sum(e.points for e in evs if e.counted)
        conflicts = len(others)
        points += conflicts * int(pts_cfg.get("conflicting_current_employer", -4))
        if p.obs.name_ar and len({e.src.sid for e in evs if e.points > 0}) >= 2 and len(p.members) > 1:
            points += int(pts_cfg.get("arabic_english_names_agree", 1))
        common = is_common(p.info, d)
        shift = shift_by if common else 0
        if common:
            out["flags_by_person"].setdefault(o.id, []).append("common_name")
        has_strong = any(e.points in strong for e in evs if e.counted)
        if points >= min_high + shift and has_strong:
            level = "high"
        elif points >= min_med + shift:
            level = "medium"
        elif points >= min_low + shift:
            level = "low"
        else:
            level = None
        counted_types = {e.src.type for e in evs if e.counted and e.points > 0}
        if level and counted_types == {"google_review_reply_signed"}:
            level = "low"  # BM-018: a signed reply alone never yields more than low
        if level is None:
            exclude(
                o.id,
                "below_threshold",
                f"{points} points{' (common name: +2)' if common else ''}",
                ["BM-028", "BM-027"],
            )
            continue
        # role (BM-004 .. BM-010, BM-030)
        tr = R.read_title(o.title, function, d, company=company.as_map())
        role_conf, how = "certain", None
        excerpt = next((s.excerpt for s in p.sources if s.excerpt), "")
        if not o.title:
            if shares_family_name(p.info, all_infos):
                exclude(
                    o.id,
                    "surname_only",
                    "no business title; only a shared family name ties them",
                    ["BM-007", "BM-026"],
                )
                continue
            if not R.function_words_in(excerpt, function):
                exclude(
                    o.id,
                    "irrelevant_role",
                    "no title and nothing ties them to the function",
                    ["BM-012", "BM-030"],
                )
                continue
            roles_ = ["feels_pain"]
            role_conf = "uncertain"
            how = (
                f"no title; the source says '{excerpt}' ({function}); uncertain until Agent 8's profile or a "
                "second source (BM-030)"
            )
        elif tr.group_level:
            out["group_level"].append(
                {"full_name": o.name, "title": o.title, "source": (p.sources[0].url if p.sources else "")}
            )
            out["decision_log"].append(
                {
                    "person": o.id,
                    "decision": "group_level",
                    "reason": "group executive above the buying unit; not waved",
                    "rules": ["BM-008"],
                }
            )
            continue
        elif tr.roles:
            roles_ = list(tr.roles)
        elif tr.ambiguous:
            roles_ = ["signer"]
            role_conf = "probable"
            how = f"'{o.title}' names no function; read as the senior title at this company (BM-006)"
        elif tr.individual_contributor and R.has_seniority_word(o.title):
            roles_ = ["feels_pain"]  # a senior IC: candidate for the owner's BM-009 exception (below)
        elif tr.individual_contributor:
            exclude(o.id, "individual_contributor", f"'{o.title}' is front-line staff", ["BM-009"])
            continue
        else:
            exclude(
                o.id,
                "irrelevant_role",
                f"'{o.title}' is outside the {function} function",
                ["BM-002", "BM-004"],
            )
            continue
        # owner decision 10 Nov 2026 (BM-009 exception, every function): a title without a manager term
        # (a feels_pain title such as "senior accountant", or a senior IC such as "senior sales executive") is
        # W2 uncertain only when the company has nobody manager-level in the function; decided after every
        # person is read
        senior_fallback, fallback_rank = False, 9
        if roles_[0] == "feels_pain" and o.title and not R.has_manager_term(o.title, d):
            senior_fallback, role_conf = True, "uncertain"
            fallback_rank = 1 if tr.individual_contributor else 0  # role-map W2 titles rank above senior ICs
            how = (
                f"{SENIOR_FALLBACK_NOTE}: '{o.title}' has no manager term; mapped only because nobody "
                f"manager-level was found for the {function} function"
            )
        if not keys:
            exclude(o.id, "wrong_company", "no source ties the person to the target company", ["BM-021"])
            continue
        waves = d.get("waves.roles") or {}
        primary = roles_[0]
        wave = int(waves.get(primary, 3))
        flags: list[str] = list(out["flags_by_person"].get(o.id, []))
        li = [e for e in evs if e.src.type == LINKEDIN and e.counted and e.points > 0 and e.src.company_link]
        if li:
            profile_url = li[0].src.url
        else:
            best = sorted(
                (
                    e
                    for e in evs
                    if e.counted and e.points > 0 and e.src.url and not _is_linkedin_url(e.src.url)
                ),
                key=lambda e: (SOURCE_RANK.get(e.src.type, 9), -e.points),
            )
            profile_url = best[0].src.url if best else next((s.url for s in p.sources if s.url), "")
            if not _is_linkedin_url(profile_url):
                flags.append("no_linkedin")
        decision = "map"
        if o.seeded and not o.escalation_cleared:
            flags.append("name_from_profile_link")
            decision = "escalate"
        if p.info.escalate and not o.escalation_cleared:
            flags.append("honorific_sheikh")
            decision = "escalate"
        if conflicts and points <= 3:
            decision = "escalate"
        row = {
            "person_id": o.id,
            "full_name": o.name,
            "name_ar": o.name_ar or None,
            "name_key": p.info.key,
            "honorific": p.info.honorific,
            "title": o.title,
            "company_id": company.id,
            "company_match_keys": sorted(keys),
            "profile_url": profile_url,
            "buying_role": primary,
            "also_roles": roles_[1:],
            "wave": wave,
            "relevance": _relevance(primary, o.title, company, function, excerpt),
            "identity_confidence": {
                "level": level,
                "points": points,
                "sources": [e.src.sid for e in evs if e.counted and e.points != 0],
            },
            "role_confidence": role_conf,
            "how_judged": how,
            "mobilizer_signals": [s for s in o.mobilizer_signals if s.get("url") and s.get("observed_at")],
            "sources": [s.as_out() for s in p.sources],
            "flags": sorted(set(flags)),
            "decision": decision,
            "version": dict(version),
        }
        if senior_fallback:
            fallback.append((fallback_rank, points, row))
            continue
        out["people"].append(row)
        out["decision_log"].append(
            {
                "person": o.id,
                "decision": "include",
                "reason": f"{primary} (wave {wave}); identity {level} ({points} points); role {role_conf}",
                "rules": ["BM-004", "BM-028", "BM-030"],
            }
        )
        if o.db_person_id or o.lead_id:  # live re-map: the rows this person already has
            out.setdefault("db_refs", {})[o.id] = {"person_id": o.db_person_id, "lead_id": o.lead_id}
    for g in merged:
        out["decision_log"].append(
            {"person": g[0], "decision": "merge", "reason": f"merged {g}", "rules": ["BM-023"]}
        )

    # owner decision 10 Nov 2026 (BM-009 exception): nobody manager-level in the function -> the most senior
    # person in it is W2
    if fallback:
        lead_found = any(  # someone manager-level in the function: runs_function or a feels_pain manager
            {"runs_function", "feels_pain"} & {r["buying_role"], *r["also_roles"]} for r in out["people"]
        )
        fallback.sort(key=lambda x: (x[0], -x[1]))
        for i, (_rank, _pts, row) in enumerate(fallback):
            if lead_found or i > 0:
                why = "a manager-level person was found" if lead_found else "a more senior person is mapped"
                exclude(
                    row["person_id"],
                    "individual_contributor",
                    f"'{row['title']}' has no manager term and {why}",
                    ["BM-009"],
                )
                continue
            out["people"].append(row)
            out["decision_log"].append(
                {
                    "person": row["person_id"],
                    "decision": "include",
                    "reason": "feels_pain (wave 2): most senior in the function, no manager found; uncertain",
                    "rules": ["BM-009", "BM-030"],
                }
            )

    # BM-006: at an owner-led SME, a General Manager signs when no owner/signer is found
    if out["people"] and not any(r["buying_role"] == "signer" for r in out["people"]):
        for r in out["people"]:
            t = fold(r["title"] or "")
            if r["buying_role"] == "runs_function" and ("general manager" in t or R._find(t, "gm")):  # noqa: SLF001
                r["also_roles"] = ["runs_function", *[x for x in r["also_roles"] if x != "runs_function"]]
                r["buying_role"], r["wave"], r["role_confidence"] = "signer", 1, "probable"
                r["how_judged"] = "General Manager and no owner found: read as the signer (BM-006)"
                r["relevance"] = _relevance("signer", r["title"], company, function)
                break
    # BM-030: an uncertain role is never wave 1
    for r in out["people"]:
        if r["role_confidence"] == "uncertain" and r["wave"] == 1:
            r["buying_role"], r["wave"] = "feels_pain", 2
    if any_stale_only:
        out["flags"].append("stale_only")
    if not out["people"]:
        out["company_contact"] = {"created": True, "reason": "no_named_person"}  # BM-036
        out["flags"].append("no_named_person")
    if any(r["decision"] == "escalate" for r in out["people"]):
        out["decision"] = "escalate"
    # Titles that cost a person their place, listed so a wrong miss (a real dealer title the maps don't know)
    # is visible and the maps can be widened, instead of the person vanishing silently.
    titles = {o.id: o.title or "" for o in usable}
    out["dropped_titles"] = [
        {"person": e["observation_id"], "title": titles[e["observation_id"]], "reason": e["reason"]}
        for e in out["excluded"]
        if e["reason"] in ("irrelevant_role", "individual_contributor") and titles.get(e["observation_id"])
    ]
    out["handed_over"] = [r["person_id"] for r in out["people"] if handover_ready(r, d)]
    out["held"] = [
        {"person_id": r["person_id"], "reason": "escalated" if r["decision"] == "escalate" else "incomplete"}
        for r in out["people"]
        if r["person_id"] not in out["handed_over"]
    ]
    out["flags"] = sorted(set(out["flags"]))
    out["run_log"] = env.run_log
    out["calls"] = env.calls
    return out


def handover_ready(row: Mapping[str, Any], d: Any) -> bool:
    """BM-032 (locked): every required field present and non-empty; escalated people wait for a human."""
    if row.get("decision") == "escalate":
        return False
    for k in d.get("handover.required") or []:
        v = row.get("company_match_keys") if k == "company_match_keys" else row.get(k)
        if v in (None, "", [], {}):
            return False
    return True


# --------------------------------------------------------------------------------------------- waves


def wave_schedule(
    w1_first_touch: Any, replies: list[Mapping[str, Any]], today: date, d: Any
) -> dict[str, Any]:
    """BM-013 with the owner's working-day rule (L3, CW-064; the Copywriter's ``waves.py`` helpers):

    - W2 starts ``waves.wave2_delay_days`` (3) WORKING days after the company's first W1 touch (Dubai date;
      Saturday and Sunday are not counted);
    - W3 is eligible ``waves.wave3_after_days_from_w2_start`` (8) days after W2 starts, only if nobody
      replied;
      no message goes out on a weekend, so its first send day is the next working day
      (``w3_first_send_day``, the date the Copywriter/pipeline use);
    - a reply from anyone holds every un-started wave.
    """
    from paralax.agents.copywriter import waves as W

    t = W.WaveTiming(
        wave2_delay=int(d.get("waves.wave2_delay_days") or 3),
        wave2_unit="working_days",
        wave3_after_w2=int(d.get("waves.wave3_after_days_from_w2_start") or 8),
    )
    raw = w1_first_touch
    w1 = W.local_date(raw, t) if isinstance(raw, datetime) else as_date(raw)
    if w1 is None:
        return {
            "w1": None,
            "w2_from": None,
            "w3_eligible_from": None,
            "w3_condition": "no_reply",
            "w3_status": "not_started",
        }
    w2 = W.add_working_days(w1, t.wave2_delay, t)
    w3 = w2 + timedelta(days=t.wave3_after_w2)
    w3_send = W.next_working_day(w3, t)
    replied = [as_date(r.get("at")) for r in replies or [] if isinstance(r, Mapping)]
    replied = [x for x in replied if x is not None]
    first_reply = min(replied) if replied else None
    if first_reply is not None and first_reply < w3_send:
        status = "held_reply_received"
    elif today >= w3_send:
        status = "eligible"
    else:
        status = "waiting"
    w2_status = (
        "held_reply_received"
        if first_reply is not None and first_reply < w2
        else ("started" if today >= w2 else "waiting")
    )
    return {
        "w1": w1.isoformat(),
        "w2_from": w2.isoformat(),
        "w3_eligible_from": w3.isoformat(),
        "w3_first_send_day": w3_send.isoformat(),
        "w3_condition": "no_reply",
        "w2_status": w2_status,
        "w3_status": status,
    }


# --------------------------------------------------------------------------------------------- calibration


def calibration(batch: Mapping[str, Any], d: Any) -> dict[str, Any]:
    """BM-031: > max_error_rate_high of `high` people wrong in a batch of >= min_batch -> a one-variable
    recalibration proposal (bumps the playbook version)."""
    n = int(batch.get("high_people") or 0)
    errors = sum(int(e.get("n") or 0) for e in batch.get("errors") or [] if isinstance(e, Mapping))
    rate = errors / n if n else 0.0
    limit = float(d.get("confidence.max_error_rate_high") or 0.10)
    min_batch = int(d.get("confidence.min_batch_for_calibration") or 30)
    trig = n >= min_batch and rate > limit
    kinds = {
        str(e.get("kind")): int(e.get("n") or 0) for e in batch.get("errors") or [] if isinstance(e, Mapping)
    }
    out: dict[str, Any] = {
        "error_rate_high": round(rate, 3),
        "recalibration_triggered": trig,
        "batch_size": n,
        "errors_by_kind": kinds,
        "limit": limit,
    }
    if trig:
        # one variable: the weakest positive weight behind the most frequent error kind
        variable = "confidence.points.linkedin_profile_linked_to_company_page"
        if max(kinds, key=kinds.get, default="") not in ("linkedin_company_mismatch",):
            variable = "confidence.points.linkedin_profile_name_only"
        cur = (d.get("confidence.points") or {}).get(variable.rsplit(".", 1)[1])
        out["proposal"] = {
            "variables_changed": 1,
            "variable": variable,
            "from": cur,
            "to": (cur - 1) if isinstance(cur, int) else cur,
            "bumps_version": True,
        }
    return out


def now_utc() -> datetime:
    return datetime.now(UTC)
