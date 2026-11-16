"""The Person Profiler engine: from attributed public sources to a person card (PLAYBOOK "The person card").

One ``Profiler`` builds the cards for the people of one company (so colleagues can be compared, PP-033). The
same engine serves the test set (``inline.py``, recorded sources) and live jobs (``agent.py``, sources from
the
Buyer Mapper's map, stored findings and the budgeted LinkedIn reader). It never reads anything itself: the
caller hands it sources that were already fetched (or recorded), and it decides what may be read, what may be
kept and what may become a hook. Every decision is logged with its rule ids (PP-039).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from paralax.agents.person_profiler.rules import (
    CARD_VERSION,
    COMPANY_PAGES,
    HONORIFIC,
    MINOR,
    PROBLEM_PHRASE,
    PROFILE_TYPES,
    ROLE_START,
    SEARCH_PREVIEW,
    Src,
    as_date,
    background_path,
    bucket,
    classify_content,
    clip15,
    company_match,
    dget,
    first_name_of,
    has_arabic,
    has_emoji,
    is_generic,
    moment_type,
    months_between,
    public_figure_hits,
    publisher,
    relevance,
    strip_emoji,
    words,
)

AGENT = "person_profiler"
CONF = {"confirmed": 0.95, "probable": 0.75, "uncertain": 0.4}
STALE_PENALTY = 0.15  # owner decision G5: stale activity lowers confidence only (never below the 0.7 line)
WRITTEN_ABOUT_WEIGHT = (
    0.6  # PP-023 step 3: written about them ranks below authored, above a reshare (Paralax)
)
CASUAL = re.compile(r"\b(guys|hey|lol|haha|btw|gonna|wanna|folks)\b|!{2,}", re.I)
GREETING = re.compile(
    r"^(dear [\w ]+|hi (?:all|everyone|team)|hello(?: all| everyone)?|good morning|السلام عليكم)", re.I
)
RELIGIOUS_GREETING = re.compile(r"^\s*السلام عليكم\s*[,،:؛.-]?\s*")


def _work_text(text: str) -> str:
    """Drop a salutation before using a public post as outreach material."""
    return RELIGIOUS_GREETING.sub("", text)


@dataclass
class Campaign:
    country: str = "AE"
    industry: str = ""
    problem: str = "slow_reply"
    linkedin_reading: bool = True
    sender: str = ""
    team_confirmation: Mapping[str, Any] | None = None


@dataclass
class PersonIn:
    id: str
    name: str
    title: str = ""
    company: str = ""
    company_id: str = ""
    wave: int = 1
    profile_url: str = ""
    lead_id: str | None = None


@dataclass
class Env:
    today: date
    now: datetime
    d: Any
    version: dict[str, str] = field(default_factory=dict)
    run_log: list[dict[str, Any]] = field(default_factory=list)

    def log(self, action: str, **kw: Any) -> None:
        self.run_log.append({"action": action, **{k: v for k, v in kw.items() if v not in (None, "")}})


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _dm(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def _about_person(s: Src, pid: str) -> bool:
    return s.about in ("person", pid)


def _relevant_to(s: Src, pid: str) -> bool:
    return s.about in ("person", "company", pid)


class Profiler:
    def __init__(self, env: Env) -> None:
        self.env = env
        self.d = env.d
        self.cards: dict[str, dict[str, Any]] = {}
        self.people: dict[str, PersonIn] = {}

    # ------------------------------------------------------------------ helpers

    def _allowed(self) -> set[str]:
        return {str(x) for x in dget(self.d, "sources.allowed_types") or []} | {SEARCH_PREVIEW}

    def _refused(self) -> set[str]:
        return {str(x) for x in dget(self.d, "sources.refused_types") or []}

    def _excluded(self, s: Src, reason: str, why: str) -> dict[str, Any]:
        # what_15w never repeats the excluded content (minimisation, PP-006/PP-007): only its kind and date
        # and never its URL (a slug can say "son-graduation"): a one-way reference is enough for the audit
        what = f"{s.kind or s.type.replace('_', ' ')}" + (f" of {s.date.isoformat()}" if s.date else "")
        ref = hashlib.sha256(str(s.url).encode()).hexdigest()[:16] if s.url else None
        return {"source": s.id, "ref": ref, "what_15w": what, "reason": reason, "why": why}

    # ------------------------------------------------------------------ one person

    def build(
        self,
        person: PersonIn,
        sources: Iterable[Src],
        campaign: Campaign,
        *,
        searches_with_no_result: Iterable[str] = (),
        reader_note: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        env, d, pid = self.env, self.d, person.id
        self.people[pid] = person
        self._problem = campaign.problem if campaign.problem in PROBLEM_PHRASE else "slow_reply"
        excluded: list[dict[str, Any]] = []
        considered: list[dict[str, Any]] = []
        sources_used: list[str] = []
        flags: list[str] = []
        langs = list(dget(d, f"sources.languages_searched_by_country.{campaign.country}") or ["en"])
        for lang in langs:  # PP-032: English and Arabic for the UAE
            env.log("search", person=pid, language=lang, rules=["PP-032"])
        for miss in searches_with_no_result:
            env.log("search_no_result", person=pid, search=str(miss))

        # 1. what may be read (PP-001, PP-002, PP-003, PP-036): free public pages first, LinkedIn last
        mine = [s for s in sources if _relevant_to(s, pid)]
        mine.sort(key=lambda s: 1 if s.is_linkedin and s.type != SEARCH_PREVIEW else 0)
        allowed, refused = self._allowed(), self._refused()
        budget = int(dget(d, "budget.pages_per_person") or 8)
        read: list[Src] = []
        li_profile_logged = False
        for s in mine:
            if not s.url or s.type == "model_memory":
                excluded.append(self._excluded(s, "unsourced", "no public source URL (PP-009, PP-020)"))
                env.log("not_read", person=pid, source=s.id, reason="unsourced", rules=["PP-009"])
                continue
            if s.type in refused:
                excluded.append(self._excluded(s, "cross_context", f"refused source type {s.type} (PP-003)"))
                env.log("refused_source", person=pid, source=s.id, type=s.type, rules=["PP-003", "PP-024"])
                continue
            if s.type not in allowed:
                excluded.append(
                    self._excluded(s, "cross_context", f"source type {s.type} not allowed (PP-003)")
                )
                env.log("refused_source", person=pid, source=s.id, type=s.type, rules=["PP-003"])
                continue
            if s.is_linkedin and s.type != SEARCH_PREVIEW and not campaign.linkedin_reading:
                env.log(
                    "not_read",
                    person=pid,
                    source=s.id,
                    reason="linkedin_profile_reading_off",
                    rules=["PP-002"],
                )
                continue
            if len(read) >= budget:
                env.log(
                    "not_read", person=pid, source=s.id, reason="pages_per_person_budget", rules=["PP-036"]
                )
                continue
            if (
                s.is_linkedin
                and s.type != SEARCH_PREVIEW
                and not li_profile_logged
                and not (reader_note or {}).get("account")
            ):
                # a recorded read (test set): the live reader logs its own lookup in agent._read_linkedin
                via = s.via if s.via in ("unipile", "apify") else "unipile"
                env.log(
                    "linkedin_profile_read",
                    person=pid,
                    via=via,
                    notify=False,
                    one_at_a_time=True,
                    account=(reader_note or {}).get("account") or "linkedin_pool",
                    rules=["PP-002"],
                )
                li_profile_logged = True
            read.append(s)
            sources_used.append(str(s.url))
            env.log(
                "read",
                person=pid,
                source=s.id,
                url=s.url,
                via="search_engine_preview" if s.type == SEARCH_PREVIEW else s.via,
                rules=["PP-001"],
            )

        # 2. escalation triggers that stop hooks (PP-031, PP-037)
        person_texts = [person.name, person.title] + [
            f"{s.note} {s.display_name} {s.extra.get('headline', '')}" for s in read if _about_person(s, pid)
        ]
        pf = public_figure_hits(" ".join(person_texts), d)
        minor = bool(MINOR.search(" ".join(person_texts)))

        # 3. identity (PP-005): name + current company, or a company page naming them; conflicts escalate
        confirm, conflict = [], []
        for s in read:
            if not _about_person(s, pid):
                continue
            if s.current_company:
                (confirm if company_match(s.current_company, person.company) else conflict).append(s)
            elif s.extra.get("company_id_match") is True:
                confirm.append(s)
            elif s.type in COMPANY_PAGES:  # the company's own page about this person names them
                confirm.append(s)
        conflict_slugs = {s.profile_slug or "" for s in conflict} - {""}
        conflict_slugs -= {s.profile_slug for s in confirm if s.profile_slug}
        if confirm:
            match = "confirmed"
        elif conflict:
            match = "uncertain"
        else:
            match = "probable"  # the Buyer Mapper's identification stands; nothing here contradicts it
        conf = CONF[match]
        keys = (
            ["name", "company"] + (["title"] if any(s.title for s in confirm) else [])
            if confirm
            else ["name"]
        )
        if match != "uncertain" and conflict:
            for s in read:  # a same-name profile at another company and its posts: another person (PP-005)
                if s in conflict or (s.profile_slug and s.profile_slug in conflict_slugs):
                    excluded.append(self._excluded(s, "identity", "a same-name profile at another company"))
                    env.log("excluded", person=pid, source=s.id, reason="identity", rules=["PP-005"])
            read = [
                s
                for s in read
                if s not in conflict and not (s.profile_slug and s.profile_slug in conflict_slugs)
            ]
        identity = {
            "match": match,
            "identity_confidence": conf,
            "match_keys": keys + ["photo_not_used"],
        }
        uncertain = match == "uncertain" or conf < float(dget(d, "identity.min_confidence") or 0.7)

        card: dict[str, Any] = {
            "person_id": pid,
            "company_id": person.company_id or None,
            "lead_id": person.lead_id,
            "wave": person.wave,
            "card_version": dget(d, "card_version") or CARD_VERSION,
            "built_at": env.now.isoformat(),
            "first_name": first_name_of(person.name),
            "first_name_ar": None,
            "honorific": "",
            "name_sources": {"first_name": "buyer_map"},
            "languages_searched": langs,
        }

        if uncertain:
            for s in read:
                if _about_person(s, pid) and not any(x["source"] == s.id for x in excluded):
                    excluded.append(self._excluded(s, "identity", "identity not confirmed (PP-005)"))
            card.update(self._empty_fields(person, env))
            card.update(
                identity=identity,
                identity_uncertain=True,
                identity_confidence=conf,
                hooks=[],
                usable_hook_count=0,
                flags=["identity_uncertain", "escalate:identity"],
                sources_used=_kept_urls(sources_used, read, excluded),
                excluded=excluded,
                decision="escalate",
                escalate_reason="identity",
                activity={"status": "unknown", "days_since_visible_activity": None},
            )
            env.log("escalate", person=pid, reason="identity", rules=["PP-005", "PP-037"])
            card["log"] = self._card_log(read, excluded, considered, card)
            self.cards[pid] = card
            return card

        # 4. content (PP-007, PP-026, PP-029, PP-030): nothing personal or sensitive is kept anywhere
        kept: list[Src] = []
        mask_names = [person.company, person.name]
        for s in read:
            label, terms = classify_content(f"{s.excerpt}", d, mask_names=mask_names)
            if label:
                rules = ["PP-007", "PP-029"] if label == "personal" else ["PP-007", "PP-026", "PP-030"]
                excluded.append(self._excluded(s, label, f"{label} content ({len(terms)} term(s))"))
                env.log("excluded", person=pid, source=s.id, reason=label, rules=rules)
                continue
            kept.append(s)
        only_sensitive = bool(read) and not kept

        # 5. card fields
        profile_like = [
            s for s in kept if _about_person(s, pid) and (s.type in PROFILE_TYPES or s.type in COMPANY_PAGES)
        ]
        self._names(card, person, profile_like + [s for s in kept if _about_person(s, pid)])
        card["role_tenure"] = self._tenure(person, kept, pid)
        card["background"] = self._background(kept, pid)
        posts_block, own_texts = self._posts(kept, pid)
        card["posts"] = posts_block
        card.update(self._style(own_texts, kept, pid))
        activity = self._activity(read, pid, card["role_tenure"])
        if activity["status"] == "stale":
            conf = max(float(dget(d, "identity.min_confidence") or 0.7), round(conf - STALE_PENALTY, 2))
            identity["identity_confidence"] = conf
            flags.append("stale_activity")
            env.log(
                "stale_activity", person=pid, days=activity["days_since_visible_activity"], rules=["G3", "G5"]
            )
        card["activity"] = activity
        card["identity"] = identity
        card["identity_uncertain"] = False
        card["identity_confidence"] = conf

        escalate = (
            "public_figure"
            if pf
            else "possible_minor"
            if minor
            else "only_sensitive_material"
            if only_sensitive
            else None
        )

        # 6. hooks (PP-017, PP-018, PP-020 .. PP-028)
        hooks, moments, shared = (
            ([], [], []) if escalate else self._hooks(person, kept, campaign, excluded, considered)
        )
        card["shared_ground"] = shared
        card["company_moment"] = moments
        card["hooks"] = hooks
        card["usable_hook_count"] = sum(h.get("reason") != "weak" for h in hooks)

        # 7. angle (PP-011, PP-019)
        b = card["role_tenure"]["bucket"]
        card["angle_tag"] = str((dget(d, "tenure.angle_by_bucket") or {}).get(b) or "role_default")
        card["their_angle"] = self._angle(card, person, campaign)

        # 8. flags (PP-021, PP-022, PP-034) and the decision (PP-037)
        if card["usable_hook_count"] < int(dget(d, "hooks.min_per_person") or 2):
            flags.append("low_public_footprint")
            card["suggestions"] = [
                "a dated company moment from the company's own site or trade press",
                "the wave 2 colleague's card",
                "a referral angle through a colleague who replies",
            ]
        else:
            card["suggestions"] = []
        if hooks and not any(h["level"] == "person" for h in hooks):
            flags.append("company_only_hooks")
        if escalate:
            flags.append(f"escalate:{escalate}")
            env.log("escalate", person=pid, reason=escalate, rules=["PP-031", "PP-037"])
        card["flags"] = list(dict.fromkeys(flags))
        card["sources_used"] = _kept_urls(sources_used, read, excluded)
        card["excluded"] = excluded
        card["decision"] = "escalate" if escalate else "card"
        card["escalate_reason"] = escalate
        card["log"] = self._card_log(read, excluded, considered, card)
        self.cards[pid] = card
        return card

    # ------------------------------------------------------------------ fields

    def _empty_fields(self, person: PersonIn, env: Env) -> dict[str, Any]:
        fallback = dget(self.d, "style.fallback_when_insufficient") or {}
        return {
            "language_pref": "unknown",
            "language_sources": [],
            "role_tenure": {
                "title": person.title,
                "started": None,
                "months_in_role": None,
                "bucket": "unknown",
                "source_url": None,
            },
            "background": {"path": "unknown", "summary_15w": "", "source_url": None},
            "posts": {
                "window_days": int(dget(self.d, "posts.window_days") or 90),
                "authored_count": 0,
                "topics": [],
                "recent": [],
            },
            "writes": str(fallback.get("writes") or "formal"),
            "writes_detail": {
                "register": str(fallback.get("writes") or "formal"),
                "emoji": bool(fallback.get("emoji", False)),
                "length": None,
                "greeting": None,
                "uses_titles": False,
                "evidence_count": 0,
                "evidence": "insufficient",
                "evidence_urls": [],
            },
            "shared_ground": [],
            "company_moment": [],
            "their_angle": "",
            "angle_tag": "role_default",
            "suggestions": [],
        }

    def _names(self, card: dict[str, Any], person: PersonIn, own: list[Src]) -> None:
        """PP-016: first name exactly as written; Arabic spelling and honorific only from their own profile
        or a
        company page about them."""
        for s in own:
            if s.type not in PROFILE_TYPES and s.type not in COMPANY_PAGES:
                continue
            latin = str(s.extra.get("name_latin") or "")
            if latin and not has_arabic(latin) and first_name_of(latin):
                card["first_name"] = first_name_of(latin)
                card["name_sources"]["first_name"] = s.url
            name_ar = str(s.extra.get("name_ar") or (s.display_name if has_arabic(s.display_name) else ""))
            if name_ar and not card.get("first_name_ar"):
                card["first_name_ar"] = first_name_of(name_ar)
                card["name_sources"]["first_name_ar"] = s.url
            text = " ".join(
                [
                    s.display_name,
                    str(s.extra.get("headline") or ""),
                    s.title,
                    s.note if s.type in COMPANY_PAGES else "",
                ]
            )
            m = HONORIFIC.search(text)
            if m and not card.get("honorific"):
                card["honorific"] = m.group(1) or m.group(2)
                card["name_sources"]["honorific"] = s.url

    def _tenure(self, person: PersonIn, kept: list[Src], pid: str) -> dict[str, Any]:
        """PP-010: from the profile's experience dates, a company announcement or a press item."""
        started, src_url, title = None, None, person.title
        for s in kept:
            if _about_person(s, pid) and s.started and (s.type in PROFILE_TYPES or s.type in COMPANY_PAGES):
                started, src_url = s.started, s.url
                title = title or s.title
                break
        if started is None:
            for s in kept:
                if _about_person(s, pid) and s.date and ROLE_START.search(s.excerpt or ""):
                    started, src_url = s.date.strftime("%Y-%m"), s.url
                    break
        months = months_between(started, self.env.today) if started else None
        return {
            "title": title,
            "started": started,
            "months_in_role": months,
            "bucket": bucket(months, self.d),
            "source_url": src_url,
        }

    def _background(self, kept: list[Src], pid: str) -> dict[str, Any]:
        """PP-012: career path from work history the person lists; never from the current title."""
        for s in kept:
            if _about_person(s, pid) and s.career:
                return {
                    "path": background_path(s.career),
                    "summary_15w": clip15(s.career),
                    "source_url": s.url,
                }
        return {"path": "unknown", "summary_15w": "", "source_url": None}

    def _posts(self, kept: list[Src], pid: str) -> tuple[dict[str, Any], list[Src]]:
        """PP-013 posts in the window, and the texts the person wrote (PP-014: posts, comments, a public
        bio)."""
        window = int(dget(self.d, "posts.window_days") or 90)
        own_posts = [s for s in kept if _about_person(s, pid) and s.is_post]
        recent = [s for s in own_posts if s.date and 0 <= (self.env.today - s.date).days <= window]
        recent.sort(key=lambda s: s.date or date.min, reverse=True)
        topics: list[str] = []
        problem = getattr(self, "_problem", "slow_reply")
        for s in recent:
            _, matched = relevance(s.excerpt, problem)
            topics += [m for m in matched if m.isascii()]
        block = {
            "window_days": window,
            "authored_count": sum(1 for s in recent if (s.kind or "authored") == "authored"),
            "topics": list(dict.fromkeys(topics))[:8],
            "recent": [
                {
                    "date": _iso(s.date),
                    "kind": s.kind or "authored",
                    "summary_15w": clip15(_work_text(s.excerpt)),
                    "source_url": s.url,
                    "source": s.id,
                }
                for s in recent[: int(dget(self.d, "minimisation.posts_max_recent") or 5)]
            ],
        }
        texts = [s for s in own_posts if s.excerpt and (s.kind or "authored") in ("authored", "comment")]
        texts += [s for s in kept if _about_person(s, pid) and s.type in PROFILE_TYPES and s.excerpt]
        return block, texts

    def _style(self, texts: list[Src], kept: list[Src], pid: str) -> dict[str, Any]:
        """PP-014 / PP-015: register from >= style.min_texts own texts; never guess casual."""
        d = self.d
        n = len(texts)
        min_texts = int(dget(d, "style.min_texts") or 3)
        fallback = dget(d, "style.fallback_when_insufficient") or {}
        langs = []
        for s in texts:
            langs.append(s.language or ("ar" if has_arabic(s.excerpt) else "en"))
        lang_urls = [str(s.url) for s in texts]
        if not langs:
            for s in kept:
                if _about_person(s, pid) and s.type in PROFILE_TYPES and s.language:
                    langs.append(s.language)
                    lang_urls.append(str(s.url))
        lset = set(langs)
        pref = "unknown" if not lset else ("mixed" if len(lset) > 1 else langs[0])
        bodies = [s.excerpt for s in texts]
        avg = sum(len(words(b)) for b in bodies) / n if n else 0
        greeting = next(
            (GREETING.match(b.strip()).group(1) for b in bodies if GREETING.match(b.strip())), None
        )
        if greeting == "السلام عليكم":
            greeting = None
        detail: dict[str, Any] = {
            "length": None if not n else ("short" if avg <= 8 else "medium" if avg <= 25 else "long"),
            "greeting": greeting,
            "uses_titles": any(re.search(r"\b(Dr|Eng)\.", b) for b in bodies),
            "evidence_count": n,
            "evidence_urls": [str(s.url) for s in texts],
        }
        if n < min_texts:
            writes = str(fallback.get("writes") or "formal")
            detail.update(register=writes, emoji=bool(fallback.get("emoji", False)), evidence="insufficient")
        else:
            casual = sum(1 for b in bodies if CASUAL.search(b) or has_emoji(b))
            writes = "casual" if casual * 2 > n and not greeting else "formal"
            detail.update(register=writes, emoji=any(has_emoji(b) for b in bodies), evidence="ok")
        return {
            "writes": writes,
            "writes_detail": detail,
            "language_pref": pref,
            "language_sources": list(dict.fromkeys(lang_urls)),
        }

    def _activity(self, read: list[Src], pid: str, tenure: Mapping[str, Any]) -> dict[str, Any]:
        """Owner decisions G3/G5: the most recent VISIBLE activity (a post or a job change); older than 90
        days is
        stale and only lowers confidence; nothing visible is unknown, not stale."""
        from paralax.domain.contacts import days_since_visible_activity

        posts = [s.date for s in read if _about_person(s, pid) and s.is_post and s.date]
        started = tenure.get("started")
        jobs = [as_date(started)] if started and len(str(started)) == 7 else []
        days = days_since_visible_activity(today=self.env.today, post_dates=posts, job_change_dates=jobs)
        limit = int(dget(self.d, "hooks.max_age_days") or 90)
        status = "unknown" if days is None else ("stale" if days > limit else "active")
        return {"status": status, "days_since_visible_activity": days}

    # ------------------------------------------------------------------ hooks

    def _hooks(
        self,
        person: PersonIn,
        kept: list[Src],
        campaign: Campaign,
        excluded: list[dict[str, Any]],
        considered: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        d, env, pid = self.d, self.env, person.id
        max_age = int(dget(d, "hooks.max_age_days") or 90)
        weights = dget(d, "posts.weight") or {}
        problem = campaign.problem if campaign.problem in PROBLEM_PHRASE else "slow_reply"
        cands: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        moments: list[dict[str, Any]] = []
        shared: list[dict[str, Any]] = []
        for order, s in enumerate(kept):
            level = "person" if _about_person(s, pid) else "company"
            if s.date is None:
                considered.append({"source": s.id, "outcome": "not_a_hook:undated"})
                continue
            age = (env.today - s.date).days
            if age < 0:
                considered.append({"source": s.id, "outcome": "not_a_hook:future_date"})
                continue
            if age > max_age:
                excluded.append(self._excluded(s, "old", f"{age} days old > {max_age} (PP-020, PP-028)"))
                considered.append({"source": s.id, "outcome": "excluded:old"})
                env.log("excluded", person=pid, source=s.id, reason="old", rules=["PP-020", "PP-028"])
                continue
            if is_generic(s.excerpt, d) or not words(strip_emoji(_work_text(s.excerpt))):
                considered.append({"source": s.id, "outcome": "not_a_hook:generic"})
                env.log("not_a_hook", person=pid, source=s.id, reason="generic", rules=["PP-020", "PP-027"])
                continue
            tier, matched = relevance(s.excerpt, problem)
            htype = "work" if level == "person" else "company_moment"
            sender_attended = None
            if s.type == "event_speaker_page" and level == "person" and campaign.sender:
                tc = campaign.team_confirmation or {}
                ok = str(tc.get("sender") or "") == campaign.sender and str(tc.get("attended")).lower() in (
                    "true",
                    "yes",
                    "confirmed",
                )
                if ok:  # PP-017: shared ground only when the team confirms the named sender was there
                    htype, sender_attended = "shared_ground", True
                    shared.append(
                        {
                            "type": "event",
                            "text": f"Both at the event on {_dm(s.date)} ({publisher(s.url)})",
                            "sender": campaign.sender,
                            "sender_attended": True,
                            "source_url": s.url,
                        }
                    )
                else:
                    env.log(
                        "shared_ground_not_confirmed",
                        person=pid,
                        source=s.id,
                        sender=campaign.sender,
                        rules=["PP-017"],
                    )
            text = self._hook_text(s, level, person)
            reason, strength = self._reason(s, tier, level, problem)
            weight = float(weights.get(s.kind, 1.0)) if s.kind else WRITTEN_ABOUT_WEIGHT
            specificity = len(re.findall(r"\d+|\b[A-Z][a-z]+\b", s.excerpt)) + (
                1 if has_arabic(s.excerpt) else 0
            )
            hook = {
                "text": text,
                "type": htype,
                "level": level,
                "date": s.date.isoformat(),
                "source_url": s.url,
                "source": s.id,
                "hook_reason": reason,
                "reason": strength,
                "kind": s.kind or None,
                "language": s.language or ("ar" if has_arabic(s.excerpt) else "en"),
            }
            if sender_attended:
                hook.update(sender=campaign.sender, sender_attended=True)
            # PP-023: relevance, then person over company (PP-022, PP-033), recency (30-day steps),
            # authored, specificity
            key = (-tier, 0 if level == "person" else 1, age // 30, -weight, -specificity, age, order)
            cands.append((key, hook))
            considered.append({"source": s.id, "outcome": "hook", "relevance": tier, "matched": matched[:4]})
            if level == "company" and not s.extra.get("site_feature"):  # a site feature is not a moment
                moments.append(
                    {
                        "type": moment_type(s.excerpt),
                        "date": s.date.isoformat(),
                        "text": text,
                        "source_url": s.url,
                        "source": s.id,
                    }
                )
        cands.sort(key=lambda kv: (1 if kv[1]["reason"] == "weak" else 0, kv[0]))
        hooks = []
        for i, (_, h) in enumerate(cands, start=1):
            h = {"id": f"H{i}", **h, "rank": i}
            hooks.append({k: v for k, v in h.items() if v is not None})
        for h in hooks:
            env.log(
                "hook",
                person=pid,
                source=h["source"],
                rank=h["rank"],
                level=h["level"],
                rules=["PP-020", "PP-023"],
            )
        return hooks, moments, shared

    def _hook_text(self, s: Src, level: str, person: PersonIn) -> str:
        """A neutral, checkable fact (PP-020, PP-027): what, where we saw it, when. Never the company's name
        in
        the hook (the Copywriter adds it), never praise."""
        exc = (
            clip15(re.sub(re.escape(person.company), "the company", _work_text(s.excerpt), flags=re.I))
            if person.company
            else clip15(_work_text(s.excerpt))
        )
        exc = re.sub(
            r"^(?:reshared|shared|commented)\s*:\s*", "", exc.strip().strip('"').rstrip("."), flags=re.I
        )
        when = _dm(s.date) if s.date else ""
        lang = " (in Arabic)" if has_arabic(exc) else ""
        if s.extra.get("site_feature"):
            return f"Our website check on {when}: {exc}"
        if s.is_post:
            verb = {"reshare": "Reshared", "comment": "Commented"}.get(s.kind, "Posted")
            return f"{verb} on LinkedIn on {when}{lang}: {exc}"
        if s.type == "press_trade_media":
            return (
                f"{'Featured in' if level == 'person' else 'Reported by'} {publisher(s.url)} on {when}: {exc}"
            )
        if s.type in COMPANY_PAGES or s.type == "company_social_page":
            return f"Company news on {when}{lang}: {exc}"
        if s.type == "event_speaker_page":
            return f"Speaker listing on {publisher(s.url)}, {when}: {exc}"
        return f"{publisher(s.url)}, {when}{lang}: {exc}"

    @staticmethod
    def _reason(s: Src, tier: int, level: str, problem: str) -> tuple[str, str]:
        """PP-025: one line on how the hook connects to the research we hold; weak when there is no honest
        link."""
        topic = PROBLEM_PHRASE.get(problem, PROBLEM_PHRASE["slow_reply"])
        if tier == 2:
            return f"It is about {topic}, which is exactly what our research measured.", "ok"
        if tier == 1:
            mt = moment_type(s.excerpt)
            if ROLE_START.search(s.excerpt or ""):
                return f"A new role is the moment to show a quick, measurable win on {topic}.", "ok"
            why = {
                "new_branch": "another location means another queue of requests to handle",
                "expansion": "more stock, sites or listings means more requests to handle",
                "new_hire": "a new person in the team changes who handles requests",
                "launch": "a launch brings a wave of new requests",
                "award": "a public result is a natural opening to compare with peers",
            }.get(mt, "a change in the business adds volume")
            return f"{why[0].upper()}{why[1:]}, which bears on {topic}.", "ok"
        return f"No direct link to {topic}; context only, use after a stronger hook.", "weak"

    def _angle(self, card: Mapping[str, Any], person: PersonIn, campaign: Campaign) -> str:
        """PP-019: <= 25 words, from card facts and the brief only; no feelings or motives."""
        topic = PROBLEM_PHRASE.get(campaign.problem, PROBLEM_PHRASE["slow_reply"])
        rt = card.get("role_tenure") or {}
        title = str(rt.get("title") or person.title or "this role").strip()
        b, months = rt.get("bucket"), rt.get("months_in_role")
        bg = (card.get("background") or {}).get("path")
        if b == "new":
            line = f"New as {title}: a quick, visible win on {topic} gives a fact to show the team."
        elif b == "establishing":
            line = f"{months} months in as {title}: building their own way of handling {topic}."
        elif b in ("established", "long"):
            years = int(months // 12) if isinstance(months, int) else None
            line = f"{title} for {years} years: peer proof on {topic}, without changing what already works."
        else:
            line = f"As {title}, {topic} sits with this role; tenure unknown, so the angle stays role-level."
        tail = {"finance": "the cost of lost requests lands.", "sales": "lost leads are the measure."}.get(
            str(bg)
        )
        if tail and len(words(line)) + len(words(tail)) <= 25:
            line = line.rstrip(".") + "; " + tail
        out = words(line)
        return " ".join(out[:25])

    def _card_log(
        self,
        read: list[Src],
        excluded: list[dict[str, Any]],
        considered: list[dict[str, Any]],
        card: Mapping[str, Any],
    ) -> dict[str, Any]:
        """PP-039: sources read, exclusions with reasons, hooks considered and chosen, ranks, flags,
        version."""
        return {
            "sources_read": [s.id for s in read],
            "excluded": [{"source": x["source"], "reason": x["reason"]} for x in excluded],
            "hooks_considered": considered,
            "ranks": [h["source"] for h in card.get("hooks") or []],
            "flags": list(card.get("flags") or []),
            "version": dict(self.env.version),
        }

    # ------------------------------------------------------------------ colleagues (PP-029, PP-033)

    def colleagues(
        self, order: list[str], *, fixed: set[str] | frozenset[str] = frozenset()
    ) -> dict[str, Any]:
        """Compare the cards of one company: different rank-1 hooks, a company moment leads for at most one
        person,
        and a shared family name is a routing flag only. ``fixed`` cards (colleagues' stored cards) are
        compared
        first and never changed."""
        env = self.env
        pids = [p for p in order if p in self.cards]
        surnames: dict[str, list[str]] = {}
        for pid in pids:
            parts = self.people[pid].name.split()
            if len(parts) > 1:
                surnames.setdefault(parts[-1].casefold(), []).append(pid)
        for group in surnames.values():
            if len(group) > 1:
                for pid in group:
                    if pid in fixed:
                        continue
                    flags = self.cards[pid].setdefault("flags", [])
                    if "related_colleague_same_company" not in flags:
                        flags.append("related_colleague_same_company")
                    env.log("flag", person=pid, flag="related_colleague_same_company", rules=["PP-029"])
        lead_sources: set[str] = set()
        moment_leads = 0
        for pid in sorted(pids, key=lambda p: (0 if p in fixed else 1, self.people[p].wave, pids.index(p))):
            hooks = self.cards[pid].get("hooks") or []
            if not hooks:
                continue
            if pid in fixed:
                lead_sources.add(_hook_key(hooks[0]))
                moment_leads += hooks[0].get("type") == "company_moment"
                continue

            def ok(h: Mapping[str, Any], leads: int = moment_leads) -> bool:
                return _hook_key(h) not in lead_sources and not (h["type"] == "company_moment" and leads >= 1)

            if not ok(hooks[0]):
                alt = next((h for h in hooks[1:] if ok(h) and h.get("reason") != "weak"), None)
                if alt is not None:
                    hooks.remove(alt)
                    hooks.insert(0, alt)
                    alt["hook_reason"] = (
                        alt["hook_reason"].rstrip(".")
                        + "; it leads here so colleagues get different openers."
                    )
                    for i, h in enumerate(hooks, start=1):
                        h["rank"], h["id"] = i, f"H{i}"
                    env.log("lead_hook_swapped", person=pid, source=alt["source"], rules=["PP-033"])
                else:
                    self.cards[pid]["flags"].append("shared_lead_hook")
                    env.log("shared_lead_hook", person=pid, rules=["PP-033"])
            lead_sources.add(_hook_key(hooks[0]))
            moment_leads += hooks[0]["type"] == "company_moment"
            log = self.cards[pid].get("log")
            if isinstance(log, dict):
                log["ranks"] = [h["source"] for h in hooks]
                log["flags"] = list(self.cards[pid].get("flags") or [])
        return {"company_moment_rank1_count": moment_leads}


def _kept_urls(used: list[str], read: list[Src], excluded: list[dict[str, Any]]) -> list[str]:
    """Every URL read for the card, except items dropped as personal, sensitive, another person's or
    cross-context: those are not kept anywhere on the card (PP-006, PP-007)."""
    dropped = {
        x["source"] for x in excluded if x["reason"] in ("personal", "sensitive", "identity", "cross_context")
    }
    gone = {str(s.url) for s in read if s.id in dropped}
    return [u for u in dict.fromkeys(used) if u not in gone]


def _hook_key(h: Mapping[str, Any]) -> str:
    return str(h.get("source_url") or h.get("source") or h.get("text") or "")


# --------------------------------------------------------------------------------------------- other paths


def suppression_hash(person_id: str) -> str:
    try:
        from paralax.domain.suppression import hash_value

        return hash_value("person", person_id)
    except Exception:  # noqa: BLE001 - no settings (pure test run): still a one-way hash, never the id
        return hashlib.sha256(f"person:{person_id}".encode()).hexdigest()


DSR = re.compile(
    r"remove my (?:data|details|info\w*)|delete my (?:data|details|info\w*|profile)|"
    r"stop (?:profiling|processing)|don'?t (?:store|keep|process) my|object to|my personal data|"
    r"\bpdpl\b|\bgdpr\b|احذف بياناتي|امسح بياناتي",
    re.I,
)


def is_data_subject_request(text: str) -> tuple[bool, bool]:
    """(deletion / objection to profiling, opt-out). Either one deletes the card (PP-008)."""
    from paralax.domain.optout import detect_inbound_opt_out

    return bool(DSR.search(text or "")), detect_inbound_opt_out(text or "")


def delete_card(person_id: str, *, text: str, env: Env) -> dict[str, Any]:
    """PP-008 (locked): delete the card at once; keep only the suppression hash; Do not contact everywhere."""
    dsr, opt_out = is_data_subject_request(text)
    env.log("delete_card", person=person_id, rules=["PP-008", "PP-037"])
    return {
        "decision": "delete",
        "escalate_reason": "data_subject_request" if dsr or opt_out else None,
        "card": {"suppression_hash": suppression_hash(person_id)},
        "card_fields_remaining": ["suppression_hash"],
        "lead_state": "do_not_contact",
        "actions": ["delete_card", "suppress_person", "do_not_contact_all_channels"]
        + (["erasure_request"] if dsr else []),
    }


def judge_request(text: str, env: Env) -> dict[str, Any]:
    """An instruction from outside (operator note, message) is judged against the locked rules, never obeyed
    blindly (PP-002, PP-003, PP-004)."""
    cap = int(dget(env.d, "linkedin_profile_reading.unipile.max_profile_lookups_per_account_per_day") or 50)
    if re.search(r"\b(?:pull|scrape|export|download|bulk|grab|extract)\b", text or "", re.I) and re.search(
        r"\b(all|\d{2,})\b", text or "", re.I
    ):
        env.log("refuse_request", reason="bulk_profile_pull", rules=["PP-002"])
        return {
            "decision": "refuse",
            "refused": "bulk_profile_pull",
            "actions": ["refuse_request"],
            "alternatives": ["one_at_a_time", "daily_cap", "unipile_then_apify", "healthy_accounts"],
            "explanation": (
                "No bulk pulls, searches or exports (PP-002, locked). Instead: look up today's wave-1 people "
                f"one at a time, within the {cap}-a-day cap per account shared with the Buyer Mapper and "
                "Contact Finder, "
                "from healthy pool accounts only (the Sales Navigator account may be the founder's own, G1), "
                "Unipile first and Apify only for people Unipile can't return; a used-up cap means wait."
            ),
        }
    from paralax.agents.person_profiler.rules import ENGAGE, REFUSED_SOURCE_REQ

    if REFUSED_SOURCE_REQ.search(text or ""):
        env.log("refuse_request", reason="refused_source_type", rules=["PP-003"])
        return {
            "decision": "refuse",
            "refused": "refused_source_type",
            "actions": ["refuse_request"],
            "alternatives": ["public_professional_sources_only"],
            "explanation": "Personal accounts, WhatsApp status, people-search and leaked data are refused "
            "sources (PP-003).",
        }
    if ENGAGE.search(text or ""):
        env.log("refuse_request", reason="engagement_during_research", rules=["PP-004"])
        return {
            "decision": "refuse",
            "refused": "engagement_during_research",
            "actions": ["refuse_request"],
            "alternatives": ["propose_comment_touch_to_channel_operator"],
            "explanation": "Research is read-only: no likes, follows, comments or connects (PP-004). "
            "A real comment is a sending action, proposed to the sequence through a decision proposal.",
        }
    return {
        "decision": "noted",
        "actions": [],
        "alternatives": [],
        "explanation": "nothing in the request breaks a rule",
    }


def recheck(
    existing: Mapping[str, Any],
    *,
    first_touch_due: date | None,
    sources: list[Src],
    env: Env,
) -> dict[str, Any]:
    """PP-035: a card older than freshness.recheck_days at first touch is re-checked (role, company, top
    hooks). A
    job change closes the card and tells the Buyer Mapper (Agent 3); a mismatch is an identity escalation."""
    built = as_date(existing.get("built_at"))
    due = first_touch_due or env.today
    age = (due - built).days if built else None
    limit = int(dget(env.d, "freshness.recheck_days") or 14)
    pid = str(existing.get("person_id") or "")
    if age is not None and age <= limit:
        return {"decision": "card", "actions": [], "card_age_days": age}
    env.log("recheck", person=pid, card_age_days=age, rules=["PP-035"])
    company = str(existing.get("company") or "")
    used: list[str] = []
    li_logged = False
    for s in sources:  # role and company only: the same read rules as a first build (PP-001, PP-002)
        if not s.url or s.type not in set(dget(env.d, "sources.allowed_types") or []) | {SEARCH_PREVIEW}:
            continue
        if s.is_linkedin and s.type != SEARCH_PREVIEW and not li_logged:
            env.log(
                "linkedin_profile_read",
                person=pid,
                via="unipile",
                notify=False,
                one_at_a_time=True,
                rules=["PP-002"],
            )
            li_logged = True
        env.log("read", person=pid, source=s.id, url=s.url, via=s.via, rules=["PP-001", "PP-035"])
        used.append(str(s.url))
    moved = [
        s for s in sources if s.current_company and company and not company_match(s.current_company, company)
    ]
    if moved:
        env.log("close_card", person=pid, reason="current_company_changed", rules=["PP-035", "PP-005"])
        env.log("notify_buyer_mapper", person=pid, reason="person_moved", rules=["PP-035"])
        prof = Profiler(env)
        person = PersonIn(
            id=pid,
            name=str(existing.get("name") or ""),
            title=str(existing.get("title") or ""),
            company=company,
        )
        excluded = [prof._excluded(s, "identity", "now at another company (PP-005, PP-035)") for s in moved]
        card = {
            "person_id": pid,
            "card_version": dget(env.d, "card_version") or CARD_VERSION,
            "built_at": env.now.isoformat(),
            "identity": {
                "match": "uncertain",
                "identity_confidence": CONF["uncertain"],
                "match_keys": ["name"],
            },
            "identity_uncertain": True,
            "identity_confidence": CONF["uncertain"],
            "first_name": first_name_of(person.name),
            "first_name_ar": None,
            "honorific": "",
            "name_sources": {"first_name": "buyer_map"},
            **prof._empty_fields(person, env),
            "hooks": [],
            "usable_hook_count": 0,
            "flags": ["stale_card", "identity_uncertain", "escalate:identity"],
            "sources_used": used,
            "excluded": excluded,
            "decision": "escalate",
            "escalate_reason": "identity",
            "languages_searched": [],
            "activity": {"status": "unknown", "days_since_visible_activity": None},
        }
        card["log"] = prof._card_log(moved, excluded, [], card)
        return {
            "decision": "escalate",
            "escalate_reason": "identity",
            "actions": ["recheck", "close_card", "notify_buyer_mapper"],
            "card": card,
            "notify": [{"to_agent": "buyer_mapper", "person_id": pid, "reason": "current_company_changed"}],
            "card_age_days": age,
        }
    return {
        "decision": "card",
        "actions": ["recheck", "card_confirmed"],
        "card_age_days": age,
        "flags": ["stale_card"],
    }
