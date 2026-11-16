"""Read-only: how is each WhatsApp number doing on the signals that get a number throttled or banned?

WhatsApp does not tell you a number is in trouble before it acts. The Channel Operator rests a number
after a block or a report, throttles it when too few first messages get a reply or too many stay
unanswered, and rests it on a warning. This lays those same measurements out with their thresholds, so
the risk is visible before the number is throttled, not after: blocks and reports in the last 7 days,
the reply rate and the share left unanswered over the recent first touches, and any warnings in the last
30 days.

Outgoing messages carry no opt-out line (owner decision 16 Nov 2026). Someone who does not want a message
can then only reply or block / report, so blocks and reports deserve the closest watch. It changes
nothing."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.db.models import SendingAccount


def _state(value: float, limit: float, *, higher_is_worse: bool, enough: bool = True) -> str:
    if not enough:
        return "measuring"
    bad = value >= limit if higher_is_worse else value < limit
    return "trigger" if bad else "ok"


def number_health(session: Session, *, clock: Clock | None = None) -> list[dict[str, Any]]:
    from paralax.compliance.base import get_pack
    from paralax.orchestrator import account_health as ah
    from paralax.orchestrator.warmup import warmup_stage

    now: datetime = (clock or SystemClock()).now()
    pack = get_pack("AE")
    no_opt_out = pack is not None and not pack.opt_out_required()
    out: list[dict[str, Any]] = []
    for a in session.scalars(select(SendingAccount).where(SendingAccount.channel == "whatsapp")):
        stage = warmup_stage(session, a, now)
        br = ah._signals(session, [a.id], ("block", "report"), now - timedelta(days=7))  # noqa: SLF001
        warn = ah._signals(session, [a.id], ("warning", "restriction"), now - timedelta(days=30))  # noqa: SLF001
        q = ah.whatsapp_quality(session, a)
        limit_br = int(ah.setting("whatsapp.rest.blocks_reports_7d_for_long_rest"))
        min_rate = float(ah.setting("whatsapp.throttle.first_touch_reply_rate_min"))
        max_unanswered = float(ah.setting("whatsapp.throttle.unanswered_two_share_max"))
        enough = q["first_touches"] >= q["sample"]
        rate = q["replied"] / q["first_touches"] if q["first_touches"] else 0.0
        share = q["unanswered_two"] / q["first_touches"] if q["first_touches"] else 0.0
        signals = {
            "blocks_and_reports_7d": {
                "value": len(br),
                "limit": limit_br,
                "state": "trigger" if len(br) >= limit_br else ("watch" if br else "ok"),
                "meaning": f"{limit_br} in 7 days rests the number for a week; any one rests it for 2 days",
            },
            "warnings_30d": {
                "value": len(warn),
                "state": "trigger" if warn else "ok",
                "meaning": "a warning or restriction from WhatsApp rests the number for 3 days",
            },
            "first_touch_reply_rate": {
                "value": round(rate, 3),
                "limit": min_rate,
                "state": _state(rate, min_rate, higher_is_worse=False, enough=enough),
                "measured": f"{q['first_touches']} of {q['sample']} first messages",
                "meaning": f"below {min_rate:.0%} throttles the number",
            },
            "left_unanswered_share": {
                "value": round(share, 3),
                "limit": max_unanswered,
                "state": _state(share, max_unanswered, higher_is_worse=True, enough=enough),
                "measured": f"{q['unanswered_two']} of {q['first_touches']} got two messages and no reply",
                "meaning": f"above {max_unanswered:.0%} throttles the number",
            },
        }
        worst = [k for k, v in signals.items() if v["state"] == "trigger"]
        out.append(
            {
                "account_id": a.id,
                "number": (getattr(a, "display_name", "") or "").strip()
                or f"number ending {(a.address or '')[-4:]}",
                "status": a.status,
                "rested_until": a.rested_until.isoformat() if a.rested_until else None,
                "daily_volume": int(a.current_daily_volume),
                "warmup": stage.stage,
                "signals": signals,
                "needs_attention": worst,
                "note": (
                    "No opt-out line on outgoing messages: a recipient who does not want one can only reply "
                    "or block / report, so watch blocks and reports."
                    if no_opt_out
                    else ""
                ),
            }
        )
    return out
