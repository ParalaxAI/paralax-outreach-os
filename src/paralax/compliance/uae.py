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
- Owner decision G8 (narrowed 10 Nov: no messages of any kind on Saturday or Sunday): replies to people who
  wrote to us first, Mon-Fri 09:00-21:00 -> ``reply_hours``; weekend replies go out Monday from 09:00,
  oldest first, paced per number.
- Owner decision 10 Nov: per-recipient WhatsApp cap, 1 a day and 2 a rolling week to the same number (first
  messages and follow-ups; replies to someone who wrote to us are not counted or capped) -> Gate 8.
  Inside TDRA's SMS window, OUTSIDE Resolution 56/2024's 18:00 close: open legal question (is a reply in a
  conversation the person started "marketing"?). STOP is processed at any hour (not a send).
PDPL lawful basis per lead: compliance/lawful_basis.py (Gate 8 blocks a first message without one).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from paralax.compliance.base import CompliancePack, OutboundContext
from paralax.domain.attachments import owner_videos_only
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

if TYPE_CHECKING:
    from paralax.services.campaign_limits import Hours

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
    # Locked (CLAUDE.md, owner decision G6): first messages and follow-ups on a Friday go out before 11:30
    # only (Friday is a half day). The send planner already plans WhatsApp that way; this makes the gate
    # enforce it on every channel, so a retry or reschedule never lands on a Friday afternoon.
    "friday_end": "11:30",
    # Owner decision G8 (10 Nov 2026), narrowed the same day (no messages of any kind on Saturday or Sunday):
    # replies to people who messaged US first may go out Monday-Friday (Friday included) 09:00-21:00 Dubai
    # time (TDRA SMS policy bars 21:00-07:00). A weekend reply waits for Monday 09:00 and goes out oldest
    # first, paced per number (send_planner.before_send). First messages and follow-ups keep allowed_hours.
    # STOP is processed at intake at any hour (it is not a send).
    "reply_hours": {"weekdays": [0, 1, 2, 3, 4], "start": "09:00", "end": "21:00"},
    # Owner decision 29 Nov 2026 (replaces G6/G8's weekend ban for EMAIL only): email may also go out on
    # Saturday and Sunday, same hours. WhatsApp and LinkedIn stay Monday-Friday. Resolution 56/2024 sets
    # hours, not days (one commentary reads "on weekdays": open question Q3, risk accepted by the owner).
    "weekend_channels": ["email"],
    # Owner decision 10 Nov 2026: per-recipient WhatsApp frequency cap (Gate 8). First messages and follow-ups
    # to the same number count; replies to someone who wrote to us don't count and aren't capped.
    "whatsapp_recipient_cap": {"per_day": 1, "per_rolling_week": 2},
    # Owner decision 16 Nov 2026: NO "Reply STOP" line on outgoing messages, so a message reads as a person
    # writing, not a system. This is the owner's call and a legal risk the owner has accepted; it is one
    # switch: set required to True and every message carries the line again (the Copywriter, the
    # Conversation Manager and send gate 8 all follow it). Inbound opt-outs are untouched: STOP, or any
    # refusal in a reply, is still detected at any hour and puts the person on do-not-contact everywhere.
    "opt_out": {
        "required": False,
        "lines": {"en": OPT_OUT_LINE_EN, "ar": OPT_OUT_LINE_AR},
        "arabic_required_for_arabic_messages": True,
        "first_message_text_only": True,
    },
    # A LinkedIn connection request already shows who sends it (name, photo, profile), so its note need not
    # name the sender; every other message still must (owner, 10 Dec 2026).
    "sender_identification": {
        "required": True,
        "names": ["Paralax"],
        "accept_display_name": True,
        "connection_note_exempt": True,
    },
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
        # Owner, 2 Dec 2026 (LOCKED: the account is permanent): hard caps well under LinkedIn's own (~100 a
        # week). The lower of these and what the platform reports always applies.
        # Owner, 10 Dec 2026 (D1, docs/decisions/2026-12-10-send-only-campaigns.md): 25 a day per account (was
        # 15), all campaigns. The week (80), waiting (150) and 21-day window are unchanged.
        "owner_invites_per_day": 25,
        "owner_invites_per_week": 80,
        "owner_pending_invites_max": 150,  # notes sent in the last 21 days and not accepted
        "pending_window_days": 21,
        # after a connection: at most ONE message without a reply (no chasing on LinkedIn)
        "max_unanswered_messages": 1,
    },
}


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _inside(hours: Hours, local: datetime, *, is_reply: bool) -> bool:
    """Is ``local`` (Dubai time) inside the campaign's days and hours? The window is clamped to the legal
    floor here too (TDRA: 08:00-21:00 Dubai), so no stored or hand-built value can open the night."""
    from paralax.services.campaign_limits import LEGAL_EARLIEST, LEGAL_LATEST

    if (local.month, local.day) in hours.holidays or local.weekday() not in hours.days:
        return False
    start, end = hours.reply if is_reply else hours.first
    start, end = max(start, LEGAL_EARLIEST), min(end, LEGAL_LATEST)
    return start <= local.time().replace(tzinfo=None) < end


class UAEPack(CompliancePack):
    country = "AE"

    def __init__(self, rules: Mapping[str, Any] | None = None) -> None:
        self.rules = copy.deepcopy(dict(rules) if rules is not None else UAE_RULES)
        self._tz = ZoneInfo(self.rules["timezone"])

    # ---- hours -------------------------------------------------------------------------------------
    def weekend_allowed(self, channel: str) -> bool:
        """Owner decision 29 Nov 2026: may this channel send on Saturday and Sunday (email only)?"""
        return (channel or "").lower() in {str(c).lower() for c in self.rules.get("weekend_channels") or []}

    def allowed_now(
        self, dt_utc: datetime, *, is_reply: bool = False, channel: str = "", hours: Hours | None = None
    ) -> bool:
        """``hours``: the campaign's days and hours for this channel (``services.campaign_limits``), which
        replace the pack's; always held inside the legal floor (08:00-21:00 Dubai). None = the pack's."""
        if dt_utc is None or dt_utc.tzinfo is None:
            return False
        from paralax.orchestrator import sandbox

        if (
            sandbox.DEMO_ANYTIME
        ):  # demo runner on a held database only: every message goes to the owner's phone
            return True
        local = dt_utc.astimezone(self._tz)
        if hours is not None:
            return _inside(hours, local, is_reply=is_reply)
        ah = (self.rules.get("reply_hours") if is_reply else None) or self.rules["allowed_hours"]
        days = set(ah["weekdays"])
        if self.weekend_allowed(channel):
            days |= {5, 6}
        if local.weekday() not in days:
            return False
        return _hhmm(ah["start"]) <= local.time().replace(tzinfo=None) < _hhmm(ah["end"])

    def send_allowed_now(
        self, dt_utc: datetime, *, is_reply: bool = False, channel: str = "", hours: Hours | None = None
    ) -> bool:
        """What the send gate enforces: ``allowed_now`` plus the Friday rule for first messages and
        follow-ups (before ``friday_end`` only; the campaign's own Friday end when ``hours`` is given).
        Replies keep the reply window."""
        if not self.allowed_now(dt_utc, is_reply=is_reply, channel=channel, hours=hours):
            return False
        from paralax.orchestrator import sandbox

        if hours is not None:
            friday_end = hours.friday_end
        else:
            friday_end = _hhmm(self.rules["friday_end"]) if self.rules.get("friday_end") else None
        if is_reply or friday_end is None or sandbox.DEMO_ANYTIME:
            return True
        local = dt_utc.astimezone(self._tz)
        return not (local.weekday() == 4 and local.time().replace(tzinfo=None) >= friday_end)

    # ---- opt-out -----------------------------------------------------------------------------------
    def opt_out_line(self, language: str) -> str:
        lines = self.rules["opt_out"]["lines"]
        return lines["ar"] if (language or "").lower().startswith("ar") else lines["en"]

    def opt_out_required(self) -> bool:
        return bool(self.rules["opt_out"]["required"])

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

        # allowed hours: the campaign's days and hours for this channel when the context carries them (the
        # send gates always do; unset = the pack's own), else the pack's
        is_reply = bool(getattr(ctx, "is_reply", False))
        camp_limits = getattr(ctx, "campaign_limits", None)
        hours = camp_limits.hours.get(channel) if camp_limits is not None else None
        own_hours = self._send_only_hours(ctx, channel, is_reply)
        if own_hours is None:
            if not self.send_allowed_now(ctx.now, is_reply=is_reply, channel=channel, hours=hours):
                out.append("compliance:outside_allowed_hours")
        elif not own_hours:
            out.append("compliance:outside_allowed_hours")

        # sender identification
        sid = self.rules["sender_identification"]
        is_note = channel == "linkedin" and (ctx.linkedin_kind or "").lower() == "connection_note"
        if sid["required"] and not (is_note and sid.get("connection_note_exempt")):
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

    @staticmethod
    def _send_only_hours(ctx: OutboundContext, channel: str, is_reply: bool) -> bool | None:
        """Owner, 10 Dec 2026 (D2): a send-only campaign's LinkedIn requests follow ITS days and hours (inside
        08:00-21:00 Dubai, weekends allowed if chosen; Friday before 11:30; never 1 January). None = not a
        send-only LinkedIn send: the pack's own hours apply. A send-only campaign that sets LinkedIn hours in
        its limits (12 Dec 2026) follows those instead, like any campaign (also None here)."""
        from paralax.domain.send_only import allowed_at, is_send_only, settings_of
        from paralax.services.campaign_limits import campaign_sets

        campaign = getattr(ctx, "campaign", None)
        if channel != "linkedin" or is_reply or not is_send_only(campaign):
            return None
        if getattr(ctx, "campaign_limits", None) is not None and campaign_sets(campaign, "hours.linkedin"):
            return None
        from paralax.orchestrator import sandbox

        if sandbox.DEMO_ANYTIME:
            return True
        return allowed_at(settings_of(campaign), ctx.now)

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
            if r["first_touch_text_only"] and ctx.attachments and not owner_videos_only(ctx.attachments):
                out.append("compliance:whatsapp_first_touch_not_text_only")
        if r["no_broadcast"] and (len(ctx.recipients) > 1 or getattr(ctx, "is_group", False)):
            out.append("compliance:whatsapp_broadcast")
        limit = ctx.policies.get("whatsapp.max_unanswered", r["max_unanswered"])
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            limit = r["max_unanswered"]
        # the campaign's own value (owner-set, 12 Dec 2026) wins over the policy, but only when it is set
        from paralax.services.campaign_limits import campaign_sets

        camp_limits = getattr(ctx, "campaign_limits", None)
        campaign = getattr(ctx, "campaign", None)
        if camp_limits is not None and campaign_sets(campaign, "whatsapp_max_unanswered"):
            limit = camp_limits.whatsapp_max_unanswered
        last_in = ctx.last_inbound_at
        unanswered = [m for m in prior if last_in is None or (m.sent_at is not None and m.sent_at > last_in)]
        if len(unanswered) >= limit:
            out.append("compliance:whatsapp_max_unanswered")
        sa = ctx.sending_account
        if r["no_personal_line"] and sa is not None and (sa.config or {}).get("personal_line"):
            out.append("compliance:whatsapp_personal_line")
        out += self._recipient_cap(ctx)
        return out

    # statuses of an outbound message that may have reached the recipient
    _REACHED = ("sending", "sent", "delivered", "bounced")

    def _recipient_cap(self, ctx: OutboundContext) -> list[str]:
        """Owner decision 10 Nov 2026: at most N WhatsApp messages a (Dubai) day and M a rolling week to the
        same number, counting first messages and follow-ups from ANY lead/campaign/account. A reply to someone
        who wrote to us is neither counted nor capped. Fail closed: no recipient known -> nothing to count
        (the target gate blocks that). N and M are the sending campaign's (owner-set, 12 Dec 2026) when the
        context carries its limits; the count stays over every campaign and account."""
        camp_limits = getattr(ctx, "campaign_limits", None)
        if camp_limits is not None:
            cap = {
                "per_day": camp_limits.whatsapp_per_person_day,
                "per_rolling_week": camp_limits.whatsapp_per_person_week,
            }
        else:
            cap = self.rules.get("whatsapp_recipient_cap") or {}
        if not cap or bool(getattr(ctx, "is_reply", False)):
            return []
        msg, cp = ctx.message, ctx.contact_point
        number = (getattr(cp, "value_normalized", "") or "").strip()
        sent_times: list[datetime] = []
        session = getattr(ctx, "session", None)
        if session is not None and number:
            from sqlalchemy import select

            from paralax.db.models import ContactPoint, Message

            rows = session.scalars(
                select(Message)
                .join(ContactPoint, ContactPoint.id == Message.contact_point_id)
                .where(
                    ContactPoint.value_normalized == number,
                    ContactPoint.channel == "whatsapp",
                    Message.channel == "whatsapp",
                    Message.direction == "out",
                    Message.status.in_(self._REACHED),
                    Message.id != getattr(msg, "id", None),
                    Message.sent_at.isnot(None),
                )
            )
            sent_times = [m.sent_at for m in rows if not (m.gate_results or {}).get("is_reply")]
        else:  # no session (pure checks): this lead's own history
            sent_times = [
                m.sent_at
                for m in ctx.prior_outbound_to_lead
                if (m.channel or "") == "whatsapp"
                and m.sent_at is not None
                and not (getattr(m, "gate_results", None) or {}).get("is_reply")
            ]
        now = ctx.now
        if now is None or now.tzinfo is None:
            return []
        stamps = [t if t.tzinfo is not None else t.replace(tzinfo=now.tzinfo) for t in sent_times]
        today = now.astimezone(self._tz).date()
        out: list[str] = []
        per_day = cap.get("per_day")
        if (
            isinstance(per_day, int)
            and sum(1 for t in stamps if t.astimezone(self._tz).date() == today) >= per_day
        ):
            out.append("compliance:whatsapp_recipient_daily_cap")
        per_week = cap.get("per_rolling_week")
        week_ago = now - timedelta(days=7)
        if isinstance(per_week, int) and sum(1 for t in stamps if week_ago < t <= now) >= per_week:
            out.append("compliance:whatsapp_recipient_weekly_cap")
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
            if not getattr(ctx, "is_reply", False):
                prior = [
                    m
                    for m in ctx.prior_outbound_to_lead
                    if (m.channel or "") == "linkedin"
                    and (getattr(m, "linkedin_kind", "") or "") != "connection_note"
                ]
                last_in = ctx.last_inbound_at
                unanswered = [
                    m for m in prior if last_in is None or (m.sent_at is not None and m.sent_at > last_in)
                ]
                camp_limits = getattr(ctx, "campaign_limits", None)
                most = (
                    camp_limits.linkedin_max_unanswered
                    if camp_limits is not None
                    else int(r.get("max_unanswered_messages", 1))
                )
                if len(unanswered) >= most:
                    out.append("compliance:linkedin_max_unanswered")
        elif kind == "inmail":
            pass  # Sales Navigator InMail reaches non-connections; who and how many: the health gate
        else:
            out.append(f"compliance:linkedin_unknown_kind:{kind or 'none'}")
        return out

    def _invite_limits(self, ctx: OutboundContext) -> list[str]:
        """The lower of the owner's caps and LinkedIn's own figures. The owner's caps are the sending
        account's (owner-set, 12 Dec 2026; the same values ``linkedin_budget.invites_left`` plans with) when
        the context carries them, else the pack's."""
        out: list[str] = []
        r = self.rules["linkedin"]
        acc_limits = getattr(ctx, "account_limits", None)
        if acc_limits is not None:
            per_day, per_week = acc_limits.invites_per_day, acc_limits.invites_per_week
            pending_max = acc_limits.pending_max
        else:
            per_day, per_week = r.get("owner_invites_per_day"), r.get("owner_invites_per_week")
            pending_max = r.get("owner_pending_invites_max")
        limits = getattr(ctx.sending_account, "platform_limit", None) or {}
        remaining = limits.get("remaining_invites")
        if remaining is not None and remaining <= 0:
            out.append("compliance:linkedin_invite_limit")
        for keys, owner_cap, count in (
            (("daily_invites", "invites_per_day"), per_day, ctx.linkedin_invites_today),
            (("weekly_invites", "invites_per_week"), per_week, ctx.linkedin_invites_week),
        ):
            caps = [c for c in (*(limits.get(k) for k in keys), owner_cap) if isinstance(c, int | float)]
            cap = min(caps) if caps else None
            if cap is None:
                continue
            if count is None:
                out.append("compliance:linkedin_invite_count_unknown")
            elif count >= cap:
                out.append("compliance:linkedin_invite_limit")
        pending = getattr(ctx, "linkedin_pending_invites", None)
        if pending is not None and isinstance(pending_max, int) and pending >= pending_max:
            out.append("compliance:linkedin_too_many_pending_invites")
        return sorted(set(out), key=out.index)
