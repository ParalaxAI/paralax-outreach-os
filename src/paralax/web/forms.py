"""Form checking for the campaign and brief forms: one plain-English message per field, saying what to fix.

These checks are about filling the form in correctly. The brief's business checks (Agent 1: a problem, an
offer, a dated goal) still run in ``services.campaigns.submit_brief`` after this, and the send gates are
untouched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from paralax.domain import countries

DEFAULT_COMPANY = "Paralax AI"
GOAL_NUMBERS = (5, 10, 15, 20, 25, 30, 50, 100)
GOAL_METRICS = (
    "Meetings booked",
    "Positive replies",
    "Qualified conversations",
    "Demos/calls held",
    "Proposals sent",
    "Signed clients",
)
CUSTOM = "custom"
CHANNELS = (("email", "Email"), ("whatsapp", "WhatsApp"), ("linkedin", "LinkedIn"))
LANGUAGES = (("en", "English"), ("ar", "Arabic"))
DEFAULT_CHANNELS = ("email",)
DEFAULT_LANGUAGES = ("en",)
MAX_GOAL = 100_000
RESEARCH_GUIDANCE_MAX = 1500  # same limit as services.campaigns.RESEARCH_GUIDANCE_MAX
GOOD_TARGET_MAX = 1000  # same limit as services.ranking_criteria.GOOD_TARGET_MAX
# "Emails a week" (owner, 29 Nov 2026): asked only when Email is ticked; sets the campaign's daily emails
EMAILS_PER_WEEK_MAX = 5000


@dataclass
class FormResult:
    values: dict[str, Any] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _get(form: Any, name: str) -> str:
    return str(form.get(name, "") or "").strip()


def _getlist(form: Any, name: str) -> list[str]:
    if hasattr(form, "getlist"):
        return [str(v).strip() for v in form.getlist(name) if str(v).strip()]
    v = form.get(name)
    if isinstance(v, list | tuple):
        return [str(x).strip() for x in v if str(x).strip()]
    return [v.strip()] if isinstance(v, str) and v.strip() else []


# ----------------------------------------------------------------------------------------------- campaign


def check_campaign(form: Any) -> FormResult:
    r = FormResult()
    name = _get(form, "name")
    if not name:
        r.errors["name"] = 'Give the campaign a name, for example "Dubai used-car dealers, December".'
    elif len(name) > 200:
        r.errors["name"] = "Keep the name under 200 characters."
    r.values["name"] = name

    codes: list[str] = []
    raw_values = _getlist(form, "countries")
    if not raw_values:  # older form / API callers: "AE, SA"
        raw_values = [x for x in _get(form, "target_countries").replace(";", ",").split(",") if x.strip()]
    for raw in raw_values:
        code = countries.to_iso(raw)
        if code is None:
            r.errors["countries"] = f'We don\'t recognise "{raw}". Pick the country from the list.'
            break
        if code not in codes:
            codes.append(code)
    if not codes and "countries" not in r.errors:
        r.errors["countries"] = "Choose at least one country, for example United Arab Emirates."
    r.values["countries"] = codes

    tz = _get(form, "timezone") or countries.default_timezone(codes)
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        r.errors["timezone"] = "Choose a time zone from the list."
    r.values["timezone"] = tz
    # owner, 10 Dec 2026: "full" (research first, the default) or "send_only" (just send LinkedIn requests)
    kind = _get(form, "kind") or "full"
    if kind not in ("full", "send_only"):
        r.errors["kind"] = "Choose what kind of campaign this is."
        kind = "full"
    r.values["kind"] = kind
    return r


# ----------------------------------------------------------------------------------------------- brief


def default_signature(sender_name: str, company: str) -> str:
    name = sender_name.strip()
    return f"{name}, {company.strip() or DEFAULT_COMPANY}" if name else ""


def check_brief(form: Any, *, today: date) -> FormResult:
    r = FormResult()
    v = r.values

    v["direction"] = _get(form, "direction")
    if not v["direction"]:
        r.errors["direction"] = "Describe the problem we solve for these companies, in a sentence or two."
    v["offer"] = _get(form, "offer")
    if not v["offer"]:
        r.errors["offer"] = "Describe what we offer, in a sentence or two."
    v["offer_price_hint"] = _get(form, "offer_price_hint")
    v["geography"] = _get(form, "geography")

    # sender
    v["sender_name"] = _get(form, "sender_name")
    if not v["sender_name"]:
        r.errors["sender_name"] = "Add the sender's name. Every message is signed with it."
    elif len(v["sender_name"]) > 120:
        r.errors["sender_name"] = "Keep the sender's name under 120 characters."
    v["sender_company"] = _get(form, "sender_company") or DEFAULT_COMPANY
    sig = str(form.get("sender_signature", "") or "").strip()
    v["sender_signature"] = sig or default_signature(v["sender_name"], v["sender_company"])
    if v["sender_signature"]:
        from paralax.services.campaigns import _clean_signature

        try:
            _clean_signature(v["sender_signature"])
        except ValueError:
            r.errors["sender_signature"] = (
                "Remove the link, website or email address from the signature. "
                "First messages never carry links."
            )

    # goal number
    choice = _get(form, "goal_number_choice") or _get(form, "goal_number")
    raw_num = _get(form, "goal_number_custom") if choice == CUSTOM else choice
    v["goal_number_choice"], v["goal_number_custom"] = choice, _get(form, "goal_number_custom")
    num: int | None = None
    if not raw_num:
        r.errors["goal_number"] = "Pick a goal number, or choose Custom and type one."
    else:
        try:
            num = int(raw_num.replace(",", ""))
        except ValueError:
            num = None
        if num is None or num <= 0 or num > MAX_GOAL:
            r.errors["goal_number"] = "Enter the goal as a whole number above zero, for example 10."
            num = None
    v["goal_number"] = num

    # goal metric
    mchoice = _get(form, "goal_metric_choice") or _get(form, "goal_metric")
    metric = _get(form, "goal_metric_custom") if mchoice == CUSTOM else mchoice
    v["goal_metric_choice"], v["goal_metric_custom"] = mchoice, _get(form, "goal_metric_custom")
    if not metric:
        r.errors["goal_metric"] = "Pick what the goal counts, or choose Custom and type it."
    elif len(metric) > 120:
        r.errors["goal_metric"] = "Keep the goal description under 120 characters."
    v["goal_metric"] = metric

    # goal date
    raw_date = _get(form, "goal_date")
    v["goal_date"] = raw_date
    if not raw_date:
        r.errors["goal_date"] = "Pick the date you want to reach the goal by."
    else:
        try:
            d = date.fromisoformat(raw_date)
        except ValueError:
            r.errors["goal_date"] = "Pick the date from the calendar."
        else:
            if d <= today:
                r.errors["goal_date"] = "Pick a date in the future for the goal."

    # channels and languages
    chans = [c for c in _getlist(form, "channels") if c in dict(CHANNELS)]
    v["channels"] = chans
    if not chans:
        r.errors["channels"] = "Tick at least one channel. Without one, nothing can be sent."
    # "Emails a week" (owner, 29 Nov 2026): asked only when Email is ticked; it sets how many emails the
    # campaign sends a day (weekly / 7: email also goes out at the weekend).
    # The dashboard always posts the field (a blank box is an error); a form without it (older clients,
    # scripts) sets no weekly number, so nothing caps the campaign's email.
    raw_epw = _get(form, "emails_per_week")
    v["emails_per_week"] = raw_epw
    if "email" in chans and "emails_per_week" in form:
        try:
            epw = int(raw_epw.replace(",", ""))
        except ValueError:
            epw = 0
        if not raw_epw:
            r.errors["emails_per_week"] = (
                "Enter how many emails a week this campaign should send, for example 200."
            )
        elif not 1 <= epw <= EMAILS_PER_WEEK_MAX:
            r.errors["emails_per_week"] = (
                f"Enter a whole number between 1 and {EMAILS_PER_WEEK_MAX}, for example 200."
            )
        else:
            v["emails_per_week"] = epw
    else:
        v["emails_per_week"] = ""
    langs = [x for x in _getlist(form, "languages") if x in dict(LANGUAGES)]
    v["languages"] = langs
    if not langs:
        r.errors["languages"] = "Tick at least one language."

    budget = _get(form, "budget")
    v["budget"] = budget
    if budget:
        try:
            if float(budget.replace(",", "")) < 0:
                raise ValueError
        except ValueError:
            r.errors["budget"] = (
                "Enter the budget as a number in US dollars, for example 500, or leave it empty."
            )
    v["do_not_target"] = str(form.get("do_not_target", "") or "")

    # "What makes a good target?" (owner, 21 Nov 2026): optional; the Qualifier starts its ranking criteria
    # from these words and never drops them (QL-039).
    good = str(form.get("good_target", "") or "").strip()
    v["good_target"] = good
    if len(good) > GOOD_TARGET_MAX:
        r.errors["good_target"] = (
            f"Keep this under {GOOD_TARGET_MAX} characters (now {len(good)}). One line per point works best."
        )

    # "How should we research?" (owner decision M1): optional; the Research Planner follows it, and explains
    # (rule, reason, closest allowed alternative) any part that would break a locked rule.
    guidance = str(form.get("research_guidance", "") or "").strip()
    v["research_guidance"] = guidance
    if len(guidance) > RESEARCH_GUIDANCE_MAX:
        r.errors["research_guidance"] = (
            f"Keep the research instructions under {RESEARCH_GUIDANCE_MAX} characters "
            f"(now {len(guidance)}). Say what to look at and what to avoid; the plan fills in the rest."
        )
    return r
