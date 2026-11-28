"""Read-only queries behind the dashboard's research and pipeline pages. Nothing here writes.

- ``research_index``: the companies of one campaign with priority, scores, finding counts and latest report.
- ``company_findings`` / ``qualifier_reasons`` / ``report_versions``: one campaign company's findings with
  evidence, the Qualifier's logged reasoning, and its report versions.
- ``peer_view``: the peer set rebuilt the way the Report Builder builds it (same industry group inside the
  campaign, the metric ``choose_metric`` picks, the comparable set of ``comparable_set``), from stored
  findings.
- ``pipeline``: counts per step, found -> merged -> scored -> researched -> reported -> written -> approved
  -> sent -> replied / STOP, derived from the database. A step that cannot be derived has ``count=None``
  and a note.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from paralax.db.models import (
    Approval,
    Campaign,
    CampaignCompany,
    Company,
    DecisionLog,
    Evidence,
    Finding,
    Industry,
    Job,
    Lead,
    Message,
    Report,
    Suppression,
)

RESEARCH_AGENT = "proxy_researcher"
OUT_APPROVED_OR_LATER = ("approved", "scheduled", "sending", "sent", "delivered", "bounced", "failed")
OUT_SENT = ("sent", "delivered", "bounced")
STOP_REASONS = ("opt_out", "stop", "asked_to_stop", "unsubscribe")
SCORE_KEYS = ("size", "hard_intent", "soft_intent")
SCORE_LABELS = {"size": "Size", "hard_intent": "Hard intent", "soft_intent": "Soft intent"}


# ------------------------------------------------------------------------------------------ helpers


def _campaign_ccs(db: Session, campaign_id: str) -> list[CampaignCompany]:
    return list(db.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign_id)))


def _finding_scope(campaign_id: str):  # type: ignore[no-untyped-def]
    return or_(Finding.campaign_id == campaign_id, Finding.campaign_id.is_(None))


def latest_reports(db: Session, cc_ids: list[str]) -> dict[str, Report]:
    if not cc_ids:
        return {}
    out: dict[str, Report] = {}
    for r in db.scalars(
        select(Report).where(Report.campaign_company_id.in_(cc_ids)).order_by(Report.version)
    ):
        out[r.campaign_company_id] = r  # highest version wins
    return out


def industry_names(db: Session, campaign_id: str) -> dict[str, str]:
    return {i.id: i.name for i in db.scalars(select(Industry).where(Industry.campaign_id == campaign_id))}


# ------------------------------------------------------------------------------------------ index


@dataclass
class IndexRow:
    cc: CampaignCompany
    company: Company
    industry: str
    findings: int
    research_findings: int
    report: Report | None
    scores: dict[str, Any]


def research_index(db: Session, campaign_id: str) -> list[IndexRow]:
    ccs = _campaign_ccs(db, campaign_id)
    if not ccs:
        return []
    companies = {
        c.id: c for c in db.scalars(select(Company).where(Company.id.in_([c.company_id for c in ccs])))
    }
    counts: Counter[str] = Counter()
    research: Counter[str] = Counter()
    for company_id, captured_by, n in db.execute(
        select(Finding.company_id, Finding.captured_by, func.count(Finding.id))
        .where(Finding.company_id.in_(list(companies)), _finding_scope(campaign_id))
        .group_by(Finding.company_id, Finding.captured_by)
    ):
        counts[company_id] += int(n)
        if captured_by == RESEARCH_AGENT:
            research[company_id] += int(n)
    reports = latest_reports(db, [c.id for c in ccs])
    industries = industry_names(db, campaign_id)
    rows = [
        IndexRow(
            cc=cc,
            company=companies[cc.company_id],
            industry=industries.get(cc.industry_id or "", ""),
            findings=counts[cc.company_id],
            research_findings=research[cc.company_id],
            report=reports.get(cc.id),
            scores={k: ((cc.scores or {}).get(k) or {}).get("value") for k in SCORE_KEYS},
        )
        for cc in ccs
        if cc.company_id in companies
    ]
    rows.sort(
        key=lambda r: (
            r.cc.priority or 9,
            (r.cc.scores or {}).get("rank") or 9999,
            r.company.name.lower(),
        )
    )
    return rows


def filter_index(rows: list[IndexRow], step: str) -> list[IndexRow]:
    if step == "scored":
        return [r for r in rows if r.cc.priority is not None]
    if step == "researched":
        return [r for r in rows if r.research_findings]
    if step == "reported":
        return [r for r in rows if r.report is not None]
    return rows


INDEX_FILTERS = {
    "": "All companies",
    "scored": "Scored by the Qualifier",
    "researched": "Researched (Proxy Researcher findings)",
    "reported": "With a report",
}


# ------------------------------------------------------------------------------------------ peers


@dataclass
class PeerRow:
    name: str
    campaign_company_id: str
    value: Any
    unit: str
    censored: bool
    observed_at: datetime | None
    is_self: bool

    @property
    def value_display(self) -> str:
        if self.value is None:
            return "—"
        try:
            num = f"{float(self.value):g}"
        except (TypeError, ValueError):
            return str(self.value)
        unit = {"percent": "%", "count": "", "bool": ""}.get(self.unit, f" {self.unit}" if self.unit else "")
        return f"{num}{unit}"


@dataclass
class PeerView:
    industry: str
    metric: str | None = None
    metric_plain: str = ""
    direction: str = ""
    rows: list[PeerRow] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    group_size: int = 0
    note: str = ""


def _report_builder_cfg() -> dict[str, Any]:
    from paralax.agents.knowledge import AGENTS_ROOT, load_yaml_file

    path = AGENTS_ROOT / "report_builder" / "defaults.yaml"
    try:
        data = load_yaml_file(path)
    except Exception:  # noqa: BLE001 - a half-edited defaults file must not break the page
        return {}
    return data if isinstance(data, dict) else {}


def _sort_value(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("inf")


def peer_view(db: Session, cc: CampaignCompany) -> PeerView:
    """The peers this company was (or would be) ranked against, rebuilt from stored findings."""
    try:
        from paralax.agents.proxy_researcher.agent import industry_key
        from paralax.agents.report_builder.agent import db_finding
        from paralax.agents.report_builder.pages import (
            METRIC_PLAIN,
            BuildInput,
            choose_metric,
            comparable_set,
        )
        from paralax.agents.report_builder.stats import direction_of
    except Exception as exc:  # noqa: BLE001 - agent code being edited must not take the page down
        return PeerView(
            industry="", note=f"Peer set unavailable: the Report Builder code did not load ({exc})."
        )

    industries = {i.id: i for i in db.scalars(select(Industry).where(Industry.campaign_id == cc.campaign_id))}

    def key_of(c: CampaignCompany) -> str:
        ind = industries.get(c.industry_id) if c.industry_id else None
        return industry_key(ind.name) if ind else "default"

    ccs = _campaign_ccs(db, cc.campaign_id)
    group = key_of(cc)
    members = [c for c in ccs if key_of(c) == group]
    by_company = {c.company_id: c for c in members}
    names = {
        by_company[c.id].id: c.name
        for c in db.scalars(select(Company).where(Company.id.in_(list(by_company))))
    }
    rows = db.scalars(
        select(Finding)
        .where(Finding.campaign_id == cc.campaign_id, Finding.company_id.in_(list(by_company)))
        .order_by(Finding.observed_at, Finding.id)
    ).all()
    findings = [db_finding(r, [], by_company[r.company_id].id) for r in rows]
    cfg = _report_builder_cfg()
    view = PeerView(industry=group, group_size=len(members))
    metric = choose_metric(BuildInput(findings=findings, names=names, industry=group, cfg=cfg), cc.id)
    if metric is None:
        view.note = "No comparable measured finding for this company, so it was not ranked."
        return view
    direction = direction_of(metric, cfg.get("metric_direction")) or "lower_better"
    cset, excluded = comparable_set(findings, metric, cc.id)
    view.metric = metric
    view.metric_plain = METRIC_PLAIN.get(metric, metric.replace("_", " "))
    view.direction = direction
    view.excluded = sorted({names.get(x, "") for x in excluded if names.get(x)})
    peer_rows = [
        PeerRow(
            name=names.get(str(f["company_id"]), "?"),
            campaign_company_id=str(f["company_id"]),
            value=f.get("value"),
            unit=str(f.get("unit") or ""),
            censored=bool(f.get("censored")),
            observed_at=f.get("observed_at"),
            is_self=str(f["company_id"]) == cc.id,
        )
        for f in cset
    ]
    higher_better = direction == "higher_better"
    peer_rows.sort(
        key=lambda p: (
            p.censored,
            -_sort_value(p.value)
            if higher_better and _sort_value(p.value) != float("inf")
            else _sort_value(p.value),
            p.name.lower(),
        )
    )
    view.rows = peer_rows
    return view


# ------------------------------------------------------------------------------------------ one company


@dataclass
class FindingRow:
    finding: Finding
    evidence: list[Evidence]
    value_display: str


def _value_display(f: Finding) -> str:
    extra = f.extra or {}
    if extra.get("display") not in (None, ""):
        base = str(extra["display"])
    elif f.value_num is not None:
        base = f"{f.value_num:g}"
    else:
        return ""
    unit = f.unit or ""
    numeric = re.fullmatch(r"-?\d+(?:\.\d+)?", base) is not None
    if not unit or not numeric or unit in ("count", "bool") or "_" in unit:
        return base
    return f"{base}%" if unit == "percent" else f"{base} {unit}"


def finding_label(f: Finding) -> str:
    """A short plain label for a finding, e.g. 'branch count (website check)'."""
    metric = (f.metric_key or "").removeprefix("qualifier.").replace("_", " ")
    method = (f.method or "").replace("_", " ")
    return f"{metric} ({method})" if metric and method else (metric or method or f.kind)


def company_findings(db: Session, cc: CampaignCompany) -> list[FindingRow]:
    rows = list(
        db.scalars(
            select(Finding)
            .where(Finding.company_id == cc.company_id, _finding_scope(cc.campaign_id))
            .order_by(Finding.captured_by, Finding.method, Finding.metric_key, Finding.observed_at)
        )
    )
    ev: dict[str, list[Evidence]] = {}
    if rows:
        for e in db.scalars(
            select(Evidence)
            .where(Evidence.finding_id.in_([r.id for r in rows]))
            .order_by(Evidence.captured_at)
        ):
            ev.setdefault(e.finding_id, []).append(e)
    return [FindingRow(finding=r, evidence=ev.get(r.id, []), value_display=_value_display(r)) for r in rows]


def qualifier_reasons(db: Session, cc: CampaignCompany) -> list[DecisionLog]:
    return list(
        db.scalars(
            select(DecisionLog)
            .where(
                DecisionLog.agent == "qualifier",
                DecisionLog.company_id == cc.company_id,
                or_(DecisionLog.campaign_id == cc.campaign_id, DecisionLog.campaign_id.is_(None)),
            )
            .order_by(DecisionLog.created_at, DecisionLog.id)
        )
    )


def report_versions(db: Session, cc_id: str) -> list[Report]:
    return list(
        db.scalars(select(Report).where(Report.campaign_company_id == cc_id).order_by(Report.version.desc()))
    )


# ------------------------------------------------------------------------------------------ pipeline


@dataclass
class Step:
    key: str
    label: str
    count: int | None
    href: str | None = None
    note: str = ""
    detail: str = ""


def _listings_found(db: Session, campaign_id: str) -> tuple[int | None, str]:
    jobs = db.scalars(
        select(Job)
        .where(Job.campaign_id == campaign_id, Job.kind == "agent.market_mapper", Job.status == "succeeded")
        .order_by(Job.finished_at.desc(), Job.created_at.desc())
    ).all()
    for job in jobs:
        stats = ((job.result or {}).get("output") or {}).get("stats") or {}
        if isinstance(stats.get("listings"), int):
            rejected = stats.get("rejected")
            extra = f"; {rejected} rejected by the pre-filter" if rejected else ""
            return stats["listings"], f"Map listings the Market Mapper read (its latest run{extra})."
    return None, "Not recorded: no finished Market Mapper run with listing stats for this campaign."


def pipeline(db: Session, campaign: Campaign) -> list[Step]:
    cid = campaign.id
    base = f"/campaigns/{cid}/research"
    ccs = _campaign_ccs(db, cid)
    cc_ids = [c.id for c in ccs]
    company_ids = [c.company_id for c in ccs]

    found, found_note = _listings_found(db, cid)

    pri = Counter(c.priority for c in ccs if c.priority is not None)
    scored = sum(pri.values())
    excluded = sum(1 for c in ccs if c.status == "excluded")
    scored_detail = " · ".join(f"P{p}: {pri[p]}" for p in sorted(pri))
    if excluded:
        scored_detail = f"{scored_detail} · excluded: {excluded}".strip(" ·")

    researched = 0
    if company_ids:
        researched = int(
            db.scalar(
                select(func.count(func.distinct(Finding.company_id))).where(
                    Finding.company_id.in_(company_ids),
                    Finding.captured_by == RESEARCH_AGENT,
                    _finding_scope(cid),
                )
            )
            or 0
        )
    reported = 0
    if cc_ids:
        reported = int(
            db.scalar(
                select(func.count(func.distinct(Report.campaign_company_id))).where(
                    Report.campaign_company_id.in_(cc_ids)
                )
            )
            or 0
        )

    out_status = Counter(
        dict(
            db.execute(
                select(Message.status, func.count(Message.id))
                .join(Lead, Lead.id == Message.lead_id)
                .where(Lead.campaign_id == cid, Message.direction == "out")
                .group_by(Message.status)
            ).all()
        )
    )
    written = sum(out_status.values())
    approved = sum(out_status[s] for s in OUT_APPROVED_OR_LATER)
    sent = sum(out_status[s] for s in OUT_SENT)
    waiting = out_status["in_sample"] + out_status["checked"] + out_status["draft"]
    blocked = out_status["blocked"]

    from paralax.services.traffic import real_replies

    campaign_lead_ids = list(db.scalars(select(Lead.id).where(Lead.campaign_id == cid)))
    inbound = [(m.id, m.lead_id) for m in real_replies(db, campaign_lead_ids)]  # no auto-replies, no tests
    replied = len({lead_id for _, lead_id in inbound})
    inbound_lead = {mid: lead_id for mid, lead_id in inbound}
    out_lead = {
        mid: lead_id
        for mid, lead_id in db.execute(
            select(Message.id, Message.lead_id)
            .join(Lead, Lead.id == Message.lead_id)
            .where(Lead.campaign_id == cid, Message.direction == "out")
        )
    }
    stop_leads: set[str] = set()
    for (source,) in db.execute(select(Suppression.source).where(Suppression.reason.in_(STOP_REASONS))):
        src = source or ""
        if src.startswith("inbound:") and src[len("inbound:") :] in inbound_lead:
            stop_leads.add(inbound_lead[src[len("inbound:") :]])
        elif src.startswith("unsubscribe:") and src[len("unsubscribe:") :] in out_lead:
            stop_leads.add(out_lead[src[len("unsubscribe:") :]])  # pressed unsubscribe in an email
    dnc = int(
        db.scalar(select(func.count(Lead.id)).where(Lead.campaign_id == cid, Lead.state == "do_not_contact"))
        or 0
    )

    leads_href = f"/leads?campaign_id={cid}"
    approved_note = (
        "Out messages approved at the sample gate or later (scheduled, sent, delivered, bounced, failed)."
    )
    if waiting:
        approved_note += f" {waiting} still waiting for review."
    if blocked:
        approved_note += f" {blocked} blocked by a send gate."
    return [
        Step("found", "Found", found, None, found_note),
        Step("merged", "Merged", len(ccs), base, "Companies after merging duplicate listings."),
        Step(
            "scored",
            "Scored",
            scored,
            f"{base}?step=scored",
            "Companies the Qualifier gave a priority.",
            scored_detail,
        ),
        Step(
            "researched",
            "Researched",
            researched,
            f"{base}?step=researched",
            "Companies with at least one Proxy Researcher finding (P1/P2 are researched).",
        ),
        Step("reported", "Reported", reported, f"{base}?step=reported", "Companies with a one-page report."),
        Step("written", "Written", written, leads_href, "Outbound messages drafted by the Copywriter."),
        Step("approved", "Approved", approved, "/approvals", approved_note),
        Step(
            "sent", "Sent", sent, leads_href, "Messages handed to the provider (sent, delivered or bounced)."
        ),
        Step(
            "replied",
            "Replied",
            replied,
            leads_href,
            "Leads with at least one inbound reply (out-of-office auto-replies are not counted).",
        ),
        Step(
            "stop",
            "STOP",
            len(stop_leads),
            "/suppression",
            "Leads who asked to stop in a reply or pressed unsubscribe in an email (added to do-not-contact)."
            + (f" {dnc} lead(s) of this campaign are now do-not-contact." if dnc else ""),
        ),
    ]


def campaign_approvals(db: Session, campaign_id: str) -> list[Approval]:
    return list(
        db.scalars(select(Approval).where(Approval.campaign_id == campaign_id).order_by(Approval.created_at))
    )
