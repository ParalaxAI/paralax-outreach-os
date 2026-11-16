"""``GET /r/{report_id}/{token}``: the one page a prospect opens (jab 2). No login.

Only a link made by ``services.report_links`` works (the token is an HMAC of the report id). The page is
the stored report, served inside the same sandboxing Content-Security-Policy as the dashboard's copy: no
script, no network, no forms. Search engines are told not to index it. A company the campaign has
excluded is not served."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from paralax.db.models import CampaignCompany, Report
from paralax.services.report_links import token_ok
from paralax.storage.blobs import BlobStore
from paralax.web.deps import get_db
from paralax.web.routes.research import _sandboxed

router = APIRouter()


@router.get("/r/{report_id}/{token}")
async def public_report(
    report_id: str,
    token: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
):
    settings = request.app.state.settings
    if not token_ok(settings.secret_key.get_secret_value(), report_id, token):
        raise HTTPException(status_code=404, detail="Not found.")
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Not found.")
    cc = db.get(CampaignCompany, report.campaign_company_id)
    if cc is None or cc.status == "excluded":
        raise HTTPException(status_code=404, detail="Not found.")
    html = report.body_html
    if not html and report.blob_key:
        try:
            html = BlobStore(settings.blob_dir).get(report.blob_key).decode("utf-8", errors="replace")
        except (OSError, ValueError):
            html = ""
    if not html:
        raise HTTPException(status_code=404, detail="Not found.")
    resp = _sandboxed(html, "text/html; charset=utf-8")
    resp.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp
