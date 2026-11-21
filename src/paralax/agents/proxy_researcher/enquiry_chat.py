"""Say in the Proxy Researcher's chat what it decided about the test WhatsApp enquiry for one company.

Called from the pipeline's after-run hook (inside the job's transaction), never from ``run``. It reads the
per-company decision the agent already returns: ``output.internal.methods.whatsapp_enquiry`` =
``{status: started|deferred|skipped|refused, reason, rule, refs, next_at}`` (methods/whatsapp_enquiry.start).
Nothing is posted when the enquiry was not part of this run's plan. The same line is posted once per chat
(``post_update`` de-duplicates), so retries stay quiet.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from paralax.core.clock import Clock

AGENT = "proxy_researcher"


def enquiry_decision(output: Mapping[str, Any]) -> dict[str, Any] | None:
    detail = ((output.get("internal") or {}).get("methods") or {}).get("whatsapp_enquiry")
    return dict(detail) if isinstance(detail, Mapping) and detail.get("status") else None


def _where_listed(session: Session, refs: Mapping[str, Any]) -> str:
    from paralax.db.models import ResearchEnquiry

    e = session.get(ResearchEnquiry, str(refs.get("enquiry_id") or "")) if refs.get("enquiry_id") else None
    src = str(e.target_source_url or "") if e is not None else ""
    if src.startswith(("http://", "https://")):
        host = urlparse(src).netloc.removeprefix("www.")
        return f" on {host}" if host else ""
    return ""


def decision_line(session: Session, name: str, detail: Mapping[str, Any]) -> str:
    status = str(detail.get("status") or "")
    reason = str(detail.get("reason") or "").strip().removeprefix("no enquiry: ").rstrip(".")
    rule = str(detail.get("rule") or "").strip()
    if status == "started":
        where = _where_listed(session, detail.get("refs") or {})
        return (
            f"Sending a test enquiry to {name} to measure how fast and how well they reply: "
            f"their WhatsApp number is listed publicly{where}."
        )
    if status == "deferred":
        return (
            f"Holding the test enquiry to {name} for now: {reason or 'sending is not allowed yet'}. "
            "I will try again when sending is allowed."
        )
    if status == "refused":
        return f"Not messaging {name}: a locked rule stops it{f' ({rule})' if rule else ''}: {reason}."
    return f"Not messaging {name}: {reason or 'nothing to do'}."


def post_enquiry_decision(
    session: Session, *, campaign_company_id: str | None, output: Mapping[str, Any], clock: Clock
) -> str | None:
    """Post this company's enquiry decision in the Proxy Researcher's chat. Returns the line, or None."""
    from paralax.db.models import CampaignCompany, Company
    from paralax.services.agent_chat import post_update

    detail = enquiry_decision(output)
    if detail is None or not campaign_company_id:
        return None
    cc = session.get(CampaignCompany, campaign_company_id)
    company = session.get(Company, cc.company_id) if cc is not None else None
    if cc is None or company is None:
        return None
    line = decision_line(session, company.name, detail)
    post_update(session, agent=AGENT, campaign_id=cc.campaign_id, body=line, clock=clock)
    return line
