"""Write a Proxy Researcher result: ``Finding`` rows + ``Evidence`` rows, snapshots in the blob store.

``persist(session, result, *, campaign_id, clock) -> dict`` is idempotent: a finding is keyed by its
fingerprint (company, method, metric, discriminator, UTC observation date), an evidence row by
(finding, sha256), and blobs are content-addressed. Running it twice adds nothing the second time.
Adds and flushes only; the caller commits.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.storage.blobs import BlobStore, default_store

AGENT = "proxy_researcher"
STALE_AFTER_DAYS = 45  # matches the Copywriter's stale_after_days: older findings are re-checked first
EXTRA_KEYS = (
    "fingerprint",
    "id",
    "value",
    "display",
    "n",
    "censored",
    "precision",
    "rankable",
    "comparable",
    "primary",
    "playbook_method",
    "campaign_company_id",
    "metric",
)


def _dt(v: Any) -> datetime:
    if isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _existing(session: Session, campaign_id: str | None, f: Mapping[str, Any]) -> Any:
    from paralax.db.models import Finding

    rows = session.scalars(
        select(Finding).where(
            Finding.campaign_id == campaign_id,
            Finding.company_id == f["company_id"],
            Finding.method == f["method"],
            Finding.metric_key == f["metric_key"],
        )
    )
    return next((r for r in rows if (r.extra or {}).get("fingerprint") == f["fingerprint"]), None)


def persist(
    session: Session,
    result: Any,
    *,
    campaign_id: str | None,
    clock: Clock,
    blobs: BlobStore | None = None,
) -> dict[str, Any]:
    from paralax.db.events import record_event
    from paralax.db.models import Evidence, Finding

    store = blobs or default_store()
    output = getattr(result, "output", None) or {}
    snapshots: Mapping[str, Mapping[str, Any]] = getattr(result, "snapshots", None) or {}
    campaign_id = campaign_id or output.get("campaign_id")
    out: dict[str, Any] = {
        "finding_ids": [],
        "by_ref": {},
        "created": 0,
        "existing": 0,
        "evidence_ids": [],
        "blob_keys": [],
    }
    blob_for: dict[str, str] = {}

    def blob(sha: str) -> str:
        if sha in blob_for:
            return blob_for[sha]
        snap = snapshots.get(sha)
        key = ""
        if snap is not None:
            key, stored_sha = store.put(snap["data"], str(snap.get("kind") or "evidence"))
            if stored_sha != sha:  # pragma: no cover - would mean the snapshot changed after hashing
                raise ValueError("evidence snapshot hash mismatch")
            out["blob_keys"].append(key)
        blob_for[sha] = key
        return key

    for f in output.get("findings") or []:
        row = _existing(session, campaign_id, f)
        if row is None:
            observed = _dt(f["observed_at"])
            extra = {k: f.get(k) for k in EXTRA_KEYS if k in f}
            extra["finding_ref"] = extra.pop("id", None)
            extra.update(dict(f.get("extra") or {}))
            row = Finding(
                campaign_id=campaign_id,
                company_id=f["company_id"],
                kind=f["kind"],
                method=f["method"],
                metric_key=f["metric_key"],
                value_num=f.get("value_num"),
                unit=f.get("unit") or "",
                text=f.get("text") or "",
                observed_at=observed,
                archetype=str((f.get("extra") or {}).get("archetype_id") or "")[:64],
                source_url=str(f.get("source_url") or "")[:1000],
                captured_by=AGENT,
                confidence=1.0,
                stale_after=observed + timedelta(days=STALE_AFTER_DAYS),
                extra=extra,
            )
            session.add(row)
            session.flush()
            out["created"] += 1
        else:
            out["existing"] += 1
        out["finding_ids"].append(row.id)
        out["by_ref"][f.get("id")] = row.id
        have = {e.sha256 for e in session.scalars(select(Evidence).where(Evidence.finding_id == row.id))}
        for ev in f.get("evidence") or []:
            sha = str(ev.get("sha256") or "")
            if not sha or sha in have:
                continue
            e = Evidence(
                finding_id=row.id,
                type=str(ev.get("db_type") or "log")[:24],
                blob_key=blob(sha),
                sha256=sha,
                captured_at=_dt(ev.get("captured_at_utc") or f["observed_at"]),
            )
            session.add(e)
            session.flush()
            have.add(sha)
            out["evidence_ids"].append(e.id)

    if out["created"] or out["evidence_ids"]:
        record_event(
            session,
            entity_type="campaign_company",
            entity_id=str(output.get("campaign_company_id") or campaign_id or ""),
            type="proxy_research.persisted",
            actor_type="agent",
            actor_id=AGENT,
            campaign_id=campaign_id,
            payload={
                "created": out["created"],
                "existing": out["existing"],
                "evidence": len(out["evidence_ids"]),
            },
            clock=clock,
        )
    session.flush()
    return out
