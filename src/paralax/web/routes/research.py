"""Research pages: per campaign, the companies with their findings, Qualifier scores, reports and peers.

Report HTML and evidence files are served from dedicated routes with a sandboxing Content-Security-Policy, so
stored HTML can never run script or reach the dashboard's origin.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.db.models import Campaign, CampaignCompany, Company, Evidence, Finding, Report, User
from paralax.db.models.campaigns import listed_campaigns
from paralax.services import research_views as rv
from paralax.services import trail_view
from paralax.services.company_summary import view as company_summary_view
from paralax.storage.blobs import BlobStore
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import render

router = APIRouter()

# Stored HTML/evidence: no scripts, no network, no forms; only inline styles and data: images.
SANDBOX_CSP = (
    "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
    "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
)


def _sandboxed(body: bytes | str, media_type: str) -> Response:
    resp = Response(content=body, media_type=media_type)
    resp.headers["Content-Security-Policy"] = SANDBOX_CSP
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


def _campaign(db: Session, campaign_id: str) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return campaign


@router.get("/research")
async def research_hub(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    campaigns = db.scalars(listed_campaigns().order_by(Campaign.created_at.desc())).all()
    companies = dict(
        db.execute(
            select(CampaignCompany.campaign_id, func.count(CampaignCompany.id)).group_by(
                CampaignCompany.campaign_id
            )
        ).all()
    )
    reported = dict(
        db.execute(
            select(CampaignCompany.campaign_id, func.count(func.distinct(Report.campaign_company_id)))
            .join(Report, Report.campaign_company_id == CampaignCompany.id)
            .group_by(CampaignCompany.campaign_id)
        ).all()
    )
    findings = dict(
        db.execute(select(Finding.campaign_id, func.count(Finding.id)).group_by(Finding.campaign_id)).all()
    )
    return render(
        request,
        db,
        "research_hub.html",
        {"campaigns": campaigns, "companies": companies, "reported": reported, "findings": findings},
    )


@router.get("/campaigns/{campaign_id}/research")
async def research_index(
    campaign_id: str,
    request: Request,
    step: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    campaign = _campaign(db, campaign_id)
    step = step if step in rv.INDEX_FILTERS else ""
    all_rows = rv.research_index(db, campaign.id)
    return render(
        request,
        db,
        "research_index.html",
        {
            "campaign": campaign,
            "rows": rv.filter_index(all_rows, step),
            "total": len(all_rows),
            "step": step,
            "filters": rv.INDEX_FILTERS,
            "score_labels": rv.SCORE_LABELS,
        },
    )


@router.get("/campaigns/{campaign_id}/research/{cc_id}")
async def research_company(
    campaign_id: str,
    cc_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    campaign = _campaign(db, campaign_id)
    cc = db.get(CampaignCompany, cc_id)
    if cc is None or cc.campaign_id != campaign.id:
        raise HTTPException(status_code=404, detail="Company not found in this campaign.")
    company = db.get(Company, cc.company_id)
    findings = rv.company_findings(db, cc)
    reports = rv.report_versions(db, cc.id)
    industries = rv.industry_names(db, campaign.id)
    return render(
        request,
        db,
        "research_company.html",
        {
            "campaign": campaign,
            "cc": cc,
            "company": company,
            "industry": industries.get(cc.industry_id or "", ""),
            "scores": cc.scores or {},
            "score_keys": rv.SCORE_KEYS,
            "score_labels": rv.SCORE_LABELS,
            "reasons": rv.qualifier_reasons(db, cc),
            "findings": findings,
            "finding_labels": {fr.finding.id: rv.finding_label(fr.finding) for fr in findings},
            "reports": reports,
            "report": reports[0] if reports else None,
            "peers": rv.peer_view(db, cc),
            "trail": trail_view.company_trail(db, cc.company_id),
            "trail_release": trail_view.RELEASE_DATE,
            "summary": company_summary_view(db, cc.id),
        },
    )


@router.get("/reports/{report_id}/page")
async def report_page(
    report_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    """The stored one-page report, as stored, inside a sandbox (no script, no network)."""
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    html = report.body_html
    if not html and report.blob_key:
        store = BlobStore(request.app.state.settings.blob_dir)
        try:
            html = store.get(report.blob_key).decode("utf-8", errors="replace")
        except (OSError, ValueError):
            html = ""
    if not html:
        raise HTTPException(status_code=404, detail="The report HTML is not stored on this machine.")
    return _sandboxed(html, "text/html; charset=utf-8")


@router.get("/evidence/{evidence_id}")
async def evidence_file(
    evidence_id: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    """An evidence snapshot as plain text (page HTML is shown as source, never rendered)."""
    ev = db.get(Evidence, evidence_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Evidence not found.")
    store = BlobStore(request.app.state.settings.blob_dir)
    try:
        data = store.get(ev.blob_key)
    except (OSError, ValueError):
        raise HTTPException(
            status_code=404, detail="The evidence file is not stored on this machine."
        ) from None
    kind = (ev.blob_key or "").split("/", 1)[0]
    if kind == "screenshot" and data[:8] == b"\x89PNG\r\n\x1a\n":
        return _sandboxed(data, "image/png")
    return _sandboxed(data, "text/plain; charset=utf-8")
