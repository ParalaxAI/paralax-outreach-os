"""UAE compliance pack (PDPL, TDRA marketing rules, WhatsApp / LinkedIn platform policies).

PROVISIONAL. This is our reading of the rules, not legal advice, and needs legal review before volume
is scaled (BUILD_PLAN risk 6). Full pack with sources and open questions: docs/compliance/UAE_PACK.md.
Every value lives in `UAE_RULES` so the pack can be saved to `compliance_packs.rules` and changed without
code edits.

Hours, with the rule text we rely on (Day 5, 10 Nov 2026):
- Cabinet Resolution 56/2024 (telemarketing; in force 27 Aug 2024; penalties: Resolution 57/2024).
  MoET announcement (opened 10 Nov 2026): "Making phone calls must be made between 9 am to 6 pm."
  Per owner decision G6 and law-firm summaries it covers marketing calls AND marketing text and social-media
  messages, and bars numbers on the Do Not Call Register. Official text: uaelegislation.gov.ae
  legislations/2519 (HTTP 403 to our fetch; no PDF found on moet.gov.ae) -> scope is SECONDARY.
- TDRA Unsolicited Electronic Communications policy v1.1 (2022): no marketing SMS 21:00-07:00
  (secondary: owner decisions G6/G8, Channel Operator SOURCES S44; the TDRA PDF was not opened).
- Owner decision G6 (etiquette, stricter than both): no planned first messages on Saturday or Sunday; Friday
  only before 11:30 (send planner).
- Owner decision A2 (provisional): first messages and follow-ups Mon-Fri 09:00-18:00 Asia/Dubai, inside both
  windows above -> ``allowed_hours``.
- Owner decision G8: replies to people who wrote to us first, every day 09:00-21:00 -> ``reply_hours``.
  Inside TDRA's SMS window, OUTSIDE Resolution 56/2024's 18:00 close: open legal question (is a reply in a
  conversation the person started "marketing"?). STOP is processed at any hour (not a send).
PDPL lawful basis per lead: compliance/lawful_basis.py (Gate 8 blocks a first message without one).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from paralax.compliance.base import CompliancePack, OutboundContext
from paralax.domain.checklist import LINK_RE, PRICE_RE
from paralax.domain.optout import (
    OPT_OUT_LINE_AR,
    OPT_OUT_LINE_EN,
    detect_inbound_opt_out,
    has_arabic_opt_out,
    has_arabic_text,
    has_english_opt_out,
    opt_out_lines_text,
)

UAE_RULES: dict[str, Any] = {
    "country": "AE",
    "version": 1,
    "provisional": True,
    "needs_legal_review": True,
    # official texts not yet read by a human (docs/compliance/UAE_PACK.md, open question Q7)
    "sources_pending": [
        "TDRA Unsolicited Electronic Communications policy v1.1 (official text)",
        "PDPL (Federal Decree-Law 45/2021) and its Executive Regulations",
        "Cabinet Resolution 56/2024 (official text; hours confirmed on the MoET page)",
        "WhatsApp Business Policy",
        "LinkedIn User Agreement",
    ],
    "timezone": "Asia/Dubai",  # UTC+4 all year, no DST
    # A2 (provisional): Monday-Friday 09:00-18:00 local. CR 56/2024 (MoET): "between 9 am to 6 pm";
    # TDRA UEC v1.1: no marketing SMS 21:00-07:00. Weekdays only: G6 etiquette (stricter than the law).
    "allowed_hours": {"weekdays": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"},
    # Owner decision G8 (10 Nov 2026): replies to people who messaged US first may go out every day,
    # 09:00-21:00 Dubai time (TDRA SMS policy bars 21:00-07:00). First messages and follow-ups keep
    # allowed_hours above.
    # STOP is processed at intake at any hour (it is not a send).
    "reply_hours": {"weekdays": [0, 1, 2, 3, 4, 5, 6], "start": "09:00", "end": "21:00"},
    "opt_out": {
        "required": True,
        "lines": {"en": OPT_OUT_LINE_EN, "ar": OPT_OUT_LINE_AR},
        "arabic_required_for_arabic_messages": True,
        "first_message_text_only": True,
    },
    "sender_identification": {"required": True, "names": ["Paralax"], "accept_display_name": True},
    "supported_channels": ["email", "whatsapp", "linkedin"],
    "whatsapp": {
        "first_touch_requires_publicly_listed": True,
        "first_touch_text_only": True,
        "no_broadcast": True,
        "max_unanswered": 2,  # first + one follow-up before any reply (override: whatsapp.max_unanswered)
        "no_personal_line": True,
    },
    "linkedin": {
        "note_no_link": True,
        "note_pitch_words": [
            "price",
            "pricing",
            "prices",
            "offer",
            "offers",
            "demo",
            "book",
            "booking",
            "discount",
            "trial",
            "calendly",
            "buy",
            "purchase",
            "sales call",
        ],
        "note_max_chars": 300,
        "message_requires_connection": True,
        "respect_platform_invite_limits": True,
    },
}


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


class UAEPack(CompliancePack):
    country = "AE"

    def __init__(self, rules: Mapping[str, Any] | None = None) -> None:
        self.rules = copy.deepcopy(dict(rules) if rules is not None else UAE_RULES)
        self._tz = ZoneInfo(self.rules["timezone"])

    # ---- hours -------------------------------------------------------------------------------------
    def allowed_now(self, dt_utc: datetime, *, is_reply: bool = False) -> bool:
        if dt_utc is None or dt_utc.tzinfo is None:
            return False
        local = dt_utc.astimezone(self._tz)
        ah = (self.rules.get("reply_hours") if is_reply else None) or self.rules["allowed_hours"]
        if local.weekday() not in ah["weekdays"]:
            return False
        return _hhmm(ah["start"]) <= local.time().replace(tzinfo=None) < _hhmm(ah["end"])

    # ---- opt-out -----------------------------------------------------------------------------------
    def opt_out_line(self, language: str) -> str:
        lines = self.rules["opt_out"]["lines"]
        return lines["ar"] if (language or "").lower().startswith("ar") else lines["en"]

    def detect_opt_out(self, text: str) -> bool:
        return detect_inbound_opt_out(text)

    # ---- outbound ----------------------------------------------------------------------------------
    def check_outbound(self, ctx: OutboundContext) -> list[str]:
        msg = ctx.message
        if msg is None:
            return ["compliance:message_missing"]
        out: list[str] = []
        body = msg.body or ""
        channel = (msg.channel or "").lower()

        if channel not in self.rules["supported_channels"]:
            out.append(f"compliance:channel_not_supported:{channel or 'none'}")

        # opt-out line, every message
        oo = self.rules["opt_out"]
        if oo["required"]:
            is_arabic = (msg.language or "").lower().startswith("ar") or has_arabic_text(body)
            # Every message carries an opt-out. An Arabic message carries the Arabic line (which includes the
            # STOP keyword); any other message carries the English line.
            if is_arabic and (msg.language or "").lower().startswith("ar"):
                if not (has_arabic_opt_out(body) or has_english_opt_out(body)):
                    out.append("compliance:missing_opt_out")
            elif not has_english_opt_out(body):
                out.append("compliance:missing_opt_out")
            if oo["arabic_required_for_arabic_messages"] and is_arabic and not has_arabic_opt_out(body):
                out.append("compliance:missing_arabic_opt_out")
            if oo["first_message_text_only"] and ctx.is_first_touch:
                if any(LINK_RE.search(line) for line in opt_out_lines_text(body)):
                    out.append("compliance:opt_out_not_text_only")

        # allowed hours
        if not self.allowed_now(ctx.now, is_reply=bool(getattr(ctx, "is_reply", False))):
            out.append("compliance:outside_allowed_hours")

        # sender identification
        sid = self.rules["sender_identification"]
        if sid["required"]:
            low = body.casefold()
            ok = any(n.casefold() in low for n in sid["names"])
            display = (getattr(ctx.sending_account, "display_name", "") or "").strip()
            if not ok and sid.get("accept_display_name") and len(display) >= 3:
                ok = display.casefold() in low
            if not ok:
                out.append("compliance:sender_not_identified")

        if channel == "whatsapp":
            out += self._whatsapp(ctx)
        elif channel == "linkedin":
            out += self._linkedin(ctx)
        return out

    def _whatsapp(self, ctx: OutboundContext) -> list[str]:
        r = self.rules["whatsapp"]
        out: list[str] = []
        cp = ctx.contact_point
        prior = [m for m in ctx.prior_outbound_to_lead if (m.channel or "") == "whatsapp"]
        first = ctx.is_first_touch or not prior
        if first:
            # Owner switch (campaign option): cold first touch to any verified number is allowed.
            require_public = r["first_touch_requires_publicly_listed"] and not ctx.policies.get(
                "campaign.whatsapp_cold_first_touch", False
            )
            if require_public and not (cp is not None and cp.publicly_listed):
                out.append("compliance:whatsapp_not_public_number")
            if r["first_touch_text_only"] and ctx.attachments:
                out.append("compliance:whatsapp_first_touch_not_text_only")
        if r["no_broadcast"] and (len(ctx.recipients) > 1 or getattr(ctx, "is_group", False)):
            out.append("compliance:whatsapp_broadcast")
        limit = ctx.policies.get("whatsapp.max_unanswered", r["max_unanswered"])
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            limit = r["max_unanswered"]
        last_in = ctx.last_inbound_at
        unanswered = [m for m in prior if last_in is None or (m.sent_at is not None and m.sent_at > last_in)]
        if len(unanswered) >= limit:
            out.append("compliance:whatsapp_max_unanswered")
        sa = ctx.sending_account
        if r["no_personal_line"] and sa is not None and (sa.config or {}).get("personal_line"):
            out.append("compliance:whatsapp_personal_line")
        return out

    def _linkedin(self, ctx: OutboundContext) -> list[str]:
        r = self.rules["linkedin"]
        out: list[str] = []
        body = ctx.message.body or ""
        kind = (ctx.linkedin_kind or "").lower()
        if kind == "connection_note":
            if r["note_no_link"] and LINK_RE.search(body):
                out.append("compliance:linkedin_note_link")
            words = "|".join(re.escape(w) for w in r["note_pitch_words"])
            if re.search(rf"\b(?:{words})\b", body, re.IGNORECASE) or PRICE_RE.search(body):
                out.append("compliance:linkedin_note_pitch")
            if len(body) > r["note_max_chars"]:
                out.append("compliance:linkedin_note_too_long")
            if r["respect_platform_invite_limits"]:
                out += self._invite_limits(ctx)
        elif kind == "message":
            if r["message_requires_connection"] and not ctx.linkedin_connected:
                out.append("compliance:linkedin_not_connected")
        elif kind == "inmail":
            pass  # Sales Navigator InMail reaches non-connections; who and how many: the health gate
        else:
            out.append(f"compliance:linkedin_unknown_kind:{kind or 'none'}")
        return out

    @staticmethod
    def _invite_limits(ctx: OutboundContext) -> list[str]:
        out: list[str] = []
        limits = getattr(ctx.sending_account, "platform_limit", None) or {}
        remaining = limits.get("remaining_invites")
        if remaining is not None and remaining <= 0:
            out.append("compliance:linkedin_invite_limit")
        for key, count in (
            ("daily_invites", ctx.linkedin_invites_today),
            ("weekly_invites", ctx.linkedin_invites_week),
        ):
            cap = limits.get(key)
            if cap is None:
                continue
            if count is None:
                out.append("compliance:linkedin_invite_count_unknown")
            elif count >= cap:
                out.append("compliance:linkedin_invite_limit")
        return sorted(set(out), key=out.index)
