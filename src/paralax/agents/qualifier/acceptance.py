"""SOP acceptance rule for the Qualifier's handover (what Agents 3 and 4 check before using a scored company).

"Every score has a source link or a note on how it was judged" (PLAYBOOK acceptance rule; QL-004, QL-028,
QL-038): every score above 0 cites findings that exist and carry a source URL (or a how_judged note); the
priority follows QL-022/QL-023 from the stored scores; rank, flags and the version stamp are present. Excluded
companies are never handed over. Recorded as a ``HandoverCheck`` (qualifier -> buyer_mapper by default).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.handover import check_handover
from paralax.agents.qualifier.persist import SCORE_KEYS, _cfg
from paralax.agents.qualifier.scoring import priority_of
from paralax.core.clock import Clock
from paralax.db.models import CampaignCompany, Finding

FROM_AGENT = "qualifier"


def qualifier_handover_failures(session: Session, campaign_company_id: str) -> list[str]:
    cc = session.get(CampaignCompany, campaign_company_id)
    if cc is None:
        return ["unknown campaign company"]
    if cc.status == "excluded":
        return [f"excluded ({(cc.scores or {}).get('excluded')}): not handed over"]
    if cc.status != "qualified":
        return [f"status is {cc.status!r}, not qualified"]
    sc = dict(cc.scores or {})
    fails: list[str] = []
    values: dict[str, int] = {}
    for k in SCORE_KEYS:
        s = sc.get(k)
        if not isinstance(s, dict) or not isinstance(s.get("value"), int) or not 0 <= s["value"] <= 3:
            fails.append(f"{k}: missing or not 0-3")
            continue
        values[k] = s["value"]
        if s["value"] == 0:
            continue
        fids = list(s.get("finding_ids") or [])
        if not fids:
            fails.append(f"{k} = {s['value']} cites no finding")
            continue
        rows = {f.id: f for f in session.scalars(select(Finding).where(Finding.id.in_(fids)))}
        for fid in fids:
            f = rows.get(fid)
            if f is None:
                fails.append(f"{k}: finding {fid} does not exist")
            elif not (f.source_url or "").strip() and not (s.get("how_judged") or "").strip():
                fails.append(f"{k}: finding {fid} has no source link and the score has no how_judged note")
    if len(values) == len(SCORE_KEYS):
        p, _ = priority_of(values["size"], values["hard_intent"], values["soft_intent"], _cfg(None))
        if cc.priority != p:
            fails.append(f"priority {cc.priority} does not follow the scores (P{p})")
    if not isinstance(sc.get("rank"), int):
        fails.append("no rank")
    if not isinstance(sc.get("flags"), list):
        fails.append("no flags list")
    v = sc.get("version") or {}
    if not v.get("playbook") or not v.get("defaults_sha256"):
        fails.append("no version stamp")
    return fails


def check_qualifier_handover(
    session: Session, campaign_company_id: str, *, clock: Clock, to_agent: str = "buyer_mapper"
) -> bool:
    return check_handover(
        session,
        from_agent=FROM_AGENT,
        to_agent=to_agent,
        subject_type="campaign_company",
        subject_id=campaign_company_id,
        check_fn=lambda: qualifier_handover_failures(session, campaign_company_id),
        clock=clock,
    )
