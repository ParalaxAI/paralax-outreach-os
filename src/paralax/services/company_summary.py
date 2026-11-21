"""Company summary: one evidence-cited picture of a company before the Copywriter writes (owner, 21 Nov 2026).

"Before the copywriter starts, we need an entire summary about the company ... with specific pain points."

One AI call per company per campaign over everything we stored about it: the company's own findings, the
Qualifier's scores and how it judged them, the report's headline and rank, the company record (size signals,
website, city) and the approved brief (offer, direction, allowed numbers). It returns what the company is,
its size (with the basis), how it works today, the pain points we would solve (each citing stored findings),
how our offer helps with each, the basics (location, channels) and what is still unknown.

The evidence rule is locked and enforced here, in code, after the AI answers:
- a pain point without a valid finding id (one from the input) is dropped;
- a number the cited findings (or, for "how we help", the offer and its allowed numbers) do not hold is never
  kept: the pain point, or the sentence, is dropped;
- "how they operate now" without a valid finding id becomes an unknown.
Location and channels come from the stored company record and contact points, not from the AI.

Versioned: ``content_hash`` covers the inputs (and the prompt version). A new row is written only when the
inputs change, so running it twice adds nothing. When the AI is not available the summary is still written
from the stored facts alone (``generated_by = "fallback"``), so drafting never waits on it; the
``company.summarize`` job tries the AI again later.

Writes go through the caller's session (a job transaction); the caller commits.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock

log = logging.getLogger(__name__)

PROMPT_VERSION = "cs-1"
TASK = "company_summary.write"
AGENT = "report_builder"  # the summary sits with the reports; its line is posted in that agent's chat
JOB_KIND = "company.summarize"
MAX_FINDINGS = 60
MAX_PAIN_POINTS = 5
SEVERITIES = ("high", "medium", "low")
SEVERITY_ORDER = {s: i for i, s in enumerate(SEVERITIES)}


# ------------------------------------------------------------------------------------------- AI schema


class PainPointOut(BaseModel):
    text: str = Field(description="the pain point, one plain sentence, only what the cited findings show")
    category: str = Field(
        default="", description="a short label of 2 to 5 words, e.g. 'slow WhatsApp replies'"
    )
    finding_ids: list[str] = Field(default_factory=list, description="ids from 'findings' that show it")
    severity: str = Field(default="medium", description="high | medium | low")
    how_we_help: str = Field(
        default="", description="how the offer solves this pain, from the offer text and its numbers only"
    )


class SizeOut(BaseModel):
    label: str = Field(default="", description="e.g. 'mid-size: 3 branches'; empty when not known")
    basis: str = Field(default="", description="what the size is based on (size signals, a finding)")
    finding_ids: list[str] = Field(default_factory=list)


class SummaryOut(BaseModel):
    what_they_are: str = Field(default="", description="what the company is and does, one or two sentences")
    what_they_are_finding_ids: list[str] = Field(default_factory=list)
    size: SizeOut = Field(default_factory=SizeOut)
    how_they_operate_now: str = Field(
        default="", description="how they work today (how they answer enquiries, book, sell), from findings"
    )
    operate_finding_ids: list[str] = Field(default_factory=list)
    pain_points: list[PainPointOut] = Field(default_factory=list, description="most important first")
    how_we_help: str = Field(default="", description="overall: how the offer helps this company")
    unknowns: list[str] = Field(default_factory=list, description="what we could not find out")


SYSTEM = (
    "You write a short internal summary of one company for a B2B outreach team, before anyone writes to it. "
    "Use ONLY the JSON you are given. Every statement about the company must come from 'findings', "
    "'company', 'qualifier' or 'report'; cite the finding ids you used (exact ids from 'findings'). "
    "Never invent a fact or a number: a number may appear only if a cited finding holds it. "
    "Pain points are problems the offer solves, each backed by at least one finding id; "
    "leave a pain point out if no finding shows it. "
    "'how_we_help' per pain point uses only the offer text and its allowed numbers (offer.allowed_numbers). "
    "If something is not known, say so in 'unknowns' instead of guessing. Plain English, short sentences."
)


# ------------------------------------------------------------------------------------------- inputs


@dataclass
class Inputs:
    """Everything the summary may use, as the AI sees it, plus what the evidence check needs."""

    payload: dict[str, Any]
    findings: dict[str, dict[str, Any]]  # id -> finding view
    offer_text: str
    allow: list[tuple[float, str]]  # our own numbers (offer, brief)
    other_numbers: list[tuple[float, str]]  # report peers / rank, size signals
    basics: dict[str, Any]
    headline_finding_id: str | None
    headline: str
    company_name: str
    industry: str
    city: str
    content_hash: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


def _num_or_none(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    return float(v)


def gather(session: Session, cc: Any) -> Inputs:
    """Load the summary's inputs for one campaign company (reads only)."""
    from paralax.db.models import (
        Brief,
        Campaign,
        Company,
        ContactPoint,
        Finding,
        Industry,
        NumberAllowlist,
        Report,
        ResearchEnquiry,
    )
    from paralax.domain.evidence import allowlist_from_brief

    company = session.get_one(Company, cc.company_id)
    campaign = session.get(Campaign, cc.campaign_id)
    industry = session.get(Industry, cc.industry_id) if cc.industry_id else None
    brief = (
        session.get(Brief, campaign.approved_brief_id)
        if campaign is not None and campaign.approved_brief_id
        else None
    )
    report = session.scalars(
        select(Report)
        .where(Report.campaign_company_id == cc.id)
        .order_by(Report.version.desc(), Report.created_at.desc())
        .limit(1)
    ).first()
    rows = session.scalars(
        select(Finding)
        .where(Finding.company_id == company.id, Finding.person_id.is_(None))
        .where((Finding.campaign_id.is_(None)) | (Finding.campaign_id == cc.campaign_id))
        .order_by(Finding.observed_at.desc(), Finding.id)
        .limit(MAX_FINDINGS)
    ).all()
    findings: dict[str, dict[str, Any]] = {}
    for f in rows:
        view: dict[str, Any] = {
            "id": f.id,
            "kind": f.kind,
            "method": f.method,
            "metric": f.metric_key,
            "text": (f.text or "")[:400],
            "observed": f.observed_at.date().isoformat() if f.observed_at else None,
        }
        if f.value_num is not None:
            view["value"] = f.value_num
            view["unit"] = f.unit or ""
        if f.source_url:
            view["source_url"] = f.source_url
        findings[f.id] = view

    scores = dict(cc.scores or {})
    qualifier: dict[str, Any] = {"priority": cc.priority}
    for key in ("size", "hard_intent", "soft_intent"):
        sc = scores.get(key)
        if isinstance(sc, Mapping):
            qualifier[key] = {
                "value": sc.get("value"),
                "how_judged": str(sc.get("how_judged") or "")[:400],
                "finding_ids": [str(x) for x in sc.get("finding_ids") or [] if str(x) in findings],
            }
    if scores.get("fit") is not None:
        qualifier["fit"] = scores.get("fit")
    if scores.get("flags"):
        qualifier["flags"] = list(scores.get("flags") or [])

    allow: list[tuple[float, str]] = []
    offer_text = ""
    brief_view: dict[str, Any] = {}
    if brief is not None and brief.approved_at is not None:
        offer_text = brief.offer or ""
        brief_view = {"offer": offer_text, "direction": brief.direction or ""}
        for a in allowlist_from_brief(brief):
            allow.append((float(a.value), a.unit))
        for a in session.scalars(
            select(NumberAllowlist).where(
                NumberAllowlist.campaign_id == cc.campaign_id, NumberAllowlist.brief_id == brief.id
            )
        ):
            allow.append((float(a.value), a.unit or ""))
    brief_view["allowed_numbers"] = [{"value": v, "unit": u} for v, u in sorted(set(allow))]

    other: list[tuple[float, str]] = []
    report_view: dict[str, Any] | None = None
    if report is not None:
        report_view = {
            "headline": report.headline or "",
            "headline_finding_id": report.headline_finding_id,
            "rank": report.rank,
            "peers": report.peers,
        }
        for v in (report.rank, report.peers):
            if v is not None:
                other.append((float(v), ""))

    sig = dict(company.size_signals or {})
    size_keys = ("branches", "group", "is_group", "emirate", "primary_type")
    size_view = {k: sig[k] for k in size_keys if sig.get(k) is not None}
    size_view["signals"] = [
        {k: s.get(k) for k in ("kind", "value", "text", "source_url") if s.get(k) not in (None, "")}
        for s in list(sig.get("signals") or [])[:10]
        if isinstance(s, Mapping)
    ]
    for s in size_view["signals"]:
        if (n := _num_or_none(s.get("value"))) is not None:
            other.append((n, ""))
    if (n := _num_or_none(size_view.get("branches"))) is not None:
        other.append((n, ""))

    channels = sorted(
        {
            str(cp.channel)
            for cp in session.scalars(
                select(ContactPoint).where(
                    ContactPoint.company_id == company.id,
                    ContactPoint.person_id.is_(None),
                    ContactPoint.erased_at.is_(None),
                )
            )
            if cp.channel
        }
    )
    enquiry = session.scalars(
        select(ResearchEnquiry).where(ResearchEnquiry.campaign_company_id == cc.id).limit(1)
    ).first()
    enquiry_view = (
        {"status": enquiry.status, "stop_reason": enquiry.stop_reason} if enquiry is not None else None
    )
    location = ", ".join(x for x in (company.city, str(sig.get("emirate") or ""), company.country) if x)
    basics = {
        "location": location,
        "website": company.website if (company.website or "").startswith("http") else "",
        "channels": channels,
        "industry": industry.name if industry is not None else "",
    }
    payload = {
        "company": {
            "name": company.name,
            "industry": basics["industry"],
            "city": company.city,
            "country": company.country,
            "website": basics["website"],
            "size_signals": size_view,
            "public_channels": channels,
        },
        "findings": list(findings.values()),
        "qualifier": qualifier,
        "report": report_view,
        "test_enquiry": enquiry_view,
        "offer": brief_view,
    }
    inputs = Inputs(
        payload=payload,
        findings=findings,
        offer_text=offer_text,
        allow=allow,
        other_numbers=other,
        basics=basics,
        headline_finding_id=report.headline_finding_id if report is not None else None,
        headline=report.headline if report is not None else "",
        company_name=company.name,
        industry=basics["industry"],
        city=company.city or "",
    )
    raw = json.dumps({"v": PROMPT_VERSION, **payload}, sort_keys=True, default=str, ensure_ascii=False)
    inputs.content_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return inputs


# ------------------------------------------------------------------------------------------- evidence check


def _finding_numbers(f: Mapping[str, Any]) -> list[tuple[float, str]]:
    from paralax.domain.evidence import extract_numbers

    out: list[tuple[float, str]] = []
    if (v := _num_or_none(f.get("value"))) is not None:
        out.append((v, str(f.get("unit") or "")))
    out += [(m.value, m.unit) for m in extract_numbers(str(f.get("text") or ""))]
    return out


def unbacked_numbers(text: str, sources: Iterable[tuple[float, str]]) -> list[str]:
    """The numbers in ``text`` no source holds (unit-aware; time units convert). Number words of one or less
    ("one of", "no one") are not counted as claims."""
    from paralax.domain.evidence import _close, extract_numbers, number_matches

    src = list(sources)
    bad: list[str] = []
    for m in extract_numbers(text or ""):
        if not any(ch.isdigit() for ch in m.raw) and m.value <= 1:
            continue
        ok = any(number_matches(m, v, u) for v, u in src) or any(
            (not m.unit or not u) and _close(m.value, v) for v, u in src
        )
        if not ok:
            bad.append(m.raw)
    return bad


def _valid_ids(ids: Iterable[Any], inputs: Inputs) -> list[str]:
    seen: list[str] = []
    for x in ids or []:
        s = str(x)
        if s in inputs.findings and s not in seen:
            seen.append(s)
    return seen


def _sources(ids: Iterable[str], inputs: Inputs) -> list[tuple[float, str]]:
    out = list(inputs.other_numbers)
    for i in ids:
        out += _finding_numbers(inputs.findings[i])
    return out


def _all_sources(inputs: Inputs) -> list[tuple[float, str]]:
    return _sources(list(inputs.findings), inputs) + list(inputs.allow)


def _offer_sources(inputs: Inputs) -> list[tuple[float, str]]:
    from paralax.domain.evidence import extract_numbers

    return list(inputs.allow) + [(m.value, m.unit) for m in extract_numbers(inputs.offer_text)]


def _offer_line(inputs: Inputs) -> str:
    text = " ".join((inputs.offer_text or "").split())
    return text[:300] if text else ""


def validate(raw: SummaryOut, inputs: Inputs) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Apply the evidence rule to the AI's answer: (summary, what was dropped and why)."""
    dropped: list[dict[str, str]] = []
    unknowns = [" ".join(u.split())[:200] for u in raw.unknowns if u and u.strip()][:8]
    every = _all_sources(inputs)

    def keep_text(what: str, text: str, sources: list[tuple[float, str]]) -> str:
        t = " ".join((text or "").split())[:600]
        bad = unbacked_numbers(t, sources)
        if bad:
            dropped.append({"what": what, "reason": f"number not in the evidence: {', '.join(bad)}"})
            return ""
        return t

    what_ids = _valid_ids(raw.what_they_are_finding_ids, inputs)
    what = keep_text("what_they_are", raw.what_they_are, every)
    if not what:
        what = _what_they_are(inputs)

    size_ids = _valid_ids(raw.size.finding_ids, inputs)
    size_label = keep_text("size", raw.size.label, every)
    size = {
        "label": size_label,
        "basis": " ".join((raw.size.basis or "").split())[:300] if size_label else "",
        "finding_ids": size_ids,
    }
    if not size_label:
        size = _size(inputs)

    op_ids = _valid_ids(raw.operate_finding_ids, inputs)
    operate = ""
    if raw.how_they_operate_now.strip():
        if not op_ids:
            dropped.append({"what": "how_they_operate_now", "reason": "no valid finding id"})
        else:
            operate = keep_text("how_they_operate_now", raw.how_they_operate_now, _sources(op_ids, inputs))
    if not operate:
        op_ids = []
        unknowns.append("How they work today: not shown by any stored finding yet.")

    pains: list[dict[str, Any]] = []
    offer_src = _offer_sources(inputs)
    for i, p in enumerate(raw.pain_points):
        label = f"pain_point[{i}]"
        ids = _valid_ids(p.finding_ids, inputs)
        if not ids:
            dropped.append({"what": label, "reason": "no valid finding id"})
            continue
        if not p.text.strip():
            dropped.append({"what": label, "reason": "empty"})
            continue
        text = keep_text(label, p.text, _sources(ids, inputs))
        if not text:  # keep_text recorded why
            continue
        help_line = keep_text(f"{label}.how_we_help", p.how_we_help, offer_src + _sources(ids, inputs))
        sev = (p.severity or "").strip().lower()
        pains.append(
            {
                "text": text,
                "category": " ".join((p.category or "").split())[:60] or _category(text),
                "severity": sev if sev in SEVERITIES else "medium",
                "finding_ids": ids,
                "how_we_help": help_line,
            }
        )
    pains = sorted(pains, key=lambda x: SEVERITY_ORDER[x["severity"]])[:MAX_PAIN_POINTS]

    overall = keep_text("how_we_help", raw.how_we_help, offer_src + every) or _offer_line(inputs)
    return (
        {
            "what_they_are": what,
            "what_they_are_finding_ids": what_ids,
            "size": size,
            "how_they_operate_now": operate,
            "operate_finding_ids": op_ids,
            "pain_points": pains,
            "how_we_help": overall,
            "basics": dict(inputs.basics),
            "unknowns": unknowns,
        },
        dropped,
    )


def _category(text: str) -> str:
    words = [w.strip(".,;:") for w in text.split()][:5]
    return " ".join(w for w in words if w).lower()


def _what_they_are(inputs: Inputs) -> str:
    kind = inputs.industry or "business"
    where = f" in {inputs.city}" if inputs.city else ""
    return f"{inputs.company_name}: a {kind.lower()}{where}."


def _size(inputs: Inputs) -> dict[str, Any]:
    sig = (inputs.payload.get("company") or {}).get("size_signals") or {}
    if sig.get("branches") is not None:
        n = sig["branches"]
        return {"label": f"{n} branch{'es' if n != 1 else ''}", "basis": "company record", "finding_ids": []}
    if sig.get("is_group") or sig.get("group"):
        return {"label": "part of a group", "basis": "company record", "finding_ids": []}
    return {"label": "", "basis": "not known", "finding_ids": []}


def fallback(inputs: Inputs) -> dict[str, Any]:
    """The summary from the stored facts alone (no AI): the report's headline finding is the pain point."""
    pains: list[dict[str, Any]] = []
    hid = inputs.headline_finding_id
    if hid and hid in inputs.findings:
        f = inputs.findings[hid]
        text = " ".join((inputs.headline or f.get("text") or "").split())[:600]
        if text and not unbacked_numbers(text, _sources([hid], inputs)):
            pains.append(
                {
                    "text": text,
                    "category": str(f.get("metric") or "").replace("_", " ") or _category(text),
                    "severity": "medium",
                    "finding_ids": [hid],
                    "how_we_help": _offer_line(inputs),
                }
            )
    measured = [f for f in inputs.findings.values() if f.get("kind") == "measured"][:2]
    operate = " ".join(str(f.get("text") or "") for f in measured).strip()[:600]
    return {
        "what_they_are": _what_they_are(inputs),
        "what_they_are_finding_ids": [],
        "size": _size(inputs),
        "how_they_operate_now": operate,
        "operate_finding_ids": [str(f["id"]) for f in measured] if operate else [],
        "pain_points": pains,
        "how_we_help": _offer_line(inputs),
        "basics": dict(inputs.basics),
        "unknowns": ["Written from the stored facts only: the AI summary was not available."],
    }


# ------------------------------------------------------------------------------------------- rows


def latest(session: Session, campaign_company_id: str) -> Any:
    from paralax.db.models import CompanySummary

    return session.scalars(
        select(CompanySummary)
        .where(CompanySummary.campaign_company_id == campaign_company_id)
        .order_by(CompanySummary.version.desc())
        .limit(1)
    ).first()


def is_current(session: Session, cc: Any, *, accept_fallback: bool = True) -> bool:
    row = latest(session, cc.id)
    if row is None or row.content_hash != gather(session, cc).content_hash:
        return False
    return accept_fallback or row.generated_by == "llm"


def _cited(summary: Mapping[str, Any]) -> list[str]:
    ids: list[str] = []
    for key in ("what_they_are_finding_ids", "operate_finding_ids"):
        ids += list(summary.get(key) or [])
    ids += list((summary.get("size") or {}).get("finding_ids") or [])
    for p in summary.get("pain_points") or []:
        ids += list(p.get("finding_ids") or [])
    return list(dict.fromkeys(str(i) for i in ids))


def ensure_summary(
    session: Session,
    cc: Any,
    *,
    llm: Any,
    clock: Clock,
    accept_fallback: bool = True,
    post: bool = True,
) -> tuple[Any, bool]:
    """The current summary for ``cc`` (row, created?). Writes a new version only when the inputs changed, or
    when the latest is a fallback and ``accept_fallback`` is False and the AI now answers."""
    from paralax.db.events import record_event
    from paralax.db.models import CompanySummary

    inputs = gather(session, cc)
    prev = latest(session, cc.id)
    if prev is not None and prev.content_hash == inputs.content_hash:
        if accept_fallback or prev.generated_by == "llm":
            return prev, False
    generated_by, dropped = "llm", []
    try:
        if llm is None:
            raise RuntimeError("no LLM")
        out = llm.complete_json(
            TASK,
            system=SYSTEM,
            user=json.dumps(inputs.payload, ensure_ascii=False, default=str),
            schema=SummaryOut,
            model_tier="strong",
        )
        if not isinstance(out, SummaryOut):
            out = SummaryOut.model_validate(out)
        summary, dropped = validate(out, inputs)
    except Exception as exc:  # noqa: BLE001 - the summary is still written from the stored facts
        log.info("company summary for %s: AI not used (%s)", cc.id, type(exc).__name__)
        if prev is not None and prev.content_hash == inputs.content_hash:
            return prev, False  # same inputs, still no AI: keep the fallback we have
        generated_by, summary = "fallback", fallback(inputs)
    pains = summary.get("pain_points") or []
    row = CompanySummary(
        campaign_id=cc.campaign_id,
        campaign_company_id=cc.id,
        company_id=cc.company_id,
        version=(prev.version + 1) if prev is not None else 1,
        content_hash=inputs.content_hash,
        generated_by=generated_by,
        summary=summary,
        finding_ids=_cited(summary),
        dropped=dropped,
        top_pain_point=str(pains[0]["text"]) if pains else "",
    )
    session.add(row)
    session.flush()
    record_event(
        session,
        entity_type="campaign_company",
        entity_id=cc.id,
        type="company.summary_written",
        actor_type="agent",
        actor_id=AGENT,
        campaign_id=cc.campaign_id,
        payload={
            "summary_id": row.id,
            "version": row.version,
            "generated_by": generated_by,
            "pain_points": len(pains),
            "dropped": len(dropped),
        },
        clock=clock,
    )
    if post:
        from paralax.services.agent_chat import post_update

        post_update(
            session,
            agent=AGENT,
            campaign_id=cc.campaign_id,
            body=chat_line(inputs.company_name, summary),
            clock=clock,
        )
    return row, True


def chat_line(name: str, summary: Mapping[str, Any]) -> str:
    pains = summary.get("pain_points") or []
    if not pains:
        return f"Summary for {name} is ready: no pain point is backed by our findings yet, so none is named."
    top = pains[0]
    help_line = str(top.get("how_we_help") or summary.get("how_we_help") or "").rstrip(".")
    line = f"Summary for {name}: main pain point: {str(top['text']).rstrip('.')}"
    if help_line:
        line += f"; how we help: {help_line}"
    return line + "."


# ------------------------------------------------------------------------------------------- jobs


def queue_summaries(session: Session, campaign_id: str, ccs: Mapping[str, Any], clock: Clock) -> int:
    """Queue ``company.summarize`` for reported companies we may write to (P1/P2, or imported by the owner).
    ``ccs``: {campaign_company_id: report version}, as the Report Builder's persist returns it."""
    from paralax.db.models import CampaignCompany
    from paralax.orchestrator.queue import enqueue

    n = 0
    for cc_id, version in ccs.items():
        cc = session.get(CampaignCompany, cc_id)
        if cc is None or cc.campaign_id != campaign_id:
            continue
        if cc.priority not in (1, 2) and cc.status != "imported":
            continue
        enqueue(
            session,
            kind=JOB_KIND,
            payload={"campaign_company_id": cc.id},
            idempotency_key=f"{JOB_KIND}:{cc.id}:v{version}",
            campaign_id=campaign_id,
            company_id=cc.company_id,
            clock=clock,
        )
        n += 1
    return n


# ------------------------------------------------------------------------------------------- views


def for_copywriter(session: Session, campaign_company_id: str) -> dict[str, Any] | None:
    """The part of the latest summary the Copywriter builds the message around (None: no summary yet)."""
    row = latest(session, campaign_company_id)
    if row is None:
        return None
    s = dict(row.summary or {})
    return {
        "version": row.version,
        "what_they_are": s.get("what_they_are") or "",
        "how_they_operate_now": s.get("how_they_operate_now") or "",
        "pain_points": [
            {
                "text": p.get("text") or "",
                "severity": p.get("severity") or "medium",
                "finding_ids": list(p.get("finding_ids") or []),
                "how_we_help": p.get("how_we_help") or "",
            }
            for p in s.get("pain_points") or []
        ],
        "how_we_help": s.get("how_we_help") or "",
    }


def view(session: Session, campaign_company_id: str | None) -> dict[str, Any] | None:
    """The latest summary for display (company page, target-list approval)."""
    if not campaign_company_id:
        return None
    row = latest(session, campaign_company_id)
    if row is None:
        return None
    s = dict(row.summary or {})
    return {
        **s,
        "version": row.version,
        "generated_by": row.generated_by,
        "created_at": row.created_at,
        "dropped": list(row.dropped or []),
    }


def top_pain_points(
    session: Session, campaign_id: str | None = None, *, limit: int = 5
) -> list[dict[str, Any]]:
    """The pain points named most often across companies (each company's latest summary counts once per
    category): ``[{"label", "companies"}]``, most common first."""
    from paralax.db.models import CompanySummary

    q = select(CompanySummary).order_by(CompanySummary.campaign_company_id, CompanySummary.version.desc())
    if campaign_id:
        q = q.where(CompanySummary.campaign_id == campaign_id)
    seen: set[str] = set()
    counts: dict[str, int] = {}
    labels: dict[str, str] = {}
    for row in session.scalars(q):
        if row.campaign_company_id in seen:
            continue  # only the latest version of each company's summary
        seen.add(row.campaign_company_id)
        cats: set[str] = set()
        for p in (row.summary or {}).get("pain_points") or []:
            label = " ".join(str(p.get("category") or p.get("text") or "").split())[:60]
            if label:
                key = label.lower()
                labels.setdefault(key, label[0].upper() + label[1:])
                cats.add(key)
        for key in cats:
            counts[key] = counts.get(key, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [{"label": labels[k], "companies": n} for k, n in ranked]


def campaign_summaries(session: Session, campaign_id: str) -> list[dict[str, Any]]:
    """Each company's latest summary in the campaign: [{campaign_company_id, name, top_pain_point, ...}]."""
    from paralax.db.models import Company, CompanySummary

    out: dict[str, dict[str, Any]] = {}
    rows = session.execute(
        select(CompanySummary, Company.name)
        .join(Company, Company.id == CompanySummary.company_id)
        .where(CompanySummary.campaign_id == campaign_id)
        .order_by(CompanySummary.version.desc())
    ).all()
    for row, name in rows:
        if row.campaign_company_id in out:
            continue
        s = dict(row.summary or {})
        pains = s.get("pain_points") or []
        out[row.campaign_company_id] = {
            "campaign_company_id": row.campaign_company_id,
            "name": name,
            "top_pain_point": row.top_pain_point,
            "how_we_help": (pains[0].get("how_we_help") if pains else "") or s.get("how_we_help") or "",
            "pain_points": len(pains),
            "generated_by": row.generated_by,
        }
    return sorted(out.values(), key=lambda r: str(r["name"]).lower())
