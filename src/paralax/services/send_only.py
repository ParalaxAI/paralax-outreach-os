"""Send-only LinkedIn campaigns (owner, 10 Dec 2026): the owner's own list in, connection requests out.

Pure DB logic (no web, no commits; the caller commits). What it does:
- settings: stored in ``Campaign.options["send_only"]`` (per day, days, hours, gaps, finish-by, account,
  template, note limit); every change is an event and applies from the next plan;
- upload: a .csv, .xlsx or .zip (lists plus any other files). Preview first (nothing stored), then the owner
  confirms. Each person becomes Company -> CampaignCompany -> Person -> Lead -> LinkedIn ContactPoint and one
  connection-request Message (draft before Start, approved after). Re-uploading adds only new people. Rows
  marked "sent" are recorded as sent (counted in the account's caps, never asked again) without calling
  LinkedIn: that is how the laptop run hands over;
- Start = the owner's approval: an approved brief (LinkedIn only), the companies on the approved target list,
  one released batch and the approved requests; Pause and Resume.
Sending itself is ``orchestrator.send_only`` + the send planner + ``message.send`` (all nine gates).
"""

from __future__ import annotations

import csv
import io
import mimetypes
import posixpath
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event, transition_lead
from paralax.db.models import (
    Approval,
    Brief,
    Campaign,
    CampaignAttachment,
    CampaignCompany,
    Company,
    ContactPoint,
    Job,
    Lead,
    Message,
    MessageBatch,
    Person,
    SendingAccount,
)
from paralax.domain import send_only as so
from paralax.domain.lead_states import LeadState

SOURCE = "send_only_list"  # CampaignCompany.scores["source"]: never picked up by research (pipeline)
MSG_KEY = "send_only"  # Message.gate_results[MSG_KEY]: rank, template flag, outcome
UPLOAD_MAX_BYTES = 25 * 1024 * 1024
ZIP_UNCOMPRESSED_MAX = 100 * 1024 * 1024
ZIP_FILE_MAX = 25 * 1024 * 1024
ZIP_FILES_MAX = 200
ZIP_RATIO_MAX = 200  # a file that expands more than this is a zip bomb
LIST_SUFFIXES = (".csv", ".xlsx")
ATTACHMENT_SUFFIXES = (
    ".md",
    ".txt",
    ".pdf",
    ".json",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".docx",
    ".pptx",
    ".xls",
)
STARTED_STATUSES = ("active", "paused")
UNSENT = ("draft", "approved", "scheduled")
SENT = ("sending", "sent", "delivered")


class SendOnlyError(ValueError):
    """Shown to the owner in plain words."""


# ------------------------------------------------------------------------------------------ settings


def make_send_only(session: Session, campaign: Campaign, *, user_id: str, clock: Clock) -> None:
    """Mark a new campaign as send-only with the default settings (called right after it is created)."""
    stored = dict(campaign.options or {})
    stored[so.MODE_KEY] = so.SEND_ONLY
    stored[so.SETTINGS_KEY] = so.Settings().as_dict()
    if "AE" not in [str(c).upper() for c in (campaign.target_countries or [])]:
        # the only compliance pack is the UAE's; the list's companies are stored as UAE companies
        campaign.target_countries = ["AE", *list(campaign.target_countries or [])]
    campaign.options = stored
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.send_only_created",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={"settings": stored[so.SETTINGS_KEY]},
        clock=clock,
    )
    session.flush()


def is_started(campaign: Campaign) -> bool:
    return bool(campaign.approved_brief_id) and campaign.status in STARTED_STATUSES


def linkedin_accounts(session: Session) -> list[SendingAccount]:
    """LinkedIn accounts that could send for a campaign (not retired or banned)."""
    return list(
        session.scalars(
            select(SendingAccount)
            .where(
                SendingAccount.channel == "linkedin",
                SendingAccount.status.not_in(("retired", "banned")),
            )
            .order_by(SendingAccount.display_name, SendingAccount.address)
        )
    )


def campaign_account(session: Session, campaign: Campaign) -> SendingAccount | None:
    s = so.settings_of(campaign)
    acc = session.get(SendingAccount, s.account_id) if s.account_id else None
    return acc if acc is not None and acc.channel == "linkedin" else None


def settings_warnings(session: Session, s: so.Settings, *, now: datetime) -> list[str]:
    """Warnings for the settings (never block saving), against the chosen account's own invitations a day."""
    from paralax.services.campaign_limits import account_limits

    acc = session.get(SendingAccount, s.account_id) if s.account_id else None
    per_day = account_limits(acc, now).invites_per_day if acc is not None else None
    return so.settings_warnings(s, invites_per_day=per_day)


def save_settings(
    session: Session, campaign: Campaign, raw: dict[str, Any], *, user_id: str, clock: Clock
) -> tuple[so.Settings, dict[str, str], dict[str, Any]]:
    """Check and store the settings. Returns (settings, errors, summary). Nothing is stored when there is an
    error. Editable any time, even while sending: the planner reads them on its next run."""
    new, errors = so.check_settings(raw)
    if new.account_id:
        acc = session.get(SendingAccount, new.account_id)
        if acc is None or acc.channel != "linkedin" or acc.status in ("retired", "banned"):
            errors["account_id"] = "Pick one of the connected LinkedIn accounts."
    if errors:
        return new, errors, {}
    before = so.own_settings_of(campaign)  # without the limits overlay: the change log is of what is stored
    stored = dict(campaign.options or {})
    stored[so.SETTINGS_KEY] = new.as_dict()
    campaign.options = stored
    old_d, new_d = before.as_dict(), new.as_dict()
    diff = {k: {"from": old_d[k], "to": new_d[k]} for k in new_d if old_d.get(k) != new_d[k]}
    summary: dict[str, Any] = {
        "changed": sorted(diff),
        "warnings": settings_warnings(session, new, now=clock.now()),
    }
    if new.account_id != before.account_id:
        summary["repinned"] = _repin(session, campaign, new.account_id)
    if new.template != before.template or new.note_max != before.note_max:
        summary["rerendered"], summary["kept"] = _rerender(session, campaign, new, clock)
    if diff:
        record_event(
            session,
            entity_type="campaign",
            entity_id=campaign.id,
            type="campaign.send_only_settings_changed",
            actor_type="user",
            actor_id=user_id,
            campaign_id=campaign.id,
            payload={"changes": diff, **{k: v for k, v in summary.items() if k != "changed"}},
            clock=clock,
        )
    session.flush()
    return new, {}, summary


def _campaign_messages(session: Session, campaign_id: str, statuses: tuple[str, ...] | None = None):  # type: ignore[no-untyped-def]
    q = (
        select(Message)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.campaign_id == campaign_id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
        )
    )
    if statuses is not None:
        q = q.where(Message.status.in_(statuses))
    return list(session.scalars(q))


def _repin(session: Session, campaign: Campaign, account_id: str | None) -> int:
    n = 0
    for m in _campaign_messages(session, campaign.id, ("draft", "approved")):
        m.sending_account_id = account_id
        n += 1
    return n


def _meta(msg: Message) -> dict[str, Any]:
    raw = (msg.gate_results or {}).get(MSG_KEY)
    return dict(raw) if isinstance(raw, dict) else {}


def _set_meta(msg: Message, **values: Any) -> None:
    gr = dict(msg.gate_results or {})
    gr[MSG_KEY] = {**_meta(msg), **values}
    msg.gate_results = gr


def _other_company_names(session: Session, campaign_id: str) -> list[str]:
    return list(
        session.scalars(
            select(Company.name)
            .join(CampaignCompany, CampaignCompany.company_id == Company.id)
            .where(CampaignCompany.campaign_id == campaign_id)
        )
    )


def _rerender(session: Session, campaign: Campaign, s: so.Settings, clock: Clock) -> tuple[int, int]:
    """New template: re-write the unsent requests that came from the template. A request whose new text fails
    a check keeps its old text (counted, and visible in the event)."""
    acc = campaign_account(session, campaign)
    others = _other_company_names(session, campaign.id)
    done = kept = 0
    for m in _campaign_messages(session, campaign.id, ("draft", "approved")):
        meta = _meta(m)
        if not meta.get("from_template"):
            continue
        lead = session.get_one(Lead, m.lead_id)
        person = session.get_one(Person, lead.person_id)
        cc = session.get_one(CampaignCompany, lead.campaign_company_id)
        company = session.get_one(Company, cc.company_id)
        first = None if person.is_company_contact else _first_of(person)
        text = so.render(s.template, first, company.name)
        problems = so.note_problems(
            text,
            first=first,
            company=company.name,
            note_max=s.note_max,
            sender_names=so.sender_names_for(acc),
            other_companies=others,
            now=clock.now(),
        )
        if not s.template or problems:
            kept += 1
            continue
        m.body = text
        done += 1
    return done, kept


def _first_of(person: Person) -> str | None:
    preferred = str((person.card or {}).get("preferred_first_name") or "").strip()
    return preferred or ((person.full_name or "").split() or [None])[0]


# ------------------------------------------------------------------------------------------ the upload


@dataclass
class Upload:
    tables: list[tuple[str, list[list[str]]]] = field(default_factory=list)  # (file name, rows)
    attachments: list[tuple[str, bytes]] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)  # files in the zip that are neither


def _csv_rows(body: bytes) -> list[list[str]]:
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = body.decode("cp1252", errors="replace")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), dialect)]


def _xlsx_tables(body: bytes) -> list[list[list[str]]]:
    from paralax.services.xlsx_reader import XlsxError, read_workbook

    tmp_name = ""
    try:
        with NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            tmp.write(body)
            tmp_name = tmp.name
        try:
            return list(read_workbook(tmp_name).values())
        except (XlsxError, zipfile.BadZipFile, KeyError) as exc:
            raise SendOnlyError("the .xlsx file could not be read; save it again from Excel") from exc
    finally:
        if tmp_name:
            Path(tmp_name).unlink(missing_ok=True)


def _list_tables(name: str, body: bytes) -> list[tuple[str, list[list[str]]]]:
    if name.lower().endswith(".csv"):
        return [(name, _csv_rows(body))]
    return [(name, t) for t in _xlsx_tables(body)]


def _safe_member(name: str) -> str | None:
    """The member's path inside the zip, or None to ignore it (folders, macOS extras, hidden files). Raises
    for a path that would leave the zip's folder (absolute, drive letter or ``..``)."""
    raw = (name or "").replace("\\", "/")
    if raw.endswith("/"):
        return None
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":") or ".." in raw.split("/"):
        raise SendOnlyError(f'the .zip has a file with an unsafe path ("{name}"); nothing was read')
    norm = posixpath.normpath(raw)
    parts = norm.split("/")
    if parts[0] == "__MACOSX" or any(p.startswith(".") for p in parts):
        return None
    return norm


def read_upload(filename: str, body: bytes) -> Upload:
    """Read an uploaded .csv, .xlsx or .zip (lists plus other files). Raises SendOnlyError in plain words."""
    name = Path(filename or "").name
    suffix = Path(name).suffix.lower()
    if not body:
        raise SendOnlyError("the file is empty")
    if len(body) > UPLOAD_MAX_BYTES:
        raise SendOnlyError("the file must be 25 MB or smaller")
    up = Upload()
    if suffix in LIST_SUFFIXES:
        up.tables = _list_tables(name, body)
        return up
    if suffix != ".zip":
        raise SendOnlyError("choose a .csv, .xlsx or .zip file")
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile as exc:
        raise SendOnlyError("the .zip file could not be opened") from exc
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        members = [(i, _safe_member(i.filename)) for i in infos]  # raises on an unsafe path first
        members = [(i, n) for i, n in members if n]
        if len(members) > ZIP_FILES_MAX:
            raise SendOnlyError(f"the .zip has more than {ZIP_FILES_MAX} files")
        if sum(i.file_size for i, _ in members) > ZIP_UNCOMPRESSED_MAX:
            raise SendOnlyError("the files in the .zip add up to more than 100 MB")
        for info, member in members:
            if info.file_size > ZIP_FILE_MAX:
                raise SendOnlyError(f'"{member}" in the .zip is larger than 25 MB')
            if (
                info.compress_size
                and info.file_size / info.compress_size > ZIP_RATIO_MAX
                and info.file_size > 1_000_000
            ):
                raise SendOnlyError(f'"{member}" in the .zip expands too much to be a normal file; refused')
            with zf.open(info) as fh:
                data = fh.read(ZIP_FILE_MAX + 1)
            if len(data) > ZIP_FILE_MAX:
                raise SendOnlyError(f'"{member}" in the .zip is larger than 25 MB')
            low = member.lower()
            if low.endswith(LIST_SUFFIXES):
                up.tables += _list_tables(member, data)
            elif low.endswith(ATTACHMENT_SUFFIXES):
                up.attachments.append((member, data))
            else:
                up.ignored.append(member)
    if not up.tables and not up.attachments:
        raise SendOnlyError("the .zip holds no .csv or .xlsx list and no other file we keep")
    return up


# ------------------------------------------------------------------------------------------ the preview


@dataclass
class Row:
    file: str
    line: int
    key: str  # profile key (linkedin.com/in/<handle>)
    name: str
    company: str
    title: str = ""
    first_col: str = ""
    note_raw: str = ""
    order: float | None = None
    status: str = "send"  # send | sent | connected | skipped
    sent_at: datetime | None = None
    first: str | None = None
    note: str = ""
    from_template: bool = False
    problems: list[str] = field(default_factory=list)  # plain words

    @property
    def where(self) -> str:
        return f"{self.file} row {self.line}"

    @property
    def label(self) -> str:
        return f"{self.name or '?'} ({self.company or '?'})"


@dataclass
class UploadPlan:
    rows: list[Row] = field(default_factory=list)  # new people to add (to send, already sent, skipped)
    failing: list[Row] = field(default_factory=list)  # notes failing a check: not added
    duplicates: list[str] = field(default_factory=list)
    already_in_campaign: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    unknown_status: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)  # do-not-contact
    attachments: list[tuple[str, bytes]] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    lists: list[str] = field(default_factory=list)
    unrecognised: list[str] = field(default_factory=list)  # tables without the needed columns

    def summary(self) -> dict[str, int]:
        return {
            "rows": len(self.rows) + len(self.failing),
            "to_send": sum(1 for r in self.rows if r.status == "send"),
            "already_sent": sum(1 for r in self.rows if r.status in ("sent", "connected")),
            "marked_skipped": sum(1 for r in self.rows if r.status == "skipped"),
            "failing": len(self.failing),
            "duplicates": len(self.duplicates),
            "already_in_campaign": len(self.already_in_campaign),
            "missing": len(self.missing),
            "unknown_status": len(self.unknown_status),
            "blocked": len(self.blocked),
            "attachments": len(self.attachments),
            "companies": len({r.company.casefold() for r in self.rows}),
        }


def _existing_keys(session: Session, campaign_id: str) -> set[str]:
    return set(
        session.scalars(
            select(ContactPoint.value_normalized)
            .join(Lead, Lead.person_id == ContactPoint.person_id)
            .where(Lead.campaign_id == campaign_id, ContactPoint.channel == "linkedin")
        )
    )


def _header_row(table: list[list[str]]) -> tuple[int, dict[str, int]] | None:
    for i, row in enumerate(table[:10]):
        cols = so.map_headers(row)
        if "url" in cols and ("name" in cols or "company" in cols):
            return i, cols
    return None


def plan_upload(session: Session, campaign: Campaign, upload: Upload, *, now: datetime) -> UploadPlan:
    """Check the upload against this campaign; stores nothing."""
    from paralax.domain.suppression import is_suppressed

    s = so.settings_of(campaign)
    acc = campaign_account(session, campaign)
    plan = UploadPlan(attachments=list(upload.attachments), ignored=list(upload.ignored))
    existing = _existing_keys(session, campaign.id)
    others = _other_company_names(session, campaign.id)
    seen: set[str] = set()
    parsed: list[tuple[int, Row]] = []
    idx = 0
    for fname, table in upload.tables:
        found = _header_row(table)
        if found is None:
            if any(any(c.strip() for c in r) for r in table):
                plan.unrecognised.append(fname)
            continue
        plan.lists.append(fname)
        head, cols = found

        def get(row: list[str], key: str, cols: dict[str, int] = cols) -> str:
            i = cols.get(key)
            return row[i].strip() if i is not None and i < len(row) and row[i] is not None else ""

        for line_no, row in enumerate(table[head + 1 :], start=head + 2):
            if not any((c or "").strip() for c in row):
                continue
            url, name, company = get(row, "url"), get(row, "name"), get(row, "company")
            where = f"{fname} row {line_no}"
            key = so.profile_key(url)
            missing = [
                w for w, v in (("LinkedIn profile link", key), ("name", name), ("company", company)) if not v
            ]
            if missing:
                label = name or company or url or "?"
                plan.missing.append(f"{where} ({label}): no {', no '.join(missing)}")
                continue
            if key in seen:
                plan.duplicates.append(f"{where}: {name} ({company}) appears twice in the upload")
                continue
            seen.add(key)
            if key in existing:
                plan.already_in_campaign.append(f"{where}: {name} ({company}) is already in this campaign")
                continue
            status = so.status_of(get(row, "status"))
            if status is None:
                plan.unknown_status.append(
                    f'{where}: {name}: status "{get(row, "status")}" is not understood'
                )
                continue
            order_raw = get(row, "order")
            try:
                order = float(order_raw) if order_raw else None
            except ValueError:
                order = None
            r = Row(
                file=fname,
                line=line_no,
                key=key,
                name=name,
                company=company,
                title=get(row, "title"),
                first_col=get(row, "first"),
                note_raw=get(row, "note"),
                order=order,
                status=status,
                sent_at=so.parse_sent_at(get(row, "sent_at"), now=now)
                if status in ("sent", "connected")
                else None,
            )
            parsed.append((idx, r))
            idx += 1

    # top order first (rows without an order keep the file's order, after the numbered ones)
    parsed.sort(key=lambda t: (t[1].order is None, t[1].order or 0.0, t[0]))
    companies = list(others) + [r.company for _, r in parsed]
    for _, r in parsed:
        hits = is_suppressed(session, contact_values=[("linkedin", r.key)])
        if hits:
            plan.blocked.append(f"{r.where}: {r.label} is on the do-not-contact list")
            continue
        r.first = so.first_name(r.name, r.company, r.first_col)
        if r.status != "send":
            plan.rows.append(r)
            continue
        if r.note_raw:
            r.note = " ".join(r.note_raw.split()) if "\n" not in r.note_raw else r.note_raw.strip()
        elif s.template:
            r.note, r.from_template = so.render(s.template, r.first, r.company), True
        else:
            r.problems.append("no note in the row and no message template set")
            plan.failing.append(r)
            continue
        codes = so.note_problems(
            r.note,
            first=r.first,
            company=r.company,
            note_max=s.note_max,
            sender_names=so.sender_names_for(acc),
            other_companies=companies,
            now=now,
        )
        if codes:
            r.problems = [so.plain(c) for c in codes]
            plan.failing.append(r)
            continue
        plan.rows.append(r)
    return plan


# ------------------------------------------------------------------------------------------ adding people


@dataclass
class ApplyResult:
    added: int = 0
    to_send: int = 0
    already_sent: int = 0
    skipped: int = 0
    companies: int = 0
    attachments: int = 0


def _batch(session: Session, campaign: Campaign, clock: Clock) -> MessageBatch:
    stored = dict((campaign.options or {}).get(MSG_KEY + "_state") or {})
    batch = session.get(MessageBatch, stored.get("batch_id")) if stored.get("batch_id") else None
    if batch is None:
        batch = MessageBatch(
            campaign_id=campaign.id,
            channel="linkedin",
            planned_for=clock.now().astimezone(so.DUBAI).date().isoformat(),
            status="released" if is_started(campaign) else "drafting",
        )
        session.add(batch)
        session.flush()
        opts = dict(campaign.options or {})
        opts[MSG_KEY + "_state"] = {**stored, "batch_id": batch.id}
        campaign.options = opts
    return batch


def _next_rank(session: Session, campaign_id: str) -> int:
    ranks = [_meta(m).get("rank") for m in _campaign_messages(session, campaign_id)]
    nums = [int(r) for r in ranks if isinstance(r, int | float)]
    return (max(nums) + 1) if nums else 0


def apply_upload(
    session: Session,
    campaign: Campaign,
    plan: UploadPlan,
    *,
    source_name: str,
    user_id: str,
    clock: Clock,
    blob_dir: str | None = None,
) -> ApplyResult:
    """Add the previewed people (and keep the other files). Contacts nobody: requests are only sent after
    Start, through the planner and every send gate."""
    now = clock.now()
    res = ApplyResult()
    acc = campaign_account(session, campaign)
    if any(r.status in ("sent", "connected") for r in plan.rows) and acc is None:
        raise SendOnlyError(
            "Some rows are marked as already sent. Choose the LinkedIn account they were sent from first "
            "(Edit settings), so they count towards that account's limits."
        )
    started = is_started(campaign)
    batch = _batch(session, campaign, clock)
    rank = _next_rank(session, campaign.id)
    ccs: dict[str, CampaignCompany] = {}
    for cc, co in session.execute(
        select(CampaignCompany, Company)
        .join(Company, Company.id == CampaignCompany.company_id)
        .where(CampaignCompany.campaign_id == campaign.id)
    ):
        ccs.setdefault(co.name.casefold(), cc)
    for r in plan.rows:
        cc = ccs.get(r.company.casefold())
        if cc is None:
            co = Company(
                name=r.company,
                country="AE",
                sources=[{"type": SOURCE, "file": source_name}],
            )
            session.add(co)
            session.flush()
            cc = CampaignCompany(
                campaign_id=campaign.id,
                company_id=co.id,
                priority=2,
                scores={"source": SOURCE, "note": "the owner's own list; not researched or scored"},
                status="imported",
                in_approved_target_list=started,
            )
            session.add(cc)
            session.flush()
            ccs[r.company.casefold()] = cc
            res.companies += 1
        card: dict[str, Any] = {"source": SOURCE}
        if r.first and r.first_col:
            card["preferred_first_name"] = r.first
        person = Person(
            company_id=cc.company_id,
            full_name=r.name,
            title=r.title[:200],
            profile_url=so.profile_url(r.key),
            is_company_contact=r.first is None,
            card=card,
        )
        session.add(person)
        session.flush()
        lead = Lead(campaign_id=campaign.id, person_id=person.id, campaign_company_id=cc.id, state="new")
        cp = ContactPoint(
            person_id=person.id,
            company_id=cc.company_id,
            channel="linkedin",
            value_normalized=r.key,
            source=f"the owner's list {source_name} ({r.where})"[:500],
            collected_at=now,
            verification="verified",
            verified_at=now,
            verifier="owner_list",
        )
        session.add_all([lead, cp])
        session.flush()
        msg = Message(
            lead_id=lead.id,
            channel="linkedin",
            direction="out",
            contact_point_id=cp.id,
            body=r.note,
            language="en",
            batch_id=batch.id,
            is_first_touch=True,
            linkedin_kind="connection_note",
            variant_id="send_only",
            sending_account_id=acc.id if acc is not None else None,
            gate_results={
                MSG_KEY: {
                    "rank": rank,
                    "from_template": r.from_template,
                    "source": source_name,
                    "row": r.line,
                }
            },
        )
        rank += 1
        if r.status == "send":
            msg.status = "approved" if started else "draft"
            res.to_send += 1
        elif r.status in ("sent", "connected"):
            msg.status = "sent"
            msg.sent_at = r.sent_at or now
            msg.body = r.note_raw or msg.body
            _set_meta(msg, outcome="sent_before", why="marked as sent in the owner's list")
            res.already_sent += 1
        else:
            msg.status = "blocked"
            _set_meta(msg, outcome="skipped", why="marked as skipped in the owner's list")
            res.skipped += 1
        session.add(msg)
        session.flush()
        if r.status in ("sent", "connected"):
            transition_lead(
                session,
                lead,
                LeadState.CONTACTED,
                actor_type="user",
                actor_id=user_id,
                reason="connection request sent before (the owner's list)",
                clock=clock,
            )
            record_event(
                session,
                entity_type="message",
                entity_id=msg.id,
                type="send_only.recorded_as_sent",
                actor_type="user",
                actor_id=user_id,
                campaign_id=campaign.id,
                payload={
                    "lead_id": lead.id,
                    "sent_at": msg.sent_at.isoformat(),
                    "account_id": acc.id if acc else None,
                },
                clock=clock,
            )
            if r.status == "connected" and acc is not None:
                cp.linkedin_connected_at = msg.sent_at
                cp.linkedin_connected_account_id = acc.id
        res.added += 1
    if plan.attachments:
        res.attachments = store_attachments(
            session, campaign, plan.attachments, source=source_name, user_id=user_id, blob_dir=blob_dir
        )
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="send_only.list_uploaded",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={
            "file": source_name,
            "added": res.added,
            "to_send": res.to_send,
            "already_sent": res.already_sent,
            "skipped": res.skipped,
            "companies": res.companies,
            "attachments": res.attachments,
            "not_added_failing_notes": len(plan.failing),
        },
        clock=clock,
    )
    session.flush()
    return res


def store_attachments(
    session: Session,
    campaign: Campaign,
    files: list[tuple[str, bytes]],
    *,
    source: str,
    user_id: str,
    blob_dir: str | None = None,
) -> int:
    from paralax.core.config import get_settings
    from paralax.storage.blobs import BlobStore

    store = BlobStore(blob_dir or get_settings().blob_dir)
    have = set(
        session.scalars(
            select(CampaignAttachment.sha256).where(CampaignAttachment.campaign_id == campaign.id)
        )
    )
    n = 0
    for name, data in files:
        key, sha = store.put(data, "campaign_attachment")
        if sha in have:
            continue
        have.add(sha)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        session.add(
            CampaignAttachment(
                campaign_id=campaign.id,
                filename=name[:255],
                content_type=ctype[:100],
                size_bytes=len(data),
                blob_key=key,
                sha256=sha,
                source_upload=source[:255],
                uploaded_by=user_id,
            )
        )
        n += 1
    session.flush()
    return n


def attachments(session: Session, campaign_id: str) -> list[CampaignAttachment]:
    return list(
        session.scalars(
            select(CampaignAttachment)
            .where(CampaignAttachment.campaign_id == campaign_id)
            .order_by(CampaignAttachment.created_at, CampaignAttachment.filename)
        )
    )


def attachment_bytes(session: Session, campaign_id: str, attachment_id: str, blob_dir: str | None = None):  # type: ignore[no-untyped-def]
    from paralax.core.config import get_settings
    from paralax.storage.blobs import BlobStore

    att = session.get(CampaignAttachment, attachment_id)
    if att is None or att.campaign_id != campaign_id:
        return None, b""
    return att, BlobStore(blob_dir or get_settings().blob_dir).get(att.blob_key)


# ------------------------------------------------------------------------------------------ start / pause


def start(session: Session, campaign: Campaign, *, user: Any, clock: Clock) -> int:
    """The owner's approval: an approved brief (LinkedIn only), the companies on the approved target list, the
    batch released and the requests approved. Returns how many requests are now waiting to go."""
    if not so.is_send_only(campaign):
        raise SendOnlyError("This is not a send-only campaign.")
    if is_started(campaign):
        raise SendOnlyError("This campaign has already started.")
    if campaign.status == "archived":
        raise SendOnlyError("This campaign is archived.")
    acc = campaign_account(session, campaign)
    if acc is None:
        raise SendOnlyError("Choose the LinkedIn account to send from first (Edit settings).")
    if acc.status in ("retired", "banned", "suspended"):
        raise SendOnlyError(f"The LinkedIn account {acc.address} is {acc.status}; choose another one.")
    if "AE" not in [str(c).upper() for c in (campaign.target_countries or [])]:
        raise SendOnlyError("Add the United Arab Emirates to the campaign's countries first.")
    drafts = _campaign_messages(session, campaign.id, ("draft",))
    if not drafts:
        raise SendOnlyError("Upload the list first: there is nobody to send to yet.")
    now = clock.now()
    version = (
        session.scalar(select(func.max(Brief.version)).where(Brief.campaign_id == campaign.id)) or 0
    ) + 1
    from paralax.services.campaigns import brief_content, brief_hash

    brief = Brief(
        campaign_id=campaign.id,
        version=version,
        direction="Send LinkedIn connection requests to the owner's own list (send-only campaign).",
        offer="",
        geography="United Arab Emirates",
        goal_metric="Connection requests sent",
        limits={"channels_allowed": ["linkedin"], "languages": ["en"], "budget": None, "do_not_target": []},
        sender_name=acc.display_name or "",
        sender_company="",
        validation={"ok": True, "reasons": [], "send_only": True},
        created_by=user.id,
        approved_at=now,
    )
    brief.content_hash = brief_hash(brief)
    session.add(brief)
    session.flush()
    session.add(
        Approval(
            kind="brief",
            campaign_id=campaign.id,
            subject_type="brief",
            subject_id=brief.id,
            snapshot_hash=brief.content_hash,
            snapshot=brief_content(brief),
            status="approved",
            requested_by=user.id,
            decided_by=user.id,
            decided_at=now,
            notes="Start (send-only campaign)",
        )
    )
    campaign.approved_brief_id = brief.id
    campaign.status = "active"
    for cc in session.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == campaign.id)):
        cc.in_approved_target_list = True
    batch = _batch(session, campaign, clock)
    batch.status = "released"
    for m in drafts:
        m.status = "approved"
        m.sending_account_id = acc.id
        if m.batch_id != batch.id:
            m.batch_id = batch.id
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.send_only_started",
        actor_type="user",
        actor_id=user.id,
        campaign_id=campaign.id,
        payload={
            "brief_id": brief.id,
            "account_id": acc.id,
            "requests": len(drafts),
            "settings": so.own_settings_of(campaign).as_dict(),
        },
        clock=clock,
    )
    session.flush()
    return len(drafts)


def _unschedule(session: Session, campaign_id: str) -> int:
    """Planned but unsent requests go back to waiting (send jobs cancelled), so nothing goes out while
    the campaign is paused and nothing is lost."""
    from paralax.orchestrator.send_planner import PLAN_KEY

    n = 0
    for m in _campaign_messages(session, campaign_id, ("scheduled",)):
        gr = dict(m.gate_results or {})
        gr.pop(PLAN_KEY, None)
        m.gate_results = gr
        m.status = "approved"
        n += 1
        for j in session.scalars(
            select(Job).where(Job.kind == "message.send", Job.lead_id == m.lead_id, Job.status == "queued")
        ):
            if (j.payload or {}).get("message_id") == m.id:
                j.status = "cancelled"
    return n


def pause(
    session: Session,
    campaign: Campaign,
    *,
    actor_id: str,
    clock: Clock,
    actor_type: str = "user",
    reason: str = "",
) -> int:
    if not so.is_send_only(campaign) or campaign.status != "active":
        raise SendOnlyError("Only a running send-only campaign can be paused.")
    campaign.status = "paused"
    n = _unschedule(session, campaign.id)
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.paused",
        actor_type=actor_type,
        actor_id=actor_id,
        campaign_id=campaign.id,
        payload={"send_only": True, "unscheduled": n, "reason": reason[:300]},
        clock=clock,
    )
    session.flush()
    return n


def resume(session: Session, campaign: Campaign, *, user_id: str, clock: Clock) -> None:
    if not so.is_send_only(campaign) or campaign.status != "paused" or not campaign.approved_brief_id:
        raise SendOnlyError("Only a paused send-only campaign can be resumed.")
    campaign.status = "active"
    record_event(
        session,
        entity_type="campaign",
        entity_id=campaign.id,
        type="campaign.resumed",
        actor_type="user",
        actor_id=user_id,
        campaign_id=campaign.id,
        payload={"send_only": True},
        clock=clock,
    )
    session.flush()


# ------------------------------------------------------------------------------------------ at a glance


@dataclass
class Glance:
    settings: so.Settings
    account: SendingAccount | None
    started: bool
    status: str
    testing_mode: bool
    counts: dict[str, int]
    projection: so.Projection | None
    next_send_at: datetime | None
    attachments: list[CampaignAttachment]
    accounts: list[SendingAccount]


def counts(session: Session, campaign_id: str) -> dict[str, int]:
    out = {
        "people": 0,
        "to_send": 0,
        "sent": 0,
        "skipped": 0,
        "held": 0,
        "stopped": 0,
        "waiting_answer": 0,
        "accepted": 0,
        "replied": 0,
        "planned_today": 0,
    }
    msgs = _campaign_messages(session, campaign_id)
    lead_ids = {m.lead_id for m in msgs}
    inbound = (
        set(
            session.scalars(
                select(Message.lead_id).where(Message.lead_id.in_(lead_ids), Message.direction == "in")
            )
        )
        if lead_ids
        else set()
    )
    replied_states = {"replied", "warm", "meeting_booked", "proposal_sent", "won", "lost"}
    leads = (
        {lead.id: lead for lead in session.scalars(select(Lead).where(Lead.id.in_(lead_ids)))}
        if lead_ids
        else {}
    )
    cps = (
        {
            cp.id: cp
            for cp in session.scalars(
                select(ContactPoint).where(
                    ContactPoint.id.in_({m.contact_point_id for m in msgs if m.contact_point_id})
                )
            )
        }
        if msgs
        else {}
    )
    for m in msgs:
        out["people"] += 1
        outcome = _meta(m).get("outcome")
        lead = leads.get(m.lead_id)
        cp = cps.get(m.contact_point_id or "")
        if m.status in UNSENT:
            out["to_send"] += 1
            if m.status == "scheduled":
                out["planned_today"] += 1
        elif m.status in SENT:
            out["sent"] += 1
            replied = m.lead_id in inbound or (lead is not None and lead.state in replied_states)
            accepted = cp is not None and cp.linkedin_connected_at is not None
            if replied:
                out["replied"] += 1
            if accepted:
                out["accepted"] += 1
            if not replied and not accepted:
                out["waiting_answer"] += 1
        elif outcome == "skipped":
            out["skipped"] += 1
        elif outcome == "held":
            out["held"] += 1
        else:
            out["stopped"] += 1
    return out


def _account_sent_days(session: Session, account: SendingAccount, now: datetime, days: int = 21) -> list:  # type: ignore[type-arg]
    rows = session.scalars(
        select(Message.sent_at).where(
            Message.sending_account_id == account.id,
            Message.channel == "linkedin",
            Message.direction == "out",
            Message.linkedin_kind == "connection_note",
            Message.status.in_(("sending", "sent", "delivered", "bounced")),
            Message.sent_at >= now - timedelta(days=days),
        )
    )
    out = []
    for t in rows:
        if t is None:
            continue
        t = t if t.tzinfo is not None else t.replace(tzinfo=so.DUBAI)
        out.append(t.astimezone(so.DUBAI).date())
    return out


def sent_today(session: Session, campaign_id: str, now: datetime) -> int:
    day = now.astimezone(so.DUBAI).date()
    n = 0
    for m in _campaign_messages(session, campaign_id, SENT):
        if m.sent_at is not None and m.sent_at.astimezone(so.DUBAI).date() == day:
            n += 1
    return n


def projection(session: Session, campaign: Campaign, now: datetime, remaining: int) -> so.Projection:
    from paralax.compliance.uae import UAE_RULES
    from paralax.orchestrator.linkedin_budget import daily_cap
    from paralax.services.campaign_limits import account_limits

    s = so.settings_of(campaign)
    acc = campaign_account(session, campaign)
    rules = UAE_RULES["linkedin"]
    caps = account_limits(acc, now) if acc is not None else None
    warm = None
    if acc is not None:

        def warm(day):  # type: ignore[no-untyped-def]
            at = datetime.combine(day, datetime.min.time(), tzinfo=so.DUBAI).replace(hour=12)
            # every request needs a profile read first: two actions of the account's one daily budget
            return daily_cap(acc, at) // 2

    return so.project(
        s,
        remaining=remaining,
        now=now,
        sent_days=_account_sent_days(session, acc, now) if acc is not None else [],
        sent_today=sent_today(session, campaign.id, now),
        day_cap=caps.invites_per_day if caps is not None else None,
        week_cap=caps.invites_per_week if caps is not None else int(rules["owner_invites_per_week"]),
        pending_max=caps.pending_max if caps is not None else int(rules["owner_pending_invites_max"]),
        pending_days=int(rules["pending_window_days"]),
        warmup_cap=warm,
    )


def glance(session: Session, campaign: Campaign, now: datetime) -> Glance:
    from paralax.orchestrator.send_planner import PLAN_KEY
    from paralax.services.ops import is_held

    c = counts(session, campaign.id)
    nxt = None
    for m in _campaign_messages(session, campaign.id, ("scheduled",)):
        slot = ((m.gate_results or {}).get(PLAN_KEY) or {}).get("slot")
        if slot:
            t = datetime.fromisoformat(str(slot))
            nxt = t if nxt is None or t < nxt else nxt
    return Glance(
        settings=so.settings_of(campaign),
        account=campaign_account(session, campaign),
        started=is_started(campaign),
        status=campaign.status,
        testing_mode=is_held(session),
        counts=c,
        projection=projection(session, campaign, now, c["to_send"]) if c["to_send"] else None,
        next_send_at=nxt,
        attachments=attachments(session, campaign.id),
        accounts=linkedin_accounts(session),
    )
