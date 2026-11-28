"""Google review metrics (PR-034 to PR-038) with the playbook's minimum sample sizes.

- ``normalise`` maps adapter ``Review`` objects, Apify, Outscraper and Places API reviews onto one row.
- ``review_metrics`` computes counts, owner response rate / median delay, negative-review responses, the
  recent window and the rating trend. Below a minimum n a rate becomes "x of n" (share None, not rankable);
  a median below its minimum is not produced at all.
- ``extract_themes`` codes complaint themes against the industry codebook with the LLM under explicit
  rules, validated (known review ids, codebook themes, verbatim quotes <= 15 words); when the LLM is
  unavailable or returns nothing valid, deterministic keyword rules code them instead.
- ``integrity_flags`` computes burst / single-review / duplicate-text flags: INTERNAL ONLY (PR-038).
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any, Literal

from pydantic import BaseModel, Field

from paralax.agents.proxy_researcher.conduct import redact_names

CODEBOOK_FOR_INDUSTRY = {"jewellery_accounting": "jewellery_retail", "jewellery": "jewellery_retail"}
THEME_PLAIN = {
    "slow_or_no_response": "slow or no response",
    "pricing_or_hidden_fees": "pricing or hidden fees",
    "car_condition": "car condition",
    "paperwork_or_transfer": "paperwork or transfer",
    "staff_attitude": "staff attitude",
    "after_sales": "after-sales",
    "finance_process": "the finance process",
    "waiting_time": "waiting time",
    "booking_difficulty": "difficulty booking",
    "reception_responsiveness": "reception responsiveness",
    "doctor_care": "doctor care",
    "billing_or_insurance": "billing or insurance",
    "cleanliness": "cleanliness",
    "listing_accuracy": "listing accuracy",
    "fees_or_commission": "fees or commission",
    "agent_professionalism": "agent professionalism",
    "paperwork_or_ejari": "paperwork or Ejari",
    "after_handover": "after handover",
    "product_quality": "product quality",
    "pricing": "pricing",
    "refund_or_exchange": "refunds or exchanges",
    "invoice_or_receipt": "invoices or receipts",
    "delivery": "delivery",
}


# --------------------------------------------------------------------------------------------- rows


@dataclass
class ReviewRow:
    review_id: str
    published_at: datetime
    stars: int
    text: str = ""
    owner_text: str | None = None
    owner_at: datetime | None = None
    reviewer_reviews: int | None = None
    source: str = ""

    @property
    def answered(self) -> bool:
        return bool((self.owner_text or "").strip())


def _dt(v: Any) -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, int | float):
        return datetime.fromtimestamp(float(v), tz=UTC)
    s = str(v).strip().replace("Z", "+00:00")
    if re.fullmatch(r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}", s):  # Outscraper "MM/DD/YYYY HH:MM:SS"
        d = datetime.strptime(s, "%m/%d/%Y %H:%M:%S")
        return d.replace(tzinfo=UTC)
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _get(obj: Any, *names: str) -> Any:
    for n in names:
        v = obj.get(n) if isinstance(obj, Mapping) else getattr(obj, n, None)
        if v is not None:
            return v
    return None


def normalise(item: Any, *, source: str = "") -> ReviewRow | None:
    """One review from any supported shape, or None when it lacks an id, date or rating."""
    text = _get(item, "text", "review_text", "originalText")
    if isinstance(text, Mapping):  # Places API (New): {"text": ..., "languageCode": ...}
        text = text.get("text")
    rid = _get(item, "review_id", "reviewId", "id", "name")
    published = _dt(_get(item, "published_at", "publishedAtDate", "review_datetime_utc", "publishTime"))
    stars = _get(item, "rating", "stars", "review_rating")
    if rid is None or published is None or stars is None:
        return None
    owner = _get(item, "owner_response_text", "responseFromOwnerText", "owner_answer")
    owner_at = _dt(
        _get(item, "owner_response_at", "responseFromOwnerDate", "owner_answer_timestamp_datetime_utc")
    )
    reviewer = _get(item, "reviewer_reviews", "reviewerNumberOfReviews", "author_reviews_count")
    return ReviewRow(
        review_id=str(rid),
        published_at=published,
        stars=int(round(float(stars))),
        text=str(text or ""),
        owner_text=str(owner) if owner else None,
        owner_at=owner_at,
        reviewer_reviews=int(reviewer) if reviewer is not None else None,
        source=source,
    )


def normalise_all(items: Iterable[Any], *, source: str = "") -> list[ReviewRow]:
    seen: dict[str, ReviewRow] = {}
    for it in items or []:
        r = normalise(it, source=source)
        if r is not None:
            seen.setdefault(r.review_id, r)
    return sorted(seen.values(), key=lambda r: r.published_at, reverse=True)


def months_before(d: datetime, months: int) -> datetime:
    y, m = d.year, d.month - months
    while m <= 0:
        m += 12
        y -= 1
    day = min(
        d.day,
        [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][
            m - 1
        ],
    )
    return d.replace(year=y, month=m, day=day)


@dataclass
class Window:
    start: datetime
    end: datetime

    def contains(self, t: datetime) -> bool:
        return self.start <= t <= self.end

    @property
    def label(self) -> str:
        return f"{self.start.date().isoformat()}..{self.end.date().isoformat()}"

    @property
    def days(self) -> float:
        return max(1.0, (self.end - self.start).total_seconds() / 86400)


def parse_window(text: str | None) -> Window | None:
    if not text or ".." not in str(text):
        return None
    a, b = str(text).split("..", 1)
    start = _dt(a.strip())
    end = _dt(b.strip())
    if start is None or end is None:
        return None
    if len(b.strip()) == 10:  # a date: include the whole end day
        end = end + timedelta(days=1) - timedelta(seconds=1)
    return Window(start, end)


# --------------------------------------------------------------------------------------------- metrics


@dataclass
class Metric:
    metric: str
    value: Any
    unit: str
    n: int
    value_num: float | None = None
    display: str = ""
    rate: float | None = None
    share_percent: float | None = None
    rankable: bool = False
    precision: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    window: str = ""


def pct(x: float, n: int) -> int:
    return int(math.floor(100.0 * x / n + 0.5)) if n else 0


def _count_metric(
    metric_rate: str, metric_count: str, x: int, n: int, min_n: int, *, rank_min: int, window: str
) -> Metric:
    if n >= min_n:
        p = pct(x, n)
        return Metric(
            metric=metric_rate,
            value=p,
            value_num=float(p),
            unit="percent",
            n=n,
            rate=float(p),
            display=f"{p}% ({x} of {n})",
            rankable=n >= rank_min,
            extra={"answered": x},
            window=window,
        )
    return Metric(
        metric=metric_count,
        value=f"{x} of {n}",
        value_num=float(x),
        unit="count",
        n=n,
        rate=None,
        display=f"{x} of {n}",
        rankable=False,
        extra={"answered": x, "of": n},
        window=window,
    )


def response_rate(rows: Sequence[ReviewRow], cfg: Mapping[str, Any], window: str) -> Metric:
    n = len(rows)
    x = sum(1 for r in rows if r.answered)
    return _count_metric(
        "owner_response_rate",
        "owner_response",
        x,
        n,
        int(cfg.get("min_reviews_for_rate", 20)),
        rank_min=int(cfg.get("min_reviews_to_rank", 20)),
        window=window,
    )


def review_metrics(
    rows: Sequence[ReviewRow],
    *,
    window: Window,
    recent: Window,
    cfg: Mapping[str, Any],
    exclude_ids: Iterable[str] = (),
) -> tuple[list[Metric], list[str]]:
    """(metrics, notes). ``notes`` say which metrics were withheld for sample size (PR-035)."""
    excluded = set(exclude_ids)
    in_win = [r for r in rows if window.contains(r.published_at) and r.review_id not in excluded]
    notes: list[str] = []
    out: list[Metric] = []
    n = len(in_win)
    wl = window.label
    out.append(Metric("reviews_in_window", n, "count", n, value_num=float(n), display=str(n), window=wl))
    if n == 0:
        notes.append("no reviews in the window")
        return out, notes
    out.append(response_rate(in_win, cfg, wl))

    answered = [r for r in in_win if r.answered and r.owner_at is not None]
    min_resp = int(cfg.get("min_responses_for_response_time", 10))
    if len(answered) >= min_resp:
        days = [max(0, (r.owner_at - r.published_at).days) for r in answered]  # type: ignore[operator]
        med = statistics.median(days)
        med_int = int(math.floor(med + 0.5))
        out.append(
            Metric(
                "owner_response_days_median",
                med_int,
                "days",
                len(answered),
                value_num=float(med_int),
                display=f"{med_int} days",
                precision="day",
                rankable=len(answered) >= min_resp and n >= int(cfg.get("min_reviews_to_rank", 20)),
                extra={"n_responses": len(answered)},
                window=wl,
            )
        )
    else:
        notes.append(
            f"median owner response time withheld: {len(answered)} owner responses < {min_resp} (PR-035)"
        )

    neg_max = int(cfg.get("negative_star_max", 2))
    neg = [r for r in in_win if r.stars <= neg_max]
    if neg:
        m = _count_metric(
            "negative_response_rate",
            "negative_response",
            sum(1 for r in neg if r.answered),
            len(neg),
            int(cfg.get("min_reviews_for_rate", 20)),
            rank_min=10**9,
            window=wl,
        )
        m.extra["stars_max"] = neg_max
        out.append(m)

    rec = [r for r in in_win if recent.contains(r.published_at)]
    if rec:
        m = _count_metric(
            "recent_owner_response_rate",
            "recent_owner_response",
            sum(1 for r in rec if r.answered),
            len(rec),
            int(cfg.get("min_reviews_for_rate", 20)),
            rank_min=10**9,
            window=recent.label,
        )
        out.append(m)

    min_trend = int(cfg.get("min_reviews_for_trend", 10))
    older = [r for r in in_win if not recent.contains(r.published_at)]
    if len(rec) >= min_trend and len(older) >= min_trend:
        a = sum(r.stars for r in rec) / len(rec)
        b = sum(r.stars for r in older) / len(older)
        delta = round(a - b, 2)
        out.append(
            Metric(
                "rating_trend",
                delta,
                "stars",
                len(in_win),
                value_num=float(delta),
                display=f"{a:.1f} stars recent (n = {len(rec)}) vs {b:.1f} before (n = {len(older)})",
                extra={
                    "recent_mean": round(a, 2),
                    "recent_n": len(rec),
                    "before_mean": round(b, 2),
                    "before_n": len(older),
                },
                window=wl,
            )
        )
    else:
        notes.append(
            f"rating trend withheld: {len(rec)} recent / {len(older)} earlier reviews, need {min_trend} each"
        )
    return out, notes


# --------------------------------------------------------------------------------------------- themes

_NEG_CUE = re.compile(
    r"\b(no|not|never|nobody|slow|late|hidden|wrong|rude|issues?|problems?|took|waited|bad|poor|worst|"
    r"chase|forever|changed|extra|didn'?t|couldn'?t|won'?t)\b",
    re.I,
)
_SLOW = (
    r"no (?:reply|response|answer)|nobody (?:answered|replied|responded|called|got back)|no one (?:answered|"
    r"replied)|never (?:replied|answered|responded|called back|got back)|slow (?:to "
    r")?(?:reply|replies|respond|"
    r"response)|took .{0,20}(?:days?|hours?|weeks?).{0,20}(?:reply|respond|answer|get back)|waited .{0,30}"
    r"(?:reply|response|answer)|\bchase|forever to (?:reply|respond|answer)|call(?:ed)? (?:me )?back|didn'?t "
    r"(?:reply|respond|answer)|unanswered"
)
THEME_RULES: dict[str, dict[str, str]] = {
    "used_car_dealers": {
        "slow_or_no_response": _SLOW,
        "pricing_or_hidden_fees": r"hidden (?:fee|charge|cost)s?|extra (?:\w+ )?(?:fee|charge|cost)s?"
        r"|admin (?:fee|charge)s?|price (?:was |is )?(?:higher|different)|price changed|overpriced|\bfees\b",
        "car_condition": r"\bcondition\b|issues? after|problems? (?:with|after)|\bbroke|faulty|mechanical"
        r"|engine|accident|scratch|\bdent",
        "paperwork_or_transfer": r"paperwork|transfer|registration|documents?|mulkiya|\brta\b|ownership",
        "staff_attitude": r"\b(?:staff|team|rude|friendly|polite|helpful|attitude|unprofessional)\b",
        "after_sales": r"after[- ]sales|warranty|service (?:centre|center|department)",
        "finance_process": r"financ|\bloan\b|\bbank\b|instal+ment|down ?payment",
    },
    "clinics": {
        "waiting_time": r"wait(?:ed|ing)? .{0,20}(?:hour|minute|long)|long wait|waiting (?:time|room)"
        r"|kept waiting|\bdelay",
        "booking_difficulty": r"(?:book|appointment|slot).{0,30}"
        r"(?:hard|difficult|impossible|couldn'?t|weeks?)|couldn'?t (?:get|book) an? appointment|fully booked",
        "reception_responsiveness": r"reception|front desk|nobody (?:answered|picked)|" + _SLOW,
        "doctor_care": r"\b(?:doctor|dr\.?|dentist|physician|treatment)\b",
        "billing_or_insurance": r"\bbill|invoice|insurance|overcharg|charged",
        "cleanliness": r"clean|dirty|hygien",
    },
    "real_estate_brokers": {
        "slow_or_no_response": _SLOW,
        "listing_accuracy": r"\blisting|not as (?:advertised|described)|fake (?:listing|ad)|\bbait\b",
        "fees_or_commission": r"commission|\bfees?\b|\bcharges?\b",
        "agent_professionalism": r"\b(?:agent|broker|professional|rude|pushy|friendly|helpful)\b",
        "paperwork_or_ejari": r"ejari|paperwork|contract|documents?|tenancy",
        "after_handover": r"after (?:moving|handover|move[- ]in)|maintenance|handover",
    },
    "jewellery_retail": {
        "product_quality": r"quality|\bbroke|tarnish|beautiful|lovely (?:ring|piece|necklace)|design|craft",
        "pricing": r"\bprice|expensive|overpriced|\bvalue\b",
        "refund_or_exchange": r"refund|exchange|\breturn(?:ed)?\b|money back",
        "invoice_or_receipt": r"invoice|receipt|\bvat\b|\btax\b",
        "staff_attitude": r"\b(?:staff|rude|friendly|helpful|polite|team)\b",
        "delivery": r"deliver|shipping|courier",
    },
}


class Aspect(BaseModel):
    review_id: str
    theme: str
    polarity: Literal["positive", "negative", "neutral", "conflict"]
    quote: str = ""


class AspectExtraction(BaseModel):
    aspects: list[Aspect] = Field(default_factory=list)
    # The AI's own one-line reason for its coding, shown quoted in the agent trail (owner, 29 Nov 2026).
    why: str = Field(default="", description="one short sentence: what stood out across these reviews")


ASPECT_RULES = """You code Google reviews of one business against a FIXED codebook (aspect-based sentiment).
Rules:
1. Use ONLY these themes: {themes}. Never invent a theme. A review may carry several themes, or none.
2. Polarity per theme: negative (a complaint), positive (praise), neutral (mentioned, no judgement),
   conflict (both). A 1-2 star review's theme is negative unless the text clearly praises it.
3. Code a theme only when the text itself is about it; the star rating alone is not a theme.
4. quote: copy a fragment of the review VERBATIM, at most 15 words. Never include a person's name.
5. Use the review ids exactly as given. Do not judge whether a review is genuine.
Return JSON: {{"aspects": [{{"review_id": ..., "theme": ..., "polarity": ..., "quote": ...}}]}}"""


def codebook_for(
    industry: str | None, themes_cfg: Mapping[str, Any], rows: Sequence[ReviewRow] = ()
) -> tuple[str, list[str]]:
    """The industry's codebook. With no known industry, the codebook whose rules code the most reviews."""
    key = CODEBOOK_FOR_INDUSTRY.get(industry or "", industry or "")
    themes = themes_cfg.get(key)
    if themes:
        return key, [str(t) for t in themes]
    best, best_hits = "used_car_dealers", -1
    for name, rules in THEME_RULES.items():
        hits = sum(1 for r in rows for rx in rules.values() if re.search(rx, r.text or "", re.I))
        if hits > best_hits:
            best, best_hits = name, hits
    return best, [str(t) for t in (themes_cfg.get(best) or list(THEME_RULES[best]))]


def _quote(text: str, max_words: int) -> str:
    words = redact_names(text).split()
    return " ".join(words[:max_words])


def rule_aspects(
    rows: Sequence[ReviewRow], codebook: str, themes: Sequence[str], max_words: int
) -> list[Aspect]:
    rules = THEME_RULES.get(codebook, {})
    out: list[Aspect] = []
    for r in rows:
        text = r.text or ""
        for theme in themes:
            rx = rules.get(theme)
            if not rx or not re.search(rx, text, re.I):
                continue
            if r.stars <= 2:
                pol = "negative"
            elif r.stars >= 4 and not _NEG_CUE.search(text):
                pol = "positive"
            elif _NEG_CUE.search(text):
                pol = "negative"
            else:
                pol = "neutral"
            out.append(
                Aspect(review_id=r.review_id, theme=theme, polarity=pol, quote=_quote(text, max_words))
            )
    return out


def llm_aspects(
    llm: Any, rows: Sequence[ReviewRow], themes: Sequence[str], max_words: int
) -> list[Aspect] | None:
    """None when the LLM is unavailable (the caller falls back to the rules)."""
    if llm is None or not rows:
        return None
    import json

    from paralax.llm.errors import LLMError

    payload = [{"review_id": r.review_id, "stars": r.stars, "text": r.text[:1500]} for r in rows]
    try:
        res = llm.complete_json(
            "proxy_researcher.review_aspects",
            system=ASPECT_RULES.format(themes=", ".join(themes)),
            user=json.dumps({"reviews": payload}, ensure_ascii=False),
            schema=AspectExtraction,
            model_tier="fast",
        )
    except LLMError:
        return None
    by_id = {r.review_id: r for r in rows}
    valid: dict[tuple[str, str, str], Aspect] = {}
    for a in res.aspects:
        r = by_id.get(a.review_id)
        if r is None or a.theme not in themes:
            continue
        quote = a.quote.strip()
        if quote and quote.lower() not in r.text.lower():
            quote = ""  # not verbatim: drop it rather than show an invented quote
        a = Aspect(review_id=a.review_id, theme=a.theme, polarity=a.polarity, quote=_quote(quote, max_words))
        valid.setdefault((a.review_id, a.theme, a.polarity), a)
    return list(valid.values()) if valid else None


@dataclass
class Theme:
    theme: str
    polarity: str
    count: int
    n: int
    share_percent: int | None
    review_ids: list[str]
    quotes: list[str]

    @property
    def value(self) -> str:
        return f"{self.count} of {self.n}"


def extract_themes(
    rows: Sequence[ReviewRow],
    *,
    industry: str | None,
    cfg: Mapping[str, Any],
    themes_cfg: Mapping[str, Any],
    llm: Any = None,
    polarity: str = "negative",
) -> tuple[list[Theme], str]:
    """Complaint themes (negative polarity by default) as "x of n" plus a share only under PR-035.
    Returns (themes, coder) where coder is "llm" or "rules"."""
    codebook, themes = codebook_for(industry, themes_cfg, rows)
    max_words = int(cfg.get("quote_max_words", 15))
    aspects = llm_aspects(llm, rows, themes, max_words)
    coder = "llm"
    if aspects is None:
        aspects, coder = rule_aspects(rows, codebook, themes, max_words), "rules"
    n = len(rows)
    min_share_n = int(cfg.get("min_reviews_for_theme_share", 30))
    min_mentions = int(cfg.get("min_theme_mentions", 5))
    out: list[Theme] = []
    for theme in themes:
        hits = [a for a in aspects if a.theme == theme and a.polarity in (polarity, "conflict")]
        ids = list(dict.fromkeys(a.review_id for a in hits))
        if not ids:
            continue
        share = pct(len(ids), n) if (n >= min_share_n and len(ids) >= min_mentions) else None
        quotes = [a.quote for a in hits if a.quote][:2]
        out.append(Theme(theme, polarity, len(ids), n, share, ids, quotes))
    out.sort(key=lambda t: (-t.count, t.theme))
    return out, coder


# --------------------------------------------------------------------------------------------- integrity


def integrity_flags(rows: Sequence[ReviewRow], window: Window, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """PR-038 (locked: internal only). Returns {flags, flagged_review_ids, details}."""
    fc = dict(cfg.get("fraud_flags") or {})
    in_win = [r for r in rows if window.contains(r.published_at)]
    flags: list[str] = []
    flagged: set[str] = set()
    details: dict[str, Any] = {}
    weekly_mean = len(in_win) / (window.days / 7.0)
    five = sorted((r for r in in_win if r.stars == 5), key=lambda r: r.published_at)
    burst_min = int(fc.get("burst_min_five_star_in_7_days", 8))
    mult = float(fc.get("burst_multiple_of_weekly_mean", 3))
    for i, r in enumerate(five):
        group = [x for x in five[i:] if x.published_at < r.published_at + timedelta(days=7)]
        if len(group) >= burst_min and len(group) > mult * weekly_mean:
            flagged.update(x.review_id for x in group)
    if flagged:
        flags.append("burst")
        details["burst_review_ids"] = sorted(flagged)
    known = [r for r in in_win if r.reviewer_reviews is not None]
    if known:
        share = sum(1 for r in known if r.reviewer_reviews == 1) / len(known)
        details["single_review_share"] = round(share, 2)
        if share >= float(fc.get("single_review_share_flag", 0.5)):
            flags.append("single_review_share")
    sim = float(fc.get("duplicate_text_similarity", 0.9))
    texts = [(r.review_id, " ".join(r.text.lower().split())) for r in in_win if len(r.text.split()) >= 5]
    dups: set[str] = set()
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if SequenceMatcher(None, texts[i][1], texts[j][1]).ratio() >= sim:
                dups.update((texts[i][0], texts[j][0]))
    if dups:
        flags.append("duplicate_text")
        details["duplicate_review_ids"] = sorted(dups)
    return {
        "review_integrity": "flagged" if flags else "clear",
        "flags": flags,
        "flagged_review_ids": sorted(flagged | dups),
        "details": details,
        "internal_only": True,
    }
