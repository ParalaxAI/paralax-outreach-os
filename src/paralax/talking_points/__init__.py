"""Dated, cited talking points for approved companies and their named people (owner task, 10 Nov 2026).

Call contract (see ``collect.py``):
    collect_talking_points(session, campaign_company_id, *, clock, job_id=None, adapters=None, config=None,
                           force=False) -> summary dict   (adds + flushes; the caller commits)
    collect_talking_points_safely(...)  same, never raises (pipeline use)
    collect_for_campaign(session, campaign_id, *, clock, ...) -> {campaign_company_id: summary}
Job kind ``talking_points.collect`` (``orchestrator/talking_points.py``) runs them from the queue.
"""

from paralax.talking_points.collect import (
    collect_for_campaign,
    collect_talking_points,
    collect_talking_points_safely,
    load_config,
)

__all__ = ["collect_for_campaign", "collect_talking_points", "collect_talking_points_safely", "load_config"]
