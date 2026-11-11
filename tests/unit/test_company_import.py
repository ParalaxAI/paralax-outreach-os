"""Importing the owner's company list (11 Nov 2026): the reader, the rules and what is stored.
Uses an invented workbook; no real dealer data is kept in the repository."""

from __future__ import annotations

import csv
import zipfile

import pytest
from sqlalchemy import select

from paralax.db.models import CampaignCompany, Company, ContactPoint, Event
from paralax.domain.suppression import suppress
from paralax.orchestrator.pipeline import imported_campaign_companies
from paralax.services import company_import as ci
from paralax.services.campaigns import create_campaign
from paralax.services.xlsx_reader import XlsxError, read_workbook

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
HEADER = [
    "Company",
    "Old Number",
    "New Number",
    "Email",
    "Email Label",
    "Why",
    "LinkedIn",
    "Designation",
    "Status",
]
ROWS = [
    [
        "Alpha Motors",
        "+971 50 111 2222\n+971 4 333 4444",
        "+971 55 999 8888",
        "info@alpha.example\nhr@alpha.example",
        "Useful\nNot useful",
        "Main company inbox\nSales team",
        "https://linkedin.example/a",
        "Owner",
        "Not contacted",
    ],
    [
        "Beta Cars",
        "+971 50 777 6666",
        "",
        "sales@beta.example",
        "Useful",
        "Dealer's own listed email",
        "",
        "",
        "",
    ],
    ["Gamma Autos", "+971 50 000 0001", "", "", "", "", "", "", "Contacted"],
    ["Delta Foreign", "+44 7888 775555", "", "", "", "", "", "", "Not contacted"],
    ["Alpha Motors", "+971 50 123 4567", "", "", "", "", "", "", "Not contacted"],
    ["Epsilon Bad", "+971 50 656 651709", "", "", "", "", "", "", "Not contacted"],
]


def _xlsx(path, rows) -> None:
    def cell(ref, text):
        return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'

    body = ""
    for i, row in enumerate(rows, start=1):
        cells = "".join(
            cell(f"{chr(65 + j)}{i}", str(v).replace("&", "&amp;")) for j, v in enumerate(row) if v != ""
        )
        body += f'<row r="{i}">{cells}</row>'
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{ns}" xmlns:r="{REL}"><sheets>'
            '<sheet name="Dealers" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{PKG}">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>'
        )


def test_reader_reads_rows_and_refuses_entity_tricks(tmp_path) -> None:
    f = tmp_path / "d.xlsx"
    _xlsx(f, [HEADER, ROWS[0]])
    rows = read_workbook(f)["Dealers"]
    assert rows[0][0] == "Company" and rows[1][0] == "Alpha Motors" and "\n" in rows[1][1]
    bad = tmp_path / "bad.xlsx"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("xl/workbook.xml", '<!DOCTYPE x [<!ENTITY a "b">]><workbook/>')
        z.writestr("xl/_rels/workbook.xml.rels", "<Relationships/>")
    with pytest.raises(XlsxError, match="entity"):
        read_workbook(bad)
    with pytest.raises(XlsxError):
        read_workbook(tmp_path / "missing.xlsx")


def test_parse_applies_every_rule_and_reports_it(tmp_path) -> None:
    f = tmp_path / "d.xlsx"
    _xlsx(f, [HEADER, *ROWS])
    plan = ci.parse(f)
    names = [r.name for r in plan.rows]
    assert names == [
        "Alpha Motors",
        "Beta Cars",
        "Delta Foreign",
        "Epsilon Bad",
    ]  # Gamma contacted, 2nd Alpha twice
    alpha = plan.rows[0]
    assert alpha.whatsapp == [
        ("+971559998888", "New Number"),
        ("+971501112222", "Old Number"),
    ]  # new number first
    assert [n for n, _ in alpha.phones] == ["+97143334444"]  # a landline is a phone number, not WhatsApp
    assert alpha.emails == [("info@alpha.example", "Main company inbox")]  # 'Not useful' dropped
    assert alpha.designation == "Owner" and alpha.linkedin.startswith("https://")
    assert any("Gamma Autos" in s and "Contacted" in s for s in plan.skipped)
    assert any("appears twice" in s for s in plan.skipped)
    assert any("not a UAE number" in i for i in plan.issues) and any(
        "not a valid phone" in i for i in plan.issues
    )
    assert plan.rows[2].whatsapp == [] and plan.summary()["with_whatsapp_number"] == 2


def test_csv_works_too(tmp_path) -> None:
    f = tmp_path / "d.csv"
    with f.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows([HEADER, ROWS[1]])
    assert [r.name for r in ci.parse(f).rows] == ["Beta Cars"]
    with pytest.raises(ValueError, match="Company"):
        (tmp_path / "x.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        ci.parse(tmp_path / "x.csv")


def test_apply_stores_companies_and_contacts_but_contacts_nobody(session, clock, tmp_path) -> None:
    from paralax.db.models import Message

    f = tmp_path / "d.xlsx"
    _xlsx(f, [HEADER, ROWS[0], ROWS[1]])
    camp = create_campaign(session, name="Imported", owner_user_id=None, clock=clock)
    suppress(session, type="email", value="sales@beta.example", reason="stop", clock=clock)  # a DNC email
    res = ci.apply(session, camp, ci.parse(f), clock=clock)
    assert res.created == 1 and res.blocked_by_dnc and "Beta Cars" in res.blocked_by_dnc[0]
    cc = session.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == camp.id)).one()
    assert cc.priority == 2 and cc.status == "imported" and cc.scores["source"] == ci.SOURCE
    assert [
        c.id
        for c in [
            x.company_id and session.get(Company, x.company_id)
            for x in imported_campaign_companies(session, camp.id)
        ]
    ] == [cc.company_id]
    cps = session.scalars(select(ContactPoint).where(ContactPoint.company_id == cc.company_id)).all()
    wa = [c for c in cps if c.channel == "whatsapp"]
    assert len(wa) == 2 and all(c.verification == "unverified" and not c.publicly_listed for c in wa)
    assert {c.channel for c in cps} == {"whatsapp", "phone", "email"} and all(c.source for c in cps)
    assert session.scalars(select(Message)).all() == []  # importing sends nothing
    assert (
        session.scalars(select(Event).where(Event.type == "campaign.companies_imported"))
        .one()
        .payload["created"]
        == 1
    )
    again = ci.apply(session, camp, ci.parse(f), clock=clock)  # a second import adds nothing
    assert again.created == 0 and again.already_there == 1


def test_owner_attestation_marks_numbers_public(session, clock, tmp_path) -> None:
    f = tmp_path / "d.xlsx"
    _xlsx(f, [HEADER, ROWS[0]])
    camp = create_campaign(session, name="Attested", owner_user_id=None, clock=clock)
    ci.apply(session, camp, ci.parse(f), numbers_public=True, clock=clock)
    assert all(
        c.publicly_listed
        for c in session.scalars(select(ContactPoint).where(ContactPoint.channel == "whatsapp"))
    )


def test_imported_companies_go_straight_to_research_and_never_to_discovery(session, clock, tmp_path) -> None:
    from paralax.db.models import Job
    from paralax.orchestrator.pipeline import start_imported_research

    f = tmp_path / "d.xlsx"
    _xlsx(f, [HEADER, ROWS[0], ROWS[3]])
    camp = create_campaign(session, name="Direct", owner_user_id=None, clock=clock)
    ci.apply(session, camp, ci.parse(f), clock=clock)
    assert start_imported_research(session, camp.id, clock) == 2
    kinds = [j.kind for j in session.scalars(select(Job).where(Job.campaign_id == camp.id))]
    assert kinds.count("agent.proxy_researcher") == 2 and "agent.market_mapper" not in kinds
    assert start_imported_research(session, camp.id, clock) == 2  # again: the same keyed jobs, no duplicates
    assert len(session.scalars(select(Job).where(Job.kind == "agent.proxy_researcher")).all()) == 2
