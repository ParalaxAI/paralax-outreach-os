"""Ranking criteria and the fit check (QL-039): how the Qualifier filters and orders companies inside the
locked P1/P2/P3 rules, and how it explains that in its chat.

- **Criteria per campaign.** ``must_haves`` (a company that clearly fails one is excluded as ``not_a_fit``)
  and ``preferences`` (more met = higher inside its priority). The LLM drafts them once per campaign from the
  approved brief and industry knowledge; the owner's own words (brief ``limits.good_target``) come first and
  are never dropped. Stored on ``Campaign.options["ranking_criteria"]`` (``services.ranking_criteria``).
- **Basic checks, always on.** Still trading (deterministic, from evidence), plus the QL-003 exclusions that
  already exist (country, do-not-target, existing client).
- **Judged from evidence.** Per company and criterion: ``meets`` / ``fails`` / ``unknown``. The LLM judges,
  the code keeps a ``meets`` or ``fails`` only when it cites a known evidence id or quotes a page verbatim;
  anything else is ``unknown``, and unknown is never a fail (QL-004, QL-030).

The LLM does judgement only; counting, exclusion and ordering are deterministic.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

MUST, PREF = "must_have", "preference"
VERDICTS = ("meets", "fails", "unknown")
MAX_TEXT = 160  # one criterion, as stored
MAX_OWNER_TEXT = 300  # one item of the owner's own words (never shortened further)
MAX_OWNER_ITEMS = 8
MAX_WHY_WORDS = 20
PAGE_CHARS = 4000  # prompt-size guard per page for the fit judge (technical)
SIGNAL_CHARS = 300

# signal_type -> plain words for the chat line ("big (395 listings)")
UNIT_WORDS = {
    "listings_count": "listings",
    "branch_count": "branches",
    "store_count": "stores",
    "agents_listed": "agents listed",
    "active_listings": "active listings",
    "practitioners_listed": "practitioners listed",
    "headcount": "staff",
    "fleet_listed": "cars in the fleet",
    "fleet_count": "cars in the fleet",
    "room_count": "rooms",
    "project_count": "projects shown",
    "review_count": "reviews",
}
SIZE_WORDS = {3: "very big", 2: "big", 1: "small", 0: "size unknown"}
EXCLUDED_WORDS = {
    "do_not_target": "on the brief's never-contact list",
    "existing_client": "already a client",
    "closed": "the business has closed",
    "outside_geography": "outside the target country",
}


# ----------------------------------------------------------------------------------------- LLM schemas


class DraftCriterion(BaseModel):
    text: str = Field(description="a short plain phrase, at most 12 words, e.g. '3- or 4-star hotel'")
    evidence: str = Field("", description="what public evidence would show it, at most 20 words")


class OwnerItem(BaseModel):
    index: int = Field(description="the owner item's number as listed")
    kind: Literal["must_have", "preference"]
    evidence: str = Field("", description="what public evidence would show it, at most 20 words")


class DraftCriteria(BaseModel):
    owner_items: list[OwnerItem] = Field(default_factory=list)
    must_haves: list[DraftCriterion] = Field(default_factory=list)
    preferences: list[DraftCriterion] = Field(default_factory=list)
    how_judged: str = ""


class CriterionVerdict(BaseModel):
    index: int = Field(description="the criterion's number as listed")
    verdict: Literal["meets", "fails", "unknown"]
    evidence_ids: list[str] = Field(default_factory=list, description="ids of the evidence items relied on")
    excerpt: str = Field("", description="exact words from one page that show it (optional)")
    source_url: str = Field("", description="the URL of the page the excerpt is from")
    why: str = Field("", description="at most 20 plain words, no ids")


class FitJudgement(BaseModel):
    items: list[CriterionVerdict] = Field(default_factory=list)
    closed_excerpt: str = Field(
        "", description="exact words from a page saying the business has closed for good; else empty"
    )
    closed_source_url: str = ""


# ----------------------------------------------------------------------------------------- helpers


def _flat(text: Any) -> str:
    return " ".join(str(text or "").casefold().split())


def _clip_words(text: str, n: int) -> str:
    words = str(text or "").split()
    return " ".join(words[:n]) + (" ..." if len(words) > n else "")


def _plain(text: str, ids: Sequence[str]) -> str:
    """The judge's note in plain words: no evidence ids, no brackets left behind, at most 20 words."""
    out = str(text or "")
    for i in sorted({str(x) for x in ids if x}, key=len, reverse=True):
        out = re.sub(rf"\b{re.escape(i)}\b", "", out)
    out = re.sub(r"\(\s*[,;]*\s*\)|\[\s*[,;]*\s*\]", "", out)
    out = re.sub(r"\s+([,.;:])", r"\1", " ".join(out.split()))
    return _clip_words(out.strip(" ,;:"), MAX_WHY_WORDS)


def citable(signals: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Evidence a fit verdict may cite: it has an id and is traceable (a source URL or a stored finding)."""
    return [s for s in signals if s.get("id") and (s.get("source_url") or s.get("finding_id"))]


def owner_items(text: str) -> list[str]:
    """The owner's "What makes a good target?" words, one item per line (or per ';' / bullet)."""
    parts = re.split(r"[\n;]+|(?:^|\s)[-*•]\s+", str(text or ""))
    out: list[str] = []
    seen: set[str] = set()
    for p in parts:
        t = " ".join(p.split()).strip(" -*•.,")
        if t and _flat(t) not in seen:
            seen.add(_flat(t))
            out.append(t[:MAX_OWNER_TEXT])
    return out[:MAX_OWNER_ITEMS]


def criteria_list(criteria: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Every criterion in one numbered list: must-haves first, then preferences."""
    if not criteria:
        return []
    out = []
    for kind, key in ((MUST, "must_haves"), (PREF, "preferences")):
        for c in criteria.get(key) or []:
            if isinstance(c, Mapping) and str(c.get("text") or "").strip():
                out.append(
                    {"kind": kind, "text": str(c["text"]).strip(), "evidence": str(c.get("evidence") or "")}
                )
    return out


def build_criteria(
    owner_text: str,
    draft: DraftCriteria | None,
    *,
    max_per_kind: int,
    drafted_at: str,
    brief_version: int | None,
) -> dict[str, Any]:
    """Owner items first (in the kind the drafter gave them, must-have when it gave none), then the drafter's
    own items, de-duplicated, capped at ``max_per_kind`` each (owner items are never dropped by the cap)."""
    items = owner_items(owner_text)
    labels = {o.index: o for o in (draft.owner_items if draft else [])}
    lists: dict[str, list[dict[str, str]]] = {MUST: [], PREF: []}
    seen: set[str] = set()
    for i, text in enumerate(items, 1):
        lab = labels.get(i)
        kind = lab.kind if lab is not None else MUST
        lists[kind].append(
            {"text": text, "evidence": (lab.evidence if lab else "")[:MAX_TEXT], "by": "owner"}
        )
        seen.add(_flat(text))
    if draft is not None:
        for kind, rows in ((MUST, draft.must_haves), (PREF, draft.preferences)):
            for c in rows:
                t = " ".join(str(c.text or "").split())[:MAX_TEXT]
                if not t or _flat(t) in seen or len(lists[kind]) >= max(max_per_kind, 0):
                    continue
                seen.add(_flat(t))
                lists[kind].append({"text": t, "evidence": str(c.evidence or "")[:MAX_TEXT], "by": "ai"})
    return {
        "must_haves": lists[MUST],
        "preferences": lists[PREF],
        "drafted_at": drafted_at,
        "source": "drafted",
        "ai_drafted": draft is not None,
        "owner_words": str(owner_text or "").strip(),
        "brief_version": brief_version,
    }


# ----------------------------------------------------------------------------------------- prompts


def draft_prompt(brief: Mapping[str, Any], industry: str, owner: list[str], max_per_kind: int) -> str:
    owner_block = "\n".join(f"{i}. {t}" for i, t in enumerate(owner, 1)) if owner else "(none given)"
    return (
        f"Campaign brief.\n- Problem we solve: {brief.get('direction') or ''}"
        f"\n- Offer: {brief.get('offer') or ''}"
        f"\n- Geography: {brief.get('geography') or ''}\n- Industry being qualified: "
        f"{industry.replace('_', ' ') or 'unknown'}\n"
        f"The owner's own words on what makes a good target (numbered):\n{owner_block}\n\n"
        "Write the criteria that decide which companies in this campaign are worth contacting (QL-039). "
        "must_haves: a company that clearly fails one is dropped as not a fit (e.g. '3- or 4-star hotel', "
        "'sells used cars'). preferences: what makes one company a better target than another, used only to "
        "order companies inside a priority (e.g. '50-200 rooms', 'independent, not part of a big chain'). "
        f"Use the brief and what you know about this industry. At most {max_per_kind} of each, each a short "
        "plain phrase that public evidence (the company's website, a listing, reviews) could show, with "
        "`evidence` saying what would show it. For each owner item return owner_items {index, kind, "
        "evidence}; do not repeat an owner item in your own lists. Do not add criteria for size, hiring or "
        "buying signals (scored separately), still trading, the country, the never-contact list or existing "
        "clients (always checked). Never budget, authority or the buying process (QL-037)."
    )


def fit_prompt(
    company: Mapping[str, Any],
    criteria: list[dict[str, Any]],
    signals: Sequence[Mapping[str, Any]],
    pages: Sequence[Mapping[str, Any]],
) -> str:
    crit = "\n".join(
        f"{i}. [{'must-have' if c['kind'] == MUST else 'preference'}] {c['text']}"
        + (f" (evidence that would show it: {c['evidence']})" if c.get("evidence") else "")
        for i, c in enumerate(criteria, 1)
    )
    sig_lines = []
    for s in citable(signals):
        body = s.get("excerpt") or s.get("title") or ""
        if s.get("value") is not None and str(s.get("value")) not in str(body):
            body = f"{body} (value {s.get('value')})".strip()
        sig_lines.append(f"- {s['id']} [{s.get('signal_type')}] {str(body)[:SIGNAL_CHARS]}")
    page_block = "\n\n".join(
        f"=== {p.get('kind')} page: {p.get('url')}\n{str(p.get('text') or '')[:PAGE_CHARS]}" for p in pages
    )
    return (
        f"Company: {company.get('name') or ''}"
        + (f" ({company.get('emirate')})" if company.get("emirate") else "")
        + f"\nCriteria (numbered):\n{crit}\n\nEvidence items (cite by id):\n"
        + ("\n".join(sig_lines) or "(none)")
        + f"\n\nPages (you may quote their exact words, with the page URL):\n{page_block or '(none)'}\n\n"
        "For every criterion give a verdict: meets, fails or unknown. Say meets or fails ONLY when an "
        "evidence id or an exact quote from one of the pages shows it; otherwise unknown. No evidence is "
        "unknown, never fails (QL-030). Judge evidence, not reputation (QL-029). `why`: at most 20 plain "
        "words, no ids. If a page says in so many words that the business has closed for good, quote it in "
        "closed_excerpt with its URL; otherwise leave it empty."
    )


# ----------------------------------------------------------------------------------------- the verdicts


def summarize(entries: list[dict[str, Any]]) -> dict[str, Any]:
    must = [e for e in entries if e["kind"] == MUST]
    pref = [e for e in entries if e["kind"] == PREF]
    return {
        "criteria": entries,
        "must_fail": [e["text"] for e in must if e["verdict"] == "fails"],
        "must_met": sum(1 for e in must if e["verdict"] == "meets"),
        "must_unknown": sum(1 for e in must if e["verdict"] == "unknown"),
        "must_total": len(must),
        "preferences_met": sum(1 for e in pref if e["verdict"] == "meets"),
        "preferences_total": len(pref),
    }


def judge_fit_verdicts(
    criteria: list[dict[str, Any]],
    judgement: FitJudgement | None,
    signals: Sequence[Mapping[str, Any]],
    pages: Sequence[Mapping[str, Any]],
    *,
    observed_at: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
    """Keep only verdicts backed by evidence. Returns (entries, new evidence items for quoted page words,
    the closed quote as an evidence item or None)."""
    known = {str(s.get("id")): s for s in citable(signals)}
    texts = {str(p.get("url")): _flat(p.get("text")) for p in pages if p.get("url")}
    extra: list[dict[str, Any]] = []
    all_ids = [str(s.get("id")) for s in signals if s.get("id")]

    def quoted(url: str, excerpt: str) -> dict[str, Any] | None:
        ex = _flat(excerpt)
        if not ex or url not in texts or ex not in texts[url]:
            return None
        for e in extra:  # the same quote twice is one evidence item
            if e["source_url"] == url and _flat(e["excerpt"]) == ex:
                return e
        e = {
            "id": f"FIT{len(extra) + 1}",
            "signal_type": "fit_excerpt",
            "excerpt": " ".join(excerpt.split())[:2000],
            "source_url": url,
            "observed_at": observed_at,
            "match_key": "page read for the fit check",
        }
        extra.append(e)
        return e

    by_index = {j.index: j for j in (judgement.items if judgement else [])}
    entries: list[dict[str, Any]] = []
    for i, c in enumerate(criteria, 1):
        j = by_index.get(i)
        verdict, ids, why = "unknown", [], ""
        if j is not None:
            why = _plain(j.why, all_ids)
            if j.verdict in ("meets", "fails"):
                ids = [x for x in dict.fromkeys(str(y) for y in j.evidence_ids) if x in known]
                q = quoted(str(j.source_url or ""), str(j.excerpt or "")) if j.excerpt else None
                if q is not None and q["id"] not in ids:
                    ids.append(q["id"])
                if ids:
                    verdict = j.verdict
                else:
                    why = "no stored evidence shows it"
        elif judgement is None:
            why = "not checked (the judge was unavailable)"
        else:
            why = "not judged"
        entries.append(
            {
                "text": c["text"],
                "kind": c["kind"],
                "verdict": verdict,
                "evidence_ids": ids,
                "finding_ids": [
                    str(known[x]["finding_id"]) for x in ids if x in known and known[x].get("finding_id")
                ],
                "why": why or ("shown by the evidence" if verdict != "unknown" else "no evidence either way"),
            }
        )
    closed = None
    if judgement is not None and judgement.closed_excerpt:
        closed = quoted(str(judgement.closed_source_url or ""), str(judgement.closed_excerpt))
    return entries, extra, closed


def still_trading(
    company: Mapping[str, Any],
    signals: Sequence[Mapping[str, Any]],
    pages: Sequence[Mapping[str, Any]],
    run_log: Sequence[Mapping[str, Any]],
    *,
    today: date,
    max_days: int,
    closed: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic: ``trading`` (an answering website, a recent dated review or job post, a live listing
    page), ``closed`` (a page says so, quoted verbatim) or ``unclear`` (marked temporarily closed, the website
    did not answer, or nothing shows activity) -> the ``may_have_closed`` flag."""
    from paralax.agents.qualifier.scoring import as_date

    if closed is not None:
        return {
            "verdict": "closed",
            "evidence_ids": [closed["id"]],
            "why": f'a page says: "{_clip_words(closed["excerpt"], 15)}"',
        }
    ev: list[str] = []
    reasons: list[str] = []
    kinds = {str(p.get("kind")) for p in pages}
    site = str(company.get("website") or "")
    if "home" in kinds:
        w = next(
            (s for s in signals if s.get("signal_type") == "website_observation" and s.get("id") == "W1"),
            None,
        )
        if w is not None:
            ev.append("W1")
        reasons.append("its website answers")
    if "listing" in kinds:
        reasons.append("its listing page is live")
    for s in signals:
        st = str(s.get("signal_type") or "")
        d = as_date(s.get("published_at"))
        if st in ("review", "job_post") and d is not None and 0 <= (today - d).days <= max_days:
            ev.append(str(s["id"]))
            reasons.append("a recent review" if st == "review" else "a recent job post")
        elif st == "job_post" and s.get("live"):
            ev.append(str(s["id"]))
            reasons.append("a live job post")
    doubts: list[str] = []
    if "closed_temporarily" in (company.get("mm_flags") or []):
        doubts.append("Google lists it as temporarily closed")
    if site and "home" not in kinds:
        failed = any(
            str(x.get("url") or "") == site
            and (
                x.get("action") == "error"
                or (x.get("action") == "fetch" and int(x.get("status") or 0) >= 400)
            )
            for x in run_log
        )
        if failed:
            doubts.append("its website did not answer")
    reasons = list(dict.fromkeys(reasons))
    if doubts:
        return {"verdict": "unclear", "evidence_ids": list(dict.fromkeys(ev)), "why": "; ".join(doubts)}
    if reasons:
        return {"verdict": "trading", "evidence_ids": list(dict.fromkeys(ev)), "why": ", ".join(reasons)}
    return {"verdict": "unclear", "evidence_ids": [], "why": "nothing public shows recent activity"}


def align(fit: Mapping[str, Any] | None, criteria: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Re-key a company's verdicts onto the campaign's stored criteria (same kind + text keeps its verdict; a
    criterion this company was not checked against is ``unknown``)."""
    if fit is None:
        return None
    stored = criteria_list(criteria)
    if not stored:
        return dict(fit)
    have = {(e["kind"], _flat(e["text"])): e for e in fit.get("criteria") or []}
    entries = []
    for c in stored:
        e = have.get((c["kind"], _flat(c["text"])))
        entries.append(
            dict(e)
            if e is not None
            else {
                "text": c["text"],
                "kind": c["kind"],
                "verdict": "unknown",
                "evidence_ids": [],
                "finding_ids": [],
                "why": "added after this company was checked",
            }
        )
    out = {k: v for k, v in fit.items() if k not in ("criteria",)}
    out.update(summarize(entries))
    return out


# ----------------------------------------------------------------------------------------- chat lines


def criteria_summary(criteria: Mapping[str, Any] | None) -> str:
    """What Hana posts in her chat once per criteria set: exactly how she ranks companies."""
    must = [c for c in criteria_list(criteria) if c["kind"] == MUST]
    pref = [c for c in criteria_list(criteria) if c["kind"] == PREF]
    lines = ["Here's how I'll rank companies in this campaign."]
    if must:
        lines.append(
            "Must-haves (a company that clearly fails one is dropped as not a fit): "
            + "; ".join(f"{i}) {c['text']}" for i, c in enumerate(must, 1))
            + "."
        )
    if pref:
        lines.append(
            "Preferences (the more a company meets, the higher it sits in its group): "
            + "; ".join(f"{i}) {c['text']}" for i, c in enumerate(pref, 1))
            + "."
        )
    if not must and not pref:
        lines.append(
            "No campaign-specific must-haves or preferences yet: only the basic checks and the scores."
        )
    lines.append(
        "Always checked: still trading (website answers, recent reviews or listings, not marked closed; if "
        "it's unclear I flag it and sort it lower), in the target country, not on the never-contact list, "
        "not an existing client."
    )
    lines.append(
        "Then size and buying signals decide the priority: P1 = big + urgent need (hiring for the work we "
        "replace, or repeated complaints about it); P2 = big + signs of the problem, or small + urgent need "
        "(small + urgent comes first); P3 = the rest. Inside a priority: more preferences met first, then "
        "stronger need, then size, then the newest signal."
    )
    lines.append(
        "I judge each criterion only from evidence I stored: if I can't tell, it's unknown, never a fail."
    )
    if criteria and criteria.get("source") == "owner":
        lines.append("(These are the criteria you set on the campaign page.)")
    elif criteria and criteria.get("owner_words"):
        lines.append("(Drafted from the brief, starting with your own words on what makes a good target.)")
    elif criteria:
        lines.append(
            "(Drafted from the brief and what I know about this industry. "
            "You can change them on the campaign page.)"
        )
    return "\n".join(lines)


def _evidence(out: Mapping[str, Any], ids: Sequence[str]) -> list[Mapping[str, Any]]:
    by = {str(e.get("id")): e for e in out.get("evidence") or [] if isinstance(e, Mapping)}
    return [by[i] for i in ids if i in by]


def _size_words(out: Mapping[str, Any]) -> str:
    s = (out.get("scores") or {}).get("size") or {}
    v = int(s.get("value") or 0)
    word = SIZE_WORDS.get(v, "size unknown")
    for e in _evidence(out, [str(x) for x in s.get("evidence") or []]):
        unit = UNIT_WORDS.get(str(e.get("signal_type")))
        val = e.get("value")
        if unit and isinstance(val, int | float):
            return f"{word} ({int(val) if float(val).is_integer() else val} {unit})"
    return word


def _hard_words(out: Mapping[str, Any]) -> str:
    s = (out.get("scores") or {}).get("hard_intent") or {}
    v = int(s.get("value") or 0)
    if v <= 0:
        return "no urgent need found"
    evs = _evidence(out, [str(x) for x in s.get("evidence") or []])
    what = ""
    if evs:
        e = evs[0]
        st = str(e.get("signal_type"))
        if st == "job_post":
            what = f"hiring a {e.get('title')}" if e.get("title") else "a job post for the work we replace"
        elif st == "review":
            what = f"{len(evs)} complaint{'s' if len(evs) != 1 else ''} about the problem"
        elif st == "tender":
            what = "a live tender"
        elif st == "new_hire":
            what = f"a new hire ({e.get('title')})" if e.get("title") else "a new hire in the function"
        elif st == "competitor_tool":
            what = "uses a competing tool"
    label = "urgent need" if v >= 2 else "a weak sign of need"
    return f"{label} ({what})" if what else label


def _soft_words(out: Mapping[str, Any]) -> str:
    v = int(((out.get("scores") or {}).get("soft_intent") or {}).get("value") or 0)
    return "signs of the problem" if v >= 2 else "no clear sign of the problem"


def _fit_words(fit: Mapping[str, Any] | None) -> str:
    if not fit:
        return ""
    parts = []
    if fit.get("must_total"):
        unk = int(fit.get("must_unknown") or 0)
        parts.append(
            f"meets {fit.get('must_met', 0)}/{fit['must_total']} must-haves"
            + (f" ({unk} unknown)" if unk else "")
        )
    if fit.get("preferences_total"):
        parts.append(f"{fit.get('preferences_met', 0)}/{fit['preferences_total']} preferences")
    return ", ".join(parts)


def company_line(name: str, out: Mapping[str, Any], *, priority: int | None, rank: int | None) -> str:
    """One plain line per scored company, e.g. "Al Noor Motors → P1, #3 so far: big (40 listings), urgent need
    (hiring a Sales Coordinator), signs of the problem, meets 2/2 must-haves, 1/2 preferences." No ids."""
    fit = out.get("fit") if isinstance(out.get("fit"), Mapping) else None
    head = f"{name} → P{priority}" + (f", #{rank} so far" if rank else "")
    parts = [_size_words(out), _hard_words(out), _soft_words(out)]
    fw = _fit_words(fit)
    if fw:
        parts.append(fw)
    line = f"{head}: {', '.join(parts)}."
    st = (fit or {}).get("still_trading") or {}
    if st.get("verdict") == "unclear":
        line += f" It may have closed ({st.get('why') or 'unclear'}), so it sits lower in its group."
    return line


def dropped_line(name: str, excluded: Mapping[str, Any]) -> str:
    reason = str(excluded.get("reason") or "")
    if reason == "not_a_fit":
        fails = [
            f"{e.get('why') or 'fails'} (must-have: {e.get('text')})"
            for e in (excluded.get("failed") or [])
            if isinstance(e, Mapping)
        ]
        return f"Dropped {name}: " + ("; ".join(fails) or "fails a must-have") + "."
    if reason == "closed" and excluded.get("why"):
        return f"Dropped {name}: the business has closed ({excluded['why']})."
    return f"Dropped {name}: {EXCLUDED_WORDS.get(reason, reason.replace('_', ' ') or 'excluded')}."
