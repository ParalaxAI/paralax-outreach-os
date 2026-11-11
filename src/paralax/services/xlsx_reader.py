"""A small, dependency-free reader for .xlsx files (values only; no formulas, styles or macros).

An .xlsx is a zip of XML. This reads the sheet names, the shared strings and each sheet's cells into rows of
text. Used by the company importer (``services/company_import``), so a spreadsheet of companies can be loaded
without adding a library."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_COL = re.compile(r"([A-Z]+)")


class XlsxError(Exception):
    """The file is not a readable .xlsx workbook."""


def _parse(data: bytes) -> ET.Element:
    """Parse one XML part. A spreadsheet never needs entity definitions, so a file with any is refused (it is
    how XML bomb files are made)."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise XlsxError("the file contains XML entity definitions and was refused")
    return ET.fromstring(data)  # noqa: S314 - entity definitions were refused above


def _col_index(ref: str) -> int:
    m = _COL.match(ref or "")
    if not m:
        return 0
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _shared(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    root = _parse(z.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")) for si in root.findall("m:si", NS)]


def _sheet_files(z: zipfile.ZipFile) -> list[tuple[str, str]]:
    wb = _parse(z.read("xl/workbook.xml"))
    rels = _parse(z.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", NS)}
    out = []
    for sh in wb.findall("m:sheets/m:sheet", NS):
        rid = sh.get(f"{{{NS['r']}}}id")
        path = target.get(rid) or ""
        path = path.lstrip("/")
        out.append((sh.get("name") or "Sheet", path if path.startswith("xl/") else f"xl/{path}"))
    return out


def read_workbook(path: str | Path) -> dict[str, list[list[str]]]:
    """{sheet name: rows}, each row a list of cell texts (empty string for a blank cell)."""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise XlsxError(f"not a readable .xlsx file: {exc}") from exc
    with z:
        try:
            strings = _shared(z)
            sheets = _sheet_files(z)
        except (KeyError, ET.ParseError) as exc:
            raise XlsxError(f"the workbook structure is not readable: {exc}") from exc
        result: dict[str, list[list[str]]] = {}
        for name, file in sheets:
            if file not in z.namelist():
                continue
            root = _parse(z.read(file))
            rows: list[list[str]] = []
            for row in root.iter(f"{{{NS['m']}}}row"):
                cells: dict[int, str] = {}
                for c in row.findall("m:c", NS):
                    kind, idx = c.get("t"), _col_index(c.get("r") or "")
                    if kind == "s":
                        v = c.find("m:v", NS)
                        text = strings[int(v.text)] if v is not None and v.text is not None else ""
                    elif kind == "inlineStr":
                        text = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
                    else:
                        v = c.find("m:v", NS)
                        text = (v.text or "") if v is not None else ""
                        if kind is None and text.endswith(".0") and text[:-2].lstrip("-").isdigit():
                            text = text[:-2]  # a whole number stored as a float
                    cells[idx] = text.strip()
                if cells:
                    rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            result[name] = rows
        return result
