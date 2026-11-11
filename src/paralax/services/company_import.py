"""Import the owner's own company list (spreadsheet) into a campaign, instead of discovering companies.

Owner, 11 Nov 2026: "Car dealership final.xlsx" is real data to start contacting. This reads an .xlsx or
.csv with (any order, any of these header words) Company, New Number, Old Number, Email, Email Label, Why,
LinkedIn, Designation, Status and turns each row into a company in the campaign. It contacts NOBODY: it
only stores data.

Rules (each is reported, nothing is silently dropped):
- only rows with an empty Status or "Not contacted" are imported; any other status is skipped and listed;
- the company's numbers: New Number first, Old Number as a spare; several numbers in one cell are split;
  numbers
  that are not valid are listed; only UAE numbers can be WhatsApped (no compliance pack exists for other
  countries), a UAE mobile (05x) is stored as a WhatsApp contact, a landline as a phone number;
- emails: only those labelled "Useful" are kept (one label per email, in order); the label's "Why" is the
  source;
- numbers and emails on the do-not-contact list are not stored as contacts and are listed;
- numbers are NOT marked "publicly listed" unless the owner attests they are the companies' own published
  business
  numbers (``numbers_public=True``), because the WhatsApp first-touch rule needs that and only the owner
  knows;
- every contact is "unverified": the WhatsApp number check runs before anything is sent.
Importing twice does not duplicate (a company already in the campaign is skipped)."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.events import record_event
from paralax.db.models import Campaign, CampaignCompany, Company, ContactPoint, Industry
from paralax.domain.normalize import normalize_email, normalize_phone
from paralax.services.xlsx_reader import read_workbook

SOURCE = "owner_import"
HEADERS = {
    "company": ("company", "company name", "name", "dealer"),
    "new": ("new number", "new phone", "new"),
    "old": ("old number", "old phone", "old", "number", "phone"),
    "email": ("email", "emails"),
    "label": ("email label", "label"),
    "why": ("why", "email source", "source"),
    "linkedin": ("linkedin",),
    "designation": ("designation", "title"),
    "status": ("status",),
}
_NUMBER = re.compile(r"\+?\d[\d\s().\-]{6,}\d")


@dataclass
class ImportRow:
    name: str
    whatsapp: list[tuple[str, str]] = field(default_factory=list)  # (E.164, "New Number"|"Old Number")
    phones: list[tuple[str, str]] = field(default_factory=list)  # landlines
    emails: list[tuple[str, str]] = field(default_factory=list)  # (email, why)
    linkedin: str = ""
    designation: str = ""


@dataclass
class ImportPlan:
    rows: list[ImportRow] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # "<company>: reason"
    issues: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, int]:
        return {
            "companies": len(self.rows),
            "with_whatsapp_number": sum(1 for r in self.rows if r.whatsapp),
            "whatsapp_numbers": sum(len(r.whatsapp) for r in self.rows),
            "with_email": sum(1 for r in self.rows if r.emails),
            "with_linkedin": sum(1 for r in self.rows if r.linkedin),
            "skipped": len(self.skipped),
            "issues": len(self.issues),
        }


def _table(path: str | Path) -> list[list[str]]:
    p = Path(path)
    if p.suffix.lower() == ".csv":
        with p.open(encoding="utf-8-sig", newline="") as fh:
            return [[c.strip() for c in row] for row in csv.reader(fh)]
    sheets = read_workbook(p)
    return next(iter(sheets.values()), [])


def _columns(header: list[str]) -> dict[str, int]:
    low = [h.strip().lower() for h in header]
    out: dict[str, int] = {}
    for key, words in HEADERS.items():
        for w in words:
            if w in low and key not in out:
                out[key] = low.index(w)
    return out


def _numbers(cell: str) -> list[str]:
    return [m.group(0) for m in _NUMBER.finditer(cell or "")]


def parse(path: str | Path) -> ImportPlan:
    table = _table(path)
    if not table:
        raise ValueError("the file has no rows")
    cols = _columns(table[0])
    if "company" not in cols:
        raise ValueError("no Company column: the first row must name the columns (Company, New Number, ...)")
    plan = ImportPlan()
    seen: set[str] = set()

    def get(row: list[str], key: str) -> str:
        i = cols.get(key)
        return row[i].strip() if i is not None and i < len(row) else ""

    for line_no, row in enumerate(table[1:], start=2):
        name = get(row, "company")
        if not name:
            continue
        if name.casefold() in seen:
            plan.skipped.append(f"{name}: appears twice in the file (row {line_no})")
            continue
        seen.add(name.casefold())
        status = get(row, "status").strip().lower()
        if status and status != "not contacted":
            plan.skipped.append(f"{name}: status is '{get(row, 'status')}', only 'Not contacted' is imported")
            continue
        r = ImportRow(name=name, linkedin=get(row, "linkedin"), designation=get(row, "designation"))
        got: set[str] = set()
        for label, key in (("New Number", "new"), ("Old Number", "old")):
            for raw in _numbers(get(row, key)):
                e164 = normalize_phone(raw.strip())
                if not e164:
                    plan.issues.append(f"{name}: '{raw.strip()}' is not a valid phone number")
                    continue
                if e164 in got:
                    continue
                got.add(e164)
                if not e164.startswith("+971"):
                    plan.issues.append(
                        f"{name}: {e164} is not a UAE number; kept out of WhatsApp (no rules for it)"
                    )
                    continue
                national = e164[4:]
                (r.whatsapp if national.startswith("5") else r.phones).append((e164, label))
        emails = [e.strip() for e in re.split(r"[\n;,]+", get(row, "email")) if e.strip()]
        labels = [x.strip().lower() for x in get(row, "label").split("\n")]
        whys = [x.strip() for x in get(row, "why").split("\n") if x.strip()]
        for i, e in enumerate(emails):
            label = labels[i] if i < len(labels) else (labels[-1] if labels else "")
            addr = normalize_email(e)
            if not addr:
                plan.issues.append(f"{name}: '{e}' is not a valid email address")
            elif label in ("", "useful"):
                r.emails.append((addr, whys[i] if i < len(whys) else (whys[-1] if whys else "owner list")))
        if not r.whatsapp and not r.phones and not r.emails:
            plan.issues.append(f"{name}: no usable contact (number or email)")
        plan.rows.append(r)
    return plan


@dataclass
class ImportResult:
    created: int = 0
    already_there: int = 0
    contacts: int = 0
    blocked_by_dnc: list[str] = field(default_factory=list)
    company_ids: list[str] = field(default_factory=list)
    campaign_company_ids: list[str] = field(default_factory=list)


def apply(
    session: Session,
    campaign: Campaign,
    plan: ImportPlan,
    *,
    industry: str = "Used car dealers",
    numbers_public: bool = False,
    source_name: str = "owner spreadsheet",
    clock: Clock | None = None,
) -> ImportResult:
    from paralax.domain.suppression import is_suppressed

    clock = clock or SystemClock()
    res = ImportResult()
    ind = session.scalars(
        select(Industry).where(Industry.campaign_id == campaign.id, Industry.name == industry)
    ).first()
    if ind is None:
        ind = Industry(campaign_id=campaign.id, name=industry, reason="the owner's own list")
        session.add(ind)
        session.flush()
    existing = {
        c.name.casefold(): cc
        for cc, c in session.execute(
            select(CampaignCompany, Company)
            .join(Company, Company.id == CampaignCompany.company_id)
            .where(CampaignCompany.campaign_id == campaign.id)
        )
    }
    for r in plan.rows:
        if r.name.casefold() in existing:
            res.already_there += 1
            continue
        blocked = is_suppressed(
            session,
            contact_values=[("phone", n) for n, _ in [*r.whatsapp, *r.phones]]
            + [("whatsapp", n) for n, _ in r.whatsapp]
            + [("email", e) for e, _ in r.emails],
        )
        if blocked:
            res.blocked_by_dnc.append(f"{r.name}: {blocked[0]}")
            continue
        company = Company(
            name=r.name,
            country="AE",
            phones=[n for n, _ in [*r.whatsapp, *r.phones]],
            sources=[
                {
                    "type": SOURCE,
                    "file": source_name,
                    "designation": r.designation,
                    "linkedin": r.linkedin,
                }
            ],
        )
        session.add(company)
        session.flush()
        cc = CampaignCompany(
            campaign_id=campaign.id,
            company_id=company.id,
            industry_id=ind.id,
            priority=2,  # chosen by the owner: researched like a priority-2 company, no discovery or scoring
            scores={"source": SOURCE, "note": "owner-imported; not scored by the Qualifier"},
            status="imported",
        )
        session.add(cc)
        session.flush()
        for value, label in r.whatsapp:
            session.add(
                ContactPoint(
                    company_id=company.id,
                    channel="whatsapp",
                    value_normalized=value,
                    source=f"{source_name} ({label})",
                    verification="unverified",
                    publicly_listed=bool(numbers_public),
                )
            )
            res.contacts += 1
        for value, label in r.phones:
            session.add(
                ContactPoint(
                    company_id=company.id,
                    channel="phone",
                    value_normalized=value,
                    source=f"{source_name} ({label})",
                    verification="unverified",
                )
            )
            res.contacts += 1
        for addr, why in r.emails:
            session.add(
                ContactPoint(
                    company_id=company.id,
                    channel="email",
                    value_normalized=addr,
                    source=f"{source_name}: {why}",
                    verification="unverified",
                )
            )
            res.contacts += 1
        res.created += 1
        res.company_ids.append(company.id)
        res.campaign_company_ids.append(cc.id)
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.companies_imported",
        actor_type="user",
        actor_id="owner",
        campaign_id=campaign.id,
        payload={
            "file": source_name,
            "created": res.created,
            "already_there": res.already_there,
            "contacts": res.contacts,
            "blocked_by_dnc": len(res.blocked_by_dnc),
            "numbers_attested_public": bool(numbers_public),
        },
        clock=clock,
    )
    session.flush()
    return res
