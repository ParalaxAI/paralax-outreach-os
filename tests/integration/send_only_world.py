"""A send-only LinkedIn campaign world for tests (owner, 10 Dec 2026): an admin, a fake LinkedIn account past
its warm-up, a send-only campaign pinned to it, and helpers to build upload files. Invented people only."""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.core.clock import FrozenClock
from paralax.db.models import AccountPool, Campaign, SendingAccount, User
from paralax.orchestrator.linkedin_budget import WARMUP_KEY
from paralax.services import send_only as svc
from paralax.services.campaigns import create_campaign

ACCOUNT_REF = "fake-li-sendonly"
TEMPLATE = (
    "Hi {First}, I follow {Company} and the UAE car trade. Harman here, from Paralax. Happy to connect."
)
HEADER = ["LinkedIn URL", "Name", "Company", "Title", "Note", "Order", "Status"]


@dataclass
class World:
    campaign_id: str
    admin_id: str
    account_id: str


def make_world(
    session: Session,
    clock: FrozenClock,
    *,
    settings: dict[str, Any] | None = None,
    display_name: str = "Harman",
    warm: bool = True,
) -> World:
    admin = User(name="Owner", email="owner@sendonly.test", password_hash="!no-login", role="admin")  # noqa: S106
    session.add(admin)
    pool = AccountPool(channel="linkedin", name="LinkedIn pool", status="active")
    session.add(pool)
    session.flush()
    health = {WARMUP_KEY: (clock.now() - timedelta(days=40 if warm else 1)).isoformat()}
    acc = SendingAccount(
        pool_id=pool.id,
        channel="linkedin",
        provider="fake",
        address="harman-sendonly",
        display_name=display_name,
        provider_account_ref=ACCOUNT_REF,
        status="active",
        current_daily_volume=60,
        default_daily_volume=60,
        timezone="Asia/Dubai",
        health=health,
    )
    session.add(acc)
    session.flush()
    camp = create_campaign(
        session,
        name="Dealers send-only",
        timezone="Asia/Dubai",
        target_countries=["AE"],
        owner_user_id=admin.id,
        clock=clock,
    )
    svc.make_send_only(session, camp, user_id=admin.id, clock=clock)
    raw = {"account_id": acc.id, "template": TEMPLATE, **(settings or {})}
    _s, errors, _summary = svc.save_settings(session, camp, raw, user_id=admin.id, clock=clock)
    assert not errors, errors
    session.commit()
    return World(camp.id, admin.id, acc.id)


def word(i: int) -> str:
    """0 -> "Aa", 1 -> "Ab", ... (no digits: numbers in a note need evidence)."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    return (letters[(i // 26) % 26] + letters[i % 26]).capitalize()


def person_rows(n: int, *, start: int = 0, per_company: int = 1, note: str = "") -> list[list[str]]:
    """n invented people; ``per_company`` people share each company."""
    rows = []
    for i in range(start, start + n):
        co = f"Dune Motors {word(i // per_company)}"
        rows.append(
            [
                f"https://www.linkedin.com/in/person-{i:03d}/?trk=list",
                f"Sami{word(i).lower()} Haddad",
                co,
                "Sales Manager",
                note,
                str(i + 1),
                "",
            ]
        )
    return rows


def csv_bytes(rows: list[list[str]], header: list[str] | None = None) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header or HEADER)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def xlsx_bytes(rows: list[list[str]], header: list[str] | None = None) -> bytes:
    """A minimal one-sheet .xlsx (inline strings), as the company-import tests build it."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"

    def cell(ref: str, text: str) -> str:
        return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'

    body = ""
    for i, row in enumerate([header or HEADER, *rows], start=1):
        cells = "".join(
            cell(f"{chr(65 + j)}{i}", str(v).replace("&", "&amp;")) for j, v in enumerate(row) if v != ""
        )
        body += f'<row r="{i}">{cells}</row>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
            '<sheet name="People" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{pkg}">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>'
        )
    return buf.getvalue()


def zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def upload(
    session: Session,
    clock: FrozenClock,
    world: World,
    filename: str,
    body: bytes,
    *,
    blob_dir: str,
) -> tuple[svc.UploadPlan, svc.ApplyResult]:
    camp = session.get_one(Campaign, world.campaign_id)
    plan = svc.plan_upload(session, camp, svc.read_upload(filename, body), now=clock.now())
    res = svc.apply_upload(
        session, camp, plan, source_name=filename, user_id=world.admin_id, clock=clock, blob_dir=blob_dir
    )
    session.commit()
    return plan, res


def start(session: Session, clock: FrozenClock, world: World) -> int:
    camp = session.get_one(Campaign, world.campaign_id)
    n = svc.start(session, camp, user=session.get_one(User, world.admin_id), clock=clock)
    session.commit()
    return n
