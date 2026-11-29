"""Write a Report Builder result: one versioned ``Report`` row per company page (RB-026 living document).

``persist(session, result, *, campaign_id, clock) -> dict`` renders each page to HTML, stores the HTML in the
blob store (content-addressed) and adds a ``Report`` row with ``body_html``, ``blob_key``, ``headline``,
``headline_finding_id``, ``rank`` (ordinal ranks only), ``peers`` (n) and ``data_as_of``.

Idempotent and history-keeping: the page content (without its version) is hashed into the HTML
(``<meta name="paralax-content-hash">``). Same content as the latest version -> nothing is written. Changed
content -> a NEW row with version + 1 and a one-line change note; earlier versions are never touched.
Adds and flushes only; the caller commits.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.agents.report_builder.render import render_page
from paralax.core.clock import Clock
from paralax.storage.blobs import BlobStore, default_store

AGENT = "report_builder"
_HASH_META = re.compile(r'<meta name="paralax-content-hash" content="([0-9a-f]{64})">')
_VOLATILE = ("version",)


def content_hash(page: Mapping[str, Any]) -> str:
    stable = {k: v for k, v in page.items() if k not in _VOLATILE}
    stable["footer"] = re.sub(r"\s*·\s*v\d+\s*$", "", str(stable.get("footer") or ""))
    raw = json.dumps(stable, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def latest_report(session: Session, campaign_company_id: str) -> Any:
    from paralax.db.models import Report

    return session.scalars(
        select(Report)
        .where(Report.campaign_company_id == campaign_company_id)
        .order_by(Report.version.desc())
        .limit(1)
    ).first()


def change_note(prev: Any, entry: Mapping[str, Any], page: Mapping[str, Any]) -> str:
    if prev is None:
        return ""
    notes = []
    if prev.peers != entry.get("peers"):
        notes.append(f"peers {prev.peers} -> {entry.get('peers')}")
    rank = entry.get("rank")
    if prev.rank != rank:
        notes.append(
            f"rank {prev.rank if prev.rank is not None else 'none'} -> {rank if rank is not None else 'none'}"
        )
    new_date = page.get("data_as_of")
    if new_date and prev.data_as_of and prev.data_as_of.date().isoformat() != new_date:
        notes.append(f"data date {prev.data_as_of.date().isoformat()} -> {new_date}")
    if prev.headline != (page.get("headline") or {}).get("text"):
        notes.append("headline updated")
    return "; ".join(notes) or "findings updated; all ranks recomputed"


def _data_as_of(page: Mapping[str, Any], clock: Clock) -> datetime:
    v = page.get("data_as_of")
    if v:
        return datetime.fromisoformat(str(v)[:10]).replace(tzinfo=UTC)
    return clock.now()


def persist(
    session: Session,
    result: Any,
    *,
    campaign_id: str | None,
    clock: Clock,
    blobs: BlobStore | None = None,
) -> dict[str, Any]:
    from paralax.db.events import record_event
    from paralax.db.models import Report

    store = blobs or default_store()
    output = getattr(result, "output", None) or {}
    campaign_id = campaign_id or output.get("campaign_id")
    out: dict[str, Any] = {
        "report_ids": [],
        "trail_refs": {},  # campaign company id -> Report id (agent trail)
        "created": 0,
        "unchanged": 0,
        "versions": {},
        "blob_keys": [],
        "skipped": [],
    }
    for entry in output.get("companies") or []:
        cc_id = entry.get("campaign_company_id")
        page = entry.get("page")
        if not cc_id or not isinstance(page, Mapping):
            out["skipped"].append({"campaign_company_id": cc_id, "reason": entry.get("reason") or "no page"})
            continue
        h = content_hash(page)
        prev = latest_report(session, cc_id)
        if prev is not None:
            m = _HASH_META.search(prev.body_html or "")
            if m and m.group(1) == h:
                out["unchanged"] += 1
                out["report_ids"].append(prev.id)
                out["trail_refs"][str(cc_id)] = prev.id
                out["versions"][cc_id] = prev.version
                continue
        version = (prev.version + 1) if prev is not None else 1
        page = dict(page)
        page["version"] = version
        page["footer"] = re.sub(r"v\d+\s*$", f"v{version}", str(page.get("footer") or ""))
        note = change_note(prev, entry, page)
        html = render_page(page, change_note=note, content_hash=h)
        key, _sha = store.put(html, "report")
        row = Report(
            campaign_company_id=cc_id,
            version=version,
            data_as_of=_data_as_of(page, clock),
            rank=entry.get("rank"),
            peers=entry.get("peers"),
            headline_finding_id=entry.get("headline_finding_id"),
            headline=(page.get("headline") or {}).get("text") or "",
            body_html=html,
            blob_key=key,
        )
        session.add(row)
        session.flush()
        out["created"] += 1
        out["report_ids"].append(row.id)
        out["trail_refs"][str(cc_id)] = row.id
        out["versions"][cc_id] = version
        out["blob_keys"].append(key)
        record_event(
            session,
            entity_type="report",
            entity_id=row.id,
            type="report.version_created",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={
                "campaign_company_id": cc_id,
                "version": version,
                "change_note": note,
                "status": entry.get("status"),
            },
            clock=clock,
        )
    session.flush()
    return out
