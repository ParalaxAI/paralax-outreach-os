"""ORM session hooks.

``before_flush``: every new Lead gets its PDPL lawful-basis record in the same flush, whichever code path
created it (agents, pipeline, demo, tests). See ``compliance/lawful_basis.py``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session


@event.listens_for(Session, "before_flush")
def _lawful_basis_for_new_leads(session: Session, flush_context: Any, instances: Any) -> None:
    from paralax.db.models import Lead

    new_leads = [o for o in session.new if isinstance(o, Lead)]
    if not new_leads:
        return
    from paralax.compliance.lawful_basis import ensure_for_new_lead

    for lead in new_leads:
        ensure_for_new_lead(session, lead)
