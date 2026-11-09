"""Render a company page to a self-contained, printable one-page HTML document (RB-014, RB-015, RB-024).

Jinja2 with autoescaping (every value from the database is escaped); no external CSS, fonts or scripts;
English and RTL-safe: text blocks carry ``dir="auto"`` with ``unicode-bidi: plaintext``, so an Arabic company
name or an Arabic-led sentence renders in its own direction inside the left-to-right page.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import escape

from paralax.agents.report_builder.pages import METRIC_PLAIN

TEMPLATES = Path(__file__).resolve().parent / "templates"


@lru_cache(maxsize=1)
def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def chart_svg(chart: Mapping[str, Any] | None, *, target_label: str = "") -> str:
    """A horizontal dot strip on a common zero-based axis: peers as small circles, the company as a larger
    labelled diamond, the median as a dashed line; non-replies sit past the axis end, marked "no reply"."""
    if not chart or not chart.get("points"):
        return ""
    w, h, left, right = 640, 78, 12, 70
    span = w - left - right
    top = float(chart.get("max") or 0) or 1.0
    top *= 1.05

    def x(v: float) -> float:
        return left + span * max(0.0, min(1.0, v / top))

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" role="presentation">',
        f'<line x1="{left}" y1="40" x2="{left + span}" y2="40" stroke="#9aa3ad" stroke-width="1"/>',
        f'<text x="{left}" y="62" font-size="10" fill="#5b6573">0</text>',
    ]
    med = chart.get("median")
    if isinstance(med, int | float) and not math.isinf(med):
        mx = x(float(med))
        parts.append(
            f'<line x1="{mx:.1f}" y1="22" x2="{mx:.1f}" y2="56" stroke="#5b6573" stroke-dasharray="3 3"/>'
        )
        parts.append(f'<text x="{mx + 3:.1f}" y="20" font-size="10" fill="#5b6573">median</text>')
    no_reply_x = left + span + 30
    has_censored = False
    for p in chart["points"]:
        if p.get("value") is None:
            cx, has_censored = no_reply_x, True
        else:
            cx = x(float(p["value"]))
        if p.get("is_target"):
            d = 7
            parts.append(
                f'<polygon points="{cx:.1f},{40 - d} {cx + d:.1f},40 {cx:.1f},{40 + d} {cx - d:.1f},40" '
                'fill="#0b5cad" stroke="#1d232b" stroke-width="1"/>'
            )
            if target_label:
                anchor = "end" if cx > w * 0.7 else "start"
                parts.append(
                    f'<text x="{cx:.1f}" y="{40 - d - 4}" font-size="11" font-weight="600" fill="#1d232b" '
                    f'text-anchor="{anchor}">{escape(target_label)}</text>'
                )
        else:
            parts.append(f'<circle cx="{cx:.1f}" cy="40" r="3.5" fill="#9aa3ad" fill-opacity="0.85"/>')
    if has_censored:
        parts.append(f'<text x="{no_reply_x - 16}" y="62" font-size="10" fill="#5b6573">no reply</text>')
    parts.append("</svg>")
    return "".join(parts)


def _day(iso_date: str | None) -> str:
    if not iso_date:
        return "not recorded"
    d = date.fromisoformat(iso_date[:10])
    return f"{d.day} {d.strftime('%b %Y')}"


def render_page(page: Mapping[str, Any], *, change_note: str = "", content_hash: str = "") -> str:
    tpl = _env().get_template("report.html")
    return tpl.render(
        content_hash=content_hash,
        page=page,
        metric_plain=METRIC_PLAIN.get(str(page.get("metric")), "report"),
        data_date_text=_day(page.get("data_as_of") or page.get("data_date")),
        chart_svg=chart_svg(page.get("chart"), target_label=str(page.get("company_name") or "")),
        change_note=change_note,
    )
