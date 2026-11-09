"""Handover acceptance: what Agent 9 (Copywriter) requires from Agent 5 (SOP Agent 5 rule, RB-028).

Every P1/P2 company has a rank (or an explicit "insufficient peers" statement) and a one-sentence headline
fact of at most 30 words. Checked on the agent output (``check_output``) or on the stored reports
(``check_campaign``); ``record_handover`` also writes a ``HandoverCheck`` row.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from paralax.agents.report_builder.pages import one_sentence
from paralax.core.clock import Clock

FROM_AGENT, TO_AGENT = "report_builder", "copywriter"
_NO_RANK = re.compile(r"no rank yet|insufficient peers|too few to rank", re.I)
MAX_WORDS = 30


def entry_reason(*, rank: Any, rank_mode: str | None, rank_text: str, headline: str) -> str | None:
    """None when acceptable; else the reason."""
    if not headline:
        return "no_headline"
    if not one_sentence(headline) or len(headline.split()) > MAX_WORDS:
        return "headline_not_one_sentence"
    has_rank = rank_mode in ("ordinal", "count") or rank is not None
    if not has_rank and not _NO_RANK.search(rank_text or "") and not _NO_RANK.search(headline):
        return "no_rank_and_no_insufficient_peers_statement"
    return None


def check_output(output: Mapping[str, Any]) -> dict[str, Any]:
    complete, incomplete = [], {}
    for c in output.get("companies") or []:
        if c.get("priority") not in (1, 2):
            continue
        cc = c.get("campaign_company_id")
        if c.get("page") is None:
            incomplete[cc] = c.get("reason") or "no_page"
            continue
        why = entry_reason(
            rank=c.get("rank"),
            rank_mode=c.get("rank_mode"),
            rank_text=c.get("rank_text") or "",
            headline=c.get("headline") or "",
        )
        if why:
            incomplete[cc] = why
        else:
            complete.append(cc)
    total = len(complete) + len(incomplete)
    return {
        "handover_allowed": bool(total) and not incomplete,
        "complete": complete,
        "incomplete": incomplete,
        "share_complete": (len(complete) / total) if total else None,
    }


def check_campaign(session: Session, campaign_id: str) -> dict[str, Any]:
    from paralax.agents.proxy_researcher.acceptance import p1_p2_campaign_companies
    from paralax.agents.report_builder.persist import latest_report

    complete, incomplete = [], {}
    for cc in p1_p2_campaign_companies(session, campaign_id):
        rep = latest_report(session, cc.id)
        if rep is None:
            incomplete[cc.id] = "no_report"
            continue
        rank_text = _rank_text(rep.body_html)
        mode = (
            "ordinal"
            if rep.rank is not None
            else ("count" if re.search(r"of the other \d+", rank_text) else None)
        )
        why = entry_reason(rank=rep.rank, rank_mode=mode, rank_text=rank_text, headline=rep.headline)
        if why:
            incomplete[cc.id] = why
        else:
            complete.append(cc.id)
    total = len(complete) + len(incomplete)
    return {
        "handover_allowed": bool(total) and not incomplete,
        "complete": complete,
        "incomplete": incomplete,
        "share_complete": (len(complete) / total) if total else None,
    }


def _rank_text(html: str) -> str:
    m = re.search(r'<p class="rank">(.*?)</p>', html or "", re.S)
    return re.sub(r"<[^>]+>", " ", m.group(1)) if m else ""


def record_handover(session: Session, campaign_id: str, *, clock: Clock) -> dict[str, Any]:
    from paralax.agents.handover import check_handover

    holder: dict[str, Any] = {}

    def fn() -> tuple[bool, list[str]]:
        holder.update(check_campaign(session, campaign_id))
        return bool(holder["handover_allowed"]), [f"{k}:{v}" for k, v in holder["incomplete"].items()]

    check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent=TO_AGENT,
        subject_type="campaign",
        subject_id=campaign_id,
        check_fn=fn,
        clock=clock,
    )
    return holder
