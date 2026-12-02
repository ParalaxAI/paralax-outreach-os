"""The Treg trial for the Contact Finder (owner, 2 Dec 2026): run a short list of real target people
through Treg (email + mobile, Treg's own check on), stop before a hard dollar cap, and report the hit
rate, the cost per usable contact and which providers answered. Writes nothing to the database: it
only measures whether Treg is worth binding as the Contact Finder's paid vendor.

Input: a CSV with ``full_name``, ``company_domain`` and/or ``linkedin_url`` (``company`` optional). The report
(``var/treg_trial_<time>.json``) holds the contacts found: it stays on this machine (``var/`` is never
committed).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from paralax.adapters.capabilities.contact_vendor import VendorQuery


@dataclass
class TrialPerson:
    full_name: str = ""
    company: str = ""
    company_domain: str = ""
    linkedin_url: str = ""


@dataclass
class TrialResult:
    people: int = 0
    looked_up: int = 0
    skipped_cap: int = 0
    skipped_no_input: int = 0
    emails: int = 0
    mobiles: int = 0
    spent_usd: float = 0.0
    providers: dict[str, int] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)

    @property
    def contacts(self) -> int:
        return self.emails + self.mobiles

    def summary(self, max_usd: float) -> str:
        per = f"${self.spent_usd / self.contacts:.3f}" if self.contacts else "n/a"
        lines = [
            f"People in the list: {self.people}; looked up: {self.looked_up}"
            + (
                f"; not looked up (would pass the ${max_usd:.2f} cap): {self.skipped_cap}"
                if self.skipped_cap
                else ""
            )
            + (
                f"; skipped (no LinkedIn link, or no name + domain): {self.skipped_no_input}"
                if self.skipped_no_input
                else ""
            ),
            f"Work emails kept: {self.emails}/{self.looked_up}   "
            f"Mobiles kept: {self.mobiles}/{self.looked_up}",
            f"Spent: ${self.spent_usd:.3f} of ${max_usd:.2f}   Cost per usable contact: {per}",
        ]
        if self.providers:
            lines.append("Answered by: " + ", ".join(f"{k} ({v})" for k, v in sorted(self.providers.items())))
        lines.append(
            "Every kept contact still goes through our own email verifier / WhatsApp check before use."
        )
        return "\n".join(lines)


def read_people(path: Path) -> list[TrialPerson]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        out = []
        for row in csv.DictReader(f):
            r = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
            out.append(
                TrialPerson(
                    full_name=r.get("full_name") or r.get("name", ""),
                    company=r.get("company", ""),
                    company_domain=(r.get("company_domain") or r.get("domain", "")).lower(),
                    linkedin_url=r.get("linkedin_url") or r.get("linkedin", ""),
                )
            )
    return out


def run_trial(
    vendor: Any, people: list[TrialPerson], *, max_usd: float, channels: list[str], now: datetime
) -> TrialResult:
    """Look each person up until the next lookup could pass ``max_usd`` (judged on its worst-case price)."""
    res = TrialResult(people=len(people))
    for p in people:
        q = VendorQuery(
            company_name=p.company,
            company_domain=p.company_domain,
            person_name=p.full_name,
            linkedin_url=p.linkedin_url,
            channels=list(channels),
        )
        worst = float(vendor.estimate_cost_usd(q, tier="basic"))
        if worst <= 0:
            res.skipped_no_input += 1
            res.rows.append(
                {"person": p.full_name, "skipped": "no LinkedIn link, or no name + company domain"}
            )
            continue
        if res.spent_usd + worst > max_usd:
            res.skipped_cap += 1
            res.rows.append(
                {"person": p.full_name, "skipped": f"cap: next lookup could cost up to ${worst:.2f}"}
            )
            continue
        rev = vendor.reveal(q, tier="basic")
        res.looked_up += 1
        res.spent_usd += rev.cost_usd
        kinds = {d.channel for d in rev.details}
        res.emails += int("email" in kinds)
        res.mobiles += int(bool(kinds & {"whatsapp", "phone"}))
        for t in getattr(vendor, "last_trace", []) or []:
            if t.get("served_by"):
                res.providers[t["served_by"]] = res.providers.get(t["served_by"], 0) + 1
        res.rows.append(
            {
                "person": p.full_name,
                "company_domain": p.company_domain,
                "cost_usd": rev.cost_usd,
                "kept": [{"channel": d.channel, "value": d.value} for d in rev.details],
                "lookups": getattr(vendor, "last_trace", []),
            }
        )
    res.spent_usd = round(res.spent_usd, 6)
    return res


def write_report(res: TrialResult, *, out_dir: Path, now: datetime, max_usd: float) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"treg_trial_{now:%Y%m%d_%H%M}.json"
    data = {
        "ran_at": now.isoformat(),
        "max_usd": max_usd,
        "summary": res.summary(max_usd),
        "people": res.people,
        "looked_up": res.looked_up,
        "emails": res.emails,
        "mobiles": res.mobiles,
        "spent_usd": res.spent_usd,
        "providers": res.providers,
        "rows": res.rows,
    }
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
