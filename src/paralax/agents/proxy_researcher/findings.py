"""Finding records (the Agent 4 -> Agent 5 schema, README) plus the evidence snapshots behind them.

Every finding carries: kind (measured | public_fact | estimate), method, metric_key, value_num + unit, a text
about OUR enquiry / check or about public data (never "your team takes...", PR-015 / research conflict 3),
source_url, observed_at (UTC) and >= 1 evidence item whose snapshot bytes travel with the result (stored by
``persist`` in the blob store, sha256 recorded).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from paralax.agents.base import AgentResult
from paralax.agents.proxy_researcher.conduct import PLAYBOOK_NAME, names_a_person

KINDS = ("measured", "public_fact", "estimate")
# Playbook evidence types -> evidence.type column values (db/models/evidence.py).
EVIDENCE_DB_TYPE = {
    "page_snapshot": "url_snapshot",
    "scrape_export": "review",
    "transcript": "transcript",
    "screenshot": "screenshot",
    "timestamp_log": "log",
    "source_url": "url_snapshot",
}

_FORBIDDEN_WORDING = (
    (re.compile(r"\byour (?:team|staff|people|agents?|reception|sales ?team)\b", re.I), "your-team phrasing"),
    (
        re.compile(r"\byou (?:always|usually|typically|take|took|never|ignore\w*)\b", re.I),
        "you-always phrasing",
    ),
    (re.compile(r"\btakes? [\d.]+ (?:working )?(?:hours?|minutes?|days?) to\b", re.I), "habit phrasing"),
    (re.compile(r"\bon average\b|\baverage\b", re.I), "average (use median)"),
    (re.compile(r"\bfake\b|\bfraud\w*|\bbought reviews\b", re.I), "review-integrity accusation"),
    (re.compile(r"market research|research study|mystery shopping research", re.I), "method mislabelled"),
    (re.compile(r"\bunderstaffed\b|\bstruggling\b", re.I), "unmeasured claim"),
    (
        re.compile(r"\bhbr\b|harvard business review|short life of online", re.I),
        "HBR figures are banned (A3)",
    ),
)


def wording_problems(text: str) -> list[str]:
    out = [label for rx, label in _FORBIDDEN_WORDING if rx.search(text or "")]
    if names_a_person(text):
        out.append("names a person")
    return out


def iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat()


def fingerprint(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


@dataclass
class ResearchResult(AgentResult):
    """AgentResult plus the evidence snapshots (bytes stay out of the JSON output)."""

    snapshots: dict[str, dict[str, Any]] = field(default_factory=dict)  # sha256 -> {kind, data, type}

    def add_snapshot(self, data: bytes | str, *, kind: str, evidence_type: str) -> str:
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        sha = hashlib.sha256(raw).hexdigest()
        self.snapshots.setdefault(sha, {"kind": kind, "data": raw, "type": evidence_type})
        return sha


def snapshot_json(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str, indent=1).encode("utf-8")


def evidence_item(
    sha: str, *, evidence_type: str, captured_at: datetime, ref: str = "", redacted=None
) -> dict:
    return {
        "type": evidence_type,
        "db_type": EVIDENCE_DB_TYPE.get(evidence_type, "log"),
        "sha256": sha,
        "ref": ref or f"sha256:{sha}",
        "captured_at_utc": iso(captured_at),
        "redacted": list(redacted or ["staff_names"]),
    }


def make_finding(
    *,
    company_id: str,
    campaign_company_id: str | None,
    method: str,
    metric: str,
    value: Any,
    unit: str,
    kind: str,
    text: str,
    source_url: str,
    observed_at: datetime,
    evidence: list[dict[str, Any]],
    value_num: float | None = None,
    display: str = "",
    n: int | None = None,
    censored: bool = False,
    precision: str = "",
    rankable: bool | None = None,
    comparable: bool = True,
    primary: bool = False,
    discriminator: str = "",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"finding kind must be one of {KINDS}")
    problems = wording_problems(text)
    if problems:
        raise ValueError(f"finding text breaks the wording rules ({', '.join(problems)}): {text!r}")
    if not evidence:
        raise ValueError("a finding needs at least one evidence item (PR-013)")
    if observed_at.tzinfo is None:
        raise ValueError("observed_at must be timezone-aware UTC")
    if value_num is None and isinstance(value, int | float) and not isinstance(value, bool):
        value_num = float(value)
    fp = fingerprint(
        company_id, method, metric, discriminator, observed_at.astimezone(UTC).date().isoformat()
    )
    return {
        "id": f"pf_{fp[:16]}",
        "fingerprint": fp,
        "company_id": company_id,
        "campaign_company_id": campaign_company_id,
        "method": method,
        "playbook_method": PLAYBOOK_NAME.get(method, method),
        "metric": metric,
        "metric_key": metric,
        "value": value,
        "value_num": value_num,
        "unit": unit,
        "display": display or (str(value) if value is not None else ""),
        "kind": kind,
        "n": n,
        "censored": censored,
        "precision": precision,
        "rankable": bool(rankable) if rankable is not None else (kind == "measured" and not censored),
        "comparable": comparable,
        "primary": primary,
        "text": text,
        "source_url": source_url,
        "observed_at": iso(observed_at),
        "captured_at_utc": iso(observed_at),
        "evidence": evidence,
        "extra": dict(extra or {}),
    }
