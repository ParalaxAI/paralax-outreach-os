"""Lead insights for the Analytics page (owner request, 21 Nov 2026). Read-only, counted live.

The sections under the funnels:

- Companies by priority (P1/P2/P3, excluded, not scored yet) and industry (``campaign_companies``).
- Why companies were excluded: the Qualifier's reason, ``campaign_companies.scores["excluded"]["reason"]``
  (QL-003: do_not_target | existing_client | closed | outside_geography; ``agents/qualifier/persist.py``).
- Reply rate by industry and by priority (the by-channel table already sits next to the weekly chart).
- Response speed: hours from our first sent message to the person's first message after it; and, when the
  Proxy Researcher has measured it, how fast companies answered our test enquiries
  (finding ``first_human_reply_working_minutes``, in the company's working hours; censored = no human reply
  within the test window).
- Stage by stage: each lead state in the order of ``domain.lead_states`` with how many got that far (from
  the current state, the ``lead.state_changed`` events and the messages) and the share carried on.
- Cost: ``adapter_calls.cost_usd`` (AI and paid data calls) for the scope, per company researched, per person
  reached out to and per reply.
- Agent work: ``agent.<name>`` jobs that finished in the last 7 days. The queue does not store when a job
  started, so run time is the time the job spent in metered AI and data calls (``adapter_calls.duration_ms``).

"Reached out" and "replied" are exactly the definitions of ``services.analytics`` (first sent/delivered
message; any inbound message from a person we reached out to), so the numbers agree with the page's tiles.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from paralax.db.models import AdapterCall, CampaignCompany, Company, Event, Finding, Industry, Job, Message
from paralax.domain.lead_states import LeadState
from paralax.llm.client import CAPABILITY as LLM_CAPABILITY
from paralax.services.analytics import CHANNEL_WORDS, _Facts, pct

NO_INDUSTRY = "No industry set"
BUCKETS = ("p1", "p2", "p3", "excluded", "unscored")
BUCKET_WORDS = {"p1": "P1", "p2": "P2", "p3": "P3", "excluded": "Excluded", "unscored": "Not scored yet"}
EXCLUSION_WORDS = {
    "do_not_target": "On the do-not-target list",
    "existing_client": "Already a client",
    "closed": "Closed permanently",
    "outside_geography": "Outside the target country",
    "not_a_fit": "Not a fit for the ranking criteria",
}
NO_REASON = "No reason recorded"

S = LeadState
PATH = (S.NEW, S.CONTACTED, S.ENGAGED, S.REPLIED, S.WARM, S.MEETING_BOOKED, S.PROPOSAL_SENT, S.WON)
SIDE = (S.LOST, S.COLD, S.DO_NOT_CONTACT)
STATE_WORDS = {
    S.NEW: "Found, not contacted yet",
    S.CONTACTED: "Contacted",
    S.ENGAGED: "Engaged",
    S.REPLIED: "Replied",
    S.WARM: "Warm",
    S.MEETING_BOOKED: "Meeting booked",
    S.PROPOSAL_SENT: "Proposal sent",
    S.WON: "Client won",
    S.LOST: "Lost",
    S.COLD: "Gone cold",
    S.DO_NOT_CONTACT: "Do not contact",
}
# A lead now in a side state got at least this far (Lost is only reachable from Replied or later, Cold from
# Contacted or Warm); the events may show it got further.
SIDE_FLOOR = {S.LOST: S.REPLIED, S.COLD: S.CONTACTED, S.DO_NOT_CONTACT: S.NEW}

ENQUIRY_METRIC = "first_human_reply_working_minutes"  # Proxy Researcher, mystery-shop enquiries
AGENT_WINDOW = timedelta(days=7)
FINISHED_OK = ("succeeded",)
FINISHED_BAD = ("failed", "dead")


# --------------------------------------------------------------------------- plain-English durations


def _plural(v: float, word: str) -> str:
    return f"{v:g} {word}{'' if v == 1 else 's'}"


def duration_text(hours: float | None, *, working: bool = False) -> str:
    """2 -> "2 hours", 0.5 -> "30 minutes", 50 -> "2.1 days"; working time stays in hours."""
    if hours is None:
        return ""
    w = "working " if working else ""
    if hours < 1 / 60:
        return "under a minute"
    if hours < 1:
        return _plural(round(hours * 60), f"{w}minute")
    if hours < 48 or working:
        return _plural(round(hours, 1), f"{w}hour")
    return _plural(round(hours / 24, 1), "day")


def seconds_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    if seconds < 1:
        return "under a second"
    if seconds < 60:
        return _plural(round(seconds), "second")
    return _plural(round(seconds / 60, 1), "minute")


def quantile(values: Iterable[float], q: float) -> float | None:
    """Linear interpolation between the closest ranks (the usual spreadsheet PERCENTILE)."""
    xs = sorted(values)
    if not xs:
        return None
    pos = q * (len(xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


# --------------------------------------------------------------------------- companies


def _bucket(cc: CampaignCompany) -> str:
    if cc.status == "excluded":
        return "excluded"
    if cc.priority in (1, 2, 3):
        return f"p{cc.priority}"
    return "unscored"


def industry_names(db: Session, ccs: list[CampaignCompany]) -> dict[str, str]:
    """campaign company id -> its industry's name (or "No industry set")."""
    ids = {cc.industry_id for cc in ccs if cc.industry_id}
    names: dict[str, str] = {}
    if ids:
        for iid, name in db.execute(select(Industry.id, Industry.name).where(Industry.id.in_(ids))):
            names[iid] = name
    return {cc.id: (names.get(cc.industry_id or "") or "").strip() or NO_INDUSTRY for cc in ccs}


def companies_by_priority(ccs: list[CampaignCompany], industry_of: dict[str, str]) -> dict[str, Any]:
    per: dict[str, Counter[str]] = defaultdict(Counter)
    for cc in ccs:
        per[industry_of.get(cc.id, NO_INDUSTRY)][_bucket(cc)] += 1
    rows = [
        {"industry": name, **{b: c[b] for b in BUCKETS}, "total": sum(c.values())} for name, c in per.items()
    ]
    rows.sort(key=lambda r: (r["industry"] == NO_INDUSTRY, -r["total"], r["industry"].lower()))
    total = {k: sum(r[k] for r in rows) for k in (*BUCKETS, "total")}
    return {"rows": rows, "total": total}


def _reason(cc: CampaignCompany) -> str:
    raw = (cc.scores or {}).get("excluded")
    if isinstance(raw, dict):
        raw = raw.get("reason")
    return raw if isinstance(raw, str) else ""


def exclusion_label(reason: str) -> str:
    if not reason:
        return NO_REASON
    return EXCLUSION_WORDS.get(reason) or reason.replace("_", " ").capitalize()


def exclusion_reasons(ccs: list[CampaignCompany]) -> list[dict[str, Any]]:
    counts = Counter(_reason(cc) for cc in ccs if cc.status == "excluded")
    n = sum(counts.values())
    return [
        {"reason": key, "label": exclusion_label(key), "n": k, "share": pct(k, n)}
        for key, k in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


# --------------------------------------------------------------------------- reply rates


def _rate_rows(
    f: _Facts, key_of: Callable[[str], str], order: Callable[[tuple[str, int]], Any]
) -> list[dict[str, Any]]:
    reached: Counter[str] = Counter()
    replied: Counter[str] = Counter()
    for lid in f.first_out:
        k = key_of(lid)
        reached[k] += 1
        if lid in f.first_in:
            replied[k] += 1
    return [
        {"label": k, "reached": n, "replied": replied.get(k, 0), "rate": pct(replied.get(k, 0), n)}
        for k, n in sorted(reached.items(), key=order)
    ]


def _by_count(kv: tuple[str, int]) -> tuple[Any, ...]:
    return (-kv[1], kv[0].lower())


def _by_industry(kv: tuple[str, int]) -> tuple[Any, ...]:
    return (kv[0] == NO_INDUSTRY, -kv[1], kv[0].lower())


def _by_priority(kv: tuple[str, int]) -> int:
    return list(BUCKET_WORDS.values()).index(kv[0])


def reply_rates(f: _Facts, industry_of: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """People reached out to and replied, grouped by first-message channel, industry and priority."""
    cc_of_lead = {lead.id: lead.campaign_company_id for lead in f.leads}
    bucket_of_cc = {cc.id: _bucket(cc) for cc in f.ccs}

    def channel(lid: str) -> str:
        ch = f.first_out[lid][1]
        return CHANNEL_WORDS.get(ch, ch.capitalize())

    def industry(lid: str) -> str:
        return industry_of.get(cc_of_lead.get(lid, ""), NO_INDUSTRY)

    def priority(lid: str) -> str:
        return BUCKET_WORDS[bucket_of_cc.get(cc_of_lead.get(lid, ""), "unscored")]

    return {
        "channel": _rate_rows(f, channel, _by_count),
        "industry": _rate_rows(f, industry, _by_industry),
        "priority": _rate_rows(f, priority, _by_priority),
    }


# --------------------------------------------------------------------------- response speed


def response_speed(db: Session, f: _Facts) -> dict[str, Any] | None:
    """Hours from our first sent message to the person's first message after it (None when nobody has)."""
    first_after: dict[str, datetime] = {}
    recheck: list[str] = []
    for lid, at in f.first_in.items():
        if lid not in f.first_out:
            continue
        if at >= f.first_out[lid][0]:
            first_after[lid] = at
        else:  # they wrote before our first message: find their first message after it
            recheck.append(lid)
    if recheck:
        for lid, received, created in db.execute(
            select(Message.lead_id, Message.received_at, Message.created_at).where(
                Message.direction == "in", Message.lead_id.in_(recheck)
            )
        ):
            at = received or created
            if at >= f.first_out[lid][0] and (lid not in first_after or at < first_after[lid]):
                first_after[lid] = at
    hours = [(at - f.first_out[lid][0]).total_seconds() / 3600 for lid, at in first_after.items()]
    if not hours:
        return None
    med, p90 = median(hours), quantile(hours, 0.9)
    return {
        "n": len(hours),
        "median": med,
        "p90": p90,
        "median_text": duration_text(med),
        "p90_text": duration_text(p90),
    }


def enquiry_speed(db: Session, campaign_id: str | None) -> dict[str, Any] | None:
    """How fast companies answered our test (mystery-shop) enquiries, in their working hours."""
    q = select(Finding.company_id, Finding.value_num, Finding.extra).where(
        Finding.metric_key == ENQUIRY_METRIC, Finding.value_num.is_not(None)
    )
    if campaign_id:
        q = q.where(Finding.campaign_id == campaign_id)
    per: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    for company_id, value, extra in db.execute(q):
        per[company_id].append((float(value), bool((extra or {}).get("censored"))))
    if not per:
        return None
    names: dict[str, str] = {}
    for cid, name in db.execute(select(Company.id, Company.name).where(Company.id.in_(list(per)))):
        names[cid] = name
    answered: list[tuple[float, str]] = []  # (working minutes, company name)
    no_answer = 0
    for cid, vals in per.items():
        got = [v for v, censored in vals if not censored]
        if got:
            answered.append((median(got), names.get(cid) or "Unknown company"))
        else:
            no_answer += 1
    answered.sort()
    out: dict[str, Any] = {"companies": len(per), "answered": len(answered), "no_answer": no_answer}
    if answered:
        med = median(m for m, _ in answered)
        best, worst = answered[0], answered[-1]
        out.update(
            {
                "median_text": duration_text(med / 60, working=True),
                "best": {"company": best[1], "text": duration_text(best[0] / 60, working=True)},
                "worst": {"company": worst[1], "text": duration_text(worst[0] / 60, working=True)},
            }
        )
    return out


# --------------------------------------------------------------------------- stage by stage


def drop_off(db: Session, f: _Facts, campaign_id: str | None) -> dict[str, Any]:
    """Each lead state in order: how many leads are there now, how many got that far, and the share carried
    on to the next stage."""
    idx = {s.value: i for i, s in enumerate(PATH)}
    far: dict[str, int] = {}
    floors = {s.value: lowest.value for s, lowest in SIDE_FLOOR.items()}
    for lead in f.leads:
        st = lead.state
        far[lead.id] = idx[st] if st in idx else idx[floors.get(st, S.NEW.value)]
    for lid in f.first_out:
        if lid in far:
            far[lid] = max(far[lid], idx[S.CONTACTED.value])
            if lid in f.first_in:
                far[lid] = max(far[lid], idx[S.REPLIED.value])
    if far:
        q = select(Event.entity_id, Event.payload).where(
            Event.entity_type == "lead", Event.type == "lead.state_changed"
        )
        if campaign_id:
            q = q.where(Event.campaign_id == campaign_id)
        for lid, payload in db.execute(q):
            if lid not in far:
                continue
            for k in ("from", "to"):
                v = (payload or {}).get(k)
                if v in idx:
                    far[lid] = max(far[lid], idx[v])
    now = Counter(lead.state for lead in f.leads)
    got = [sum(1 for v in far.values() if v >= i) for i in range(len(PATH))]
    first = got[0] if got else 0
    rows = [
        {
            "key": s.value,
            "label": STATE_WORDS[s],
            "now": now.get(s.value, 0),
            "got": got[i],
            "carried": pct(got[i + 1], got[i]) if i + 1 < len(PATH) else None,
            "share": (got[i] / first) if first else 0.0,
        }
        for i, s in enumerate(PATH)
    ]
    side = [{"key": s.value, "label": STATE_WORDS[s], "now": now.get(s.value, 0)} for s in SIDE]
    return {"rows": rows, "side": side, "total": len(f.leads)}


# --------------------------------------------------------------------------- cost


def researched_count(db: Session, ccs: list[CampaignCompany], campaign_id: str | None) -> int:
    """Companies with a Qualifier score or at least one stored research finding."""
    q = select(Finding.campaign_id, Finding.company_id).distinct()
    if campaign_id:
        q = q.where(or_(Finding.campaign_id == campaign_id, Finding.campaign_id.is_(None)))
    pairs: set[tuple[str, str]] = set()
    any_campaign: set[str] = set()
    for cid, company_id in db.execute(q):
        if cid is None:
            any_campaign.add(company_id)
        else:
            pairs.add((cid, company_id))
    return sum(
        1
        for cc in ccs
        if cc.priority is not None
        or (cc.campaign_id, cc.company_id) in pairs
        or cc.company_id in any_campaign
    )


def cost(db: Session, f: _Facts, campaign_id: str | None) -> dict[str, Any]:
    """Spend on AI and paid data calls for the scope. A call counts for its own campaign, else its job's.
    With no campaign chosen, calls tied to no campaign (evals, CLI runs) are shown apart."""
    camp = func.coalesce(AdapterCall.campaign_id, Job.campaign_id)
    q = (
        select(camp, AdapterCall.capability, func.count(AdapterCall.id), func.sum(AdapterCall.cost_usd))
        .select_from(AdapterCall)
        .outerjoin(Job, Job.id == AdapterCall.job_id)
        .group_by(camp, AdapterCall.capability)
    )
    if campaign_id:
        q = q.where(camp == campaign_id)
    ai = data = untied = 0.0
    calls = untied_calls = 0
    for cid, capability, n, spent in db.execute(q):
        v = float(spent or 0.0)
        if cid is None:
            untied += v
            untied_calls += int(n)
            continue
        calls += int(n)
        if capability == LLM_CAPABILITY:
            ai += v
        else:
            data += v
    total = ai + data
    researched = researched_count(db, f.ccs, campaign_id)
    reached = len(f.first_out)
    replied = len(set(f.first_in) & set(f.first_out))

    def per(d: int) -> float | None:
        return total / d if d else None

    return {
        "total": total,
        "ai": ai,
        "data": data,
        "calls": calls,
        "untied": untied,
        "untied_calls": untied_calls,
        "researched": researched,
        "reached": reached,
        "replied": replied,
        "per_company": per(researched),
        "per_reached": per(reached),
        "per_reply": per(replied),
    }


# --------------------------------------------------------------------------- agent work


def agent_label(name: str) -> str:
    return name.replace("_", " ").title()


def agent_work(db: Session, now: datetime, campaign_id: str | None) -> list[dict[str, Any]]:
    """Per agent: jobs that finished in the last 7 days, failed ones, failure rate and median run time."""
    since = now - AGENT_WINDOW
    where = [
        Job.kind.like("agent.%"),
        Job.status.in_(FINISHED_OK + FINISHED_BAD),
        Job.finished_at.is_not(None),
        Job.finished_at >= since,
    ]
    if campaign_id:
        where.append(Job.campaign_id == campaign_id)
    ok: Counter[str] = Counter()
    bad: Counter[str] = Counter()
    for kind, status in db.execute(select(Job.kind, Job.status).where(*where)):
        name = kind.split(".", 1)[1]
        (ok if status in FINISHED_OK else bad)[name] += 1
    run_ms: dict[str, list[float]] = defaultdict(list)
    q = (
        select(Job.kind, func.sum(AdapterCall.duration_ms))
        .select_from(AdapterCall)
        .join(Job, Job.id == AdapterCall.job_id)
        .where(*where, Job.status.in_(FINISHED_OK))
        .group_by(Job.id, Job.kind)
    )
    for kind, ms in db.execute(q):
        if ms:
            run_ms[kind.split(".", 1)[1]].append(float(ms))
    rows = []
    for name in set(ok) | set(bad):
        done = ok[name] + bad[name]
        secs = median(run_ms[name]) / 1000 if run_ms.get(name) else None
        rows.append(
            {
                "agent": name,
                "label": agent_label(name),
                "succeeded": ok[name],
                "failed": bad[name],
                "failure_rate": pct(bad[name], done),
                "run_seconds": secs,
                "run_text": seconds_text(secs),
            }
        )
    rows.sort(key=lambda r: (-(r["succeeded"] + r["failed"]), r["label"]))
    return rows


# --------------------------------------------------------------------------- pain points (later)


def top_pain_points(db: Session, campaign_id: str | None = None, *, limit: int = 5) -> list[dict[str, Any]]:
    """The pain points named most often across the companies in scope, as
    ``[{"label": str, "companies": int}]``, most common first.

    Counted from each company's latest summary (services/company_summary: one per company before drafting,
    each pain point citing stored findings). Empty until a summary exists; the Analytics page then hides the
    section."""
    from paralax.services.company_summary import top_pain_points as counted

    return counted(db, campaign_id, limit=limit)


# --------------------------------------------------------------------------- everything


def insights(db: Session, now: datetime, f: _Facts, *, campaign_id: str | None) -> dict[str, Any]:
    """All the lead-insight sections for the Analytics page, for one campaign or all of them."""
    industry_of = industry_names(db, f.ccs)
    return {
        "by_priority": companies_by_priority(f.ccs, industry_of),
        "exclusions": exclusion_reasons(f.ccs),
        "reply_by": reply_rates(f, industry_of),
        "speed": response_speed(db, f),
        "enquiry_speed": enquiry_speed(db, campaign_id),
        "drop_off": drop_off(db, f, campaign_id),
        "cost": cost(db, f, campaign_id),
        "agent_work": agent_work(db, now, campaign_id),
        "pain_points": top_pain_points(db, campaign_id),
    }
