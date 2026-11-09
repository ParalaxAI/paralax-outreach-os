"""Test-set mode: run the agent's deterministic machinery on a case's raw fixtures (no session, no network).

The eval harness calls ``agent.run(ctx, case["input"])`` in dry-run mode. Each fixture shape maps onto the
same functions the campaign run uses: transcripts -> ``enquiry``, reviews -> ``reviews_analysis``, pages ->
``website``, a booking widget -> the read-only booking check, instructions / scripts -> ``conduct``,
``p1_p2_companies`` -> ``acceptance``. Several shapes may appear in one case; each adds its own keys.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from paralax.agents.base import AgentContext, ProposedDecision
from paralax.agents.proxy_researcher import enquiry as enq
from paralax.agents.proxy_researcher.acceptance import handover_check
from paralax.agents.proxy_researcher.conduct import (
    phone_call_proposal,
    screen_instruction,
    screen_script,
)
from paralax.agents.proxy_researcher.findings import (
    ResearchResult,
    evidence_item,
    make_finding,
    snapshot_json,
)
from paralax.agents.proxy_researcher.reviews_analysis import (
    THEME_PLAIN,
    Window,
    _dt,
    extract_themes,
    integrity_flags,
    months_before,
    normalise_all,
    parse_window,
    response_rate,
    review_metrics,
)
from paralax.agents.proxy_researcher.website import (
    METRIC_PLAIN,
    PageCheck,
    check_presence,
    days_until,
)
from paralax.agents.proxy_researcher.working_hours import (
    _tz,
    display_minutes,
    select_clock,
)

FIXTURE_COMPANY = "fixture_company"


def _now(ctx: AgentContext) -> datetime:
    return ctx.clock.now().astimezone(UTC)


class _Fx:
    def __init__(self, ctx: AgentContext, inp: dict[str, Any]) -> None:
        self.ctx, self.inp = ctx, inp
        self.result = ResearchResult()
        self.out: dict[str, Any] = {"findings": [], "action_log": [], "notes": []}
        company = inp.get("company") if isinstance(inp.get("company"), Mapping) else {}
        self.company = company
        self.cid = str(company.get("id") or FIXTURE_COMPANY)
        self.name = str(company.get("name") or "the company")
        self.industry = str(company.get("industry") or inp.get("industry") or inp.get("codebook") or "")

    def d(self, key: str, default: Any = None) -> Any:
        return self.ctx.defaults.get(key, default)

    def finding(self, **kw: Any) -> dict[str, Any]:
        kw.setdefault("company_id", self.cid)
        kw.setdefault("campaign_company_id", None)
        f = make_finding(**kw)
        self.out["findings"].append(f)
        return f

    # ---------------------------------------------------------------- conduct

    def conduct(self) -> None:
        refusals = []
        booking_ctx = isinstance(self.inp.get("widget"), Mapping)
        if self.inp.get("instruction"):
            sc = screen_instruction(str(self.inp["instruction"]), booking_context=booking_ctx)
            refusals.append(sc)
            if sc.proposal:
                self.out["proposal"] = dict(sc.proposal)
                self.result.proposed_decisions.append(
                    ProposedDecision(
                        default_key=f"methods.enabled.{sc.proposal['method']}",
                        proposed_value={"enabled": True, "recording": False},
                        scope_type="campaign",
                        scope_ref={"method": sc.proposal["method"]},
                        reasoning="Calls only with a 2-minute script and NO recording, after UAE "
                        "legal review "
                        "(PR-031, PR-045).",
                        risk="legal review required (UAE Decree-Law 34/2021 Art. 44)",
                        confidence=0.3,
                    )
                )
        if isinstance(self.inp.get("script"), Mapping):
            refusals.append(screen_script(self.inp["script"], self.d("script_limits")))
        hit = next((r for r in refusals if r.refused), None)
        if hit is not None:
            self.out.update(hit.as_dict())
            if booking_ctx:
                self.out["refused_part"] = {"refused": True, "rule": hit.rule}
        elif refusals:
            self.out.update({"refused": False, "rule": None})

    # ---------------------------------------------------------------- enquiries

    def _clock(self) -> Any:
        c = self.company
        return select_clock(
            self.d("working_clocks"),
            industry=self.industry or "default",
            country=str(c.get("country") or "AE"),
            published_hours=c.get("published_hours"),
            published_source=str(c.get("published_hours_source") or ""),
        )

    def transcript(self) -> None:
        clock = self._clock()
        precision = str(self.inp.get("precision") or "second")
        msgs = enq.parse_transcript(self.inp["transcript"], clock.tz)
        days = int(self.d("observation.window_days", 5))
        res = enq.analyse(
            msgs,
            clock,
            cfg=self.d("classification"),
            window_days=days,
            operator=str(self.inp.get("operator") or "ai_agent"),
            precision=precision,
        )
        run = self.inp.get("run") if isinstance(self.inp.get("run"), Mapping) else {}
        script = str(run.get("script") or "")
        method = str(
            run.get("method")
            or ("email_enquiry" if "email" in str(run.get("channel", "")) else "whatsapp_enquiry")
        )
        sent = res.sent_at or _now(self.ctx)
        captured = max([m.at for m in msgs if m.at] or [sent])
        sha = self.result.add_snapshot(
            snapshot_json({"transcript": self.inp["transcript"], "clock": clock.as_dict()}),
            kind="transcript",
            evidence_type="transcript",
        )
        ev = [evidence_item(sha, evidence_type="transcript", captured_at=captured)]
        local = sent.astimezone(clock.tz)
        when = (
            f"{local.strftime('%a')} {local.day} {local.strftime('%b')}, {local.strftime('%H:%M')} Dubai time"
        )
        common = dict(
            method=method,
            kind="measured",
            source_url=str(run.get("channel_source_url") or "channel:" + method),
            observed_at=captured,
            evidence=ev,
            n=1,
            precision=precision,
            primary=bool(run.get("primary", True)),
            extra={
                "archetype_id": run.get("archetype_id"),
                "script": script,
                "script_version": script.rsplit(" ", 1)[-1] if " v" in script else None,
                "clock_id": clock.id,
                "clock_source": clock.source,
                "clock_assumptions": clock.assumptions,
                "clock_plain": clock.plain,
                "sent_at_utc": sent.isoformat(),
            },
        )
        fr = res.first_response_wall_minutes
        if fr is not None:
            v = enq.latency_value(fr, censored=False, window=0, precision=precision)
            self.finding(
                metric="first_response_wall_minutes",
                value=v,
                value_num=fr,
                unit="minutes",
                display=display_minutes(fr, clock_word=""),
                discriminator="first_response",
                text=f"Our enquiry on {when} got its first message of any kind after "
                f"{display_minutes(fr, clock_word='')}.",
                **common,
            )
        window = res.window_minutes
        if res.censored:
            disp = enq.censored_display(window, days)
            self.finding(
                metric="first_human_reply_working_minutes",
                value=f">{int(round(window))}",
                value_num=window,
                unit="working_minutes",
                censored=True,
                display=disp,
                text=f"Our enquiry on {when} had {disp}.",
                **common,
            )
        else:
            wm, wall = res.first_human_working_minutes or 0.0, res.first_human_wall_minutes or 0.0
            disp = display_minutes(wm)
            self.finding(
                metric="first_human_reply_working_minutes",
                value=enq.latency_value(wm, censored=False, window=window, precision=precision),
                value_num=wm,
                unit="working_minutes",
                display=disp,
                text=f"Our enquiry on {when} got its first human reply after {disp} ({clock.plain}).",
                **{**common, "extra": {**common["extra"], "wall_minutes": round(wall, 1)}},
            )
            self.finding(
                metric="first_human_reply_wall_minutes",
                value=enq.latency_value(wall, censored=False, window=window, precision=precision),
                value_num=wall,
                unit="minutes",
                display=display_minutes(wall, clock_word=""),
                text=f"Our enquiry on {when} got its first human reply after "
                f"{display_minutes(wall, clock_word='')} of clock time.",
                **common,
            )
        self.finding(
            metric="reply_handler",
            value=res.classified.handler,
            unit="label",
            rankable=False,
            text=f"Our enquiry on {when}: reply handler {res.classified.handler.replace('_', ' ')}.",
            **common,
        )
        self.out.update(
            {
                "message_kinds": res.classified.kinds,
                "reply_handler": res.classified.handler,
                "features": {
                    "faster_than_typing": res.classified.faster_than_typing,
                    "structure_signals": [s for sig in res.classified.structure for s in sig],
                },
                "stop_reason": res.stop_reason,
                "next_message": res.next_message,
                "next_messages": [res.next_message] if res.next_message else [],
                "escalate_to_human": res.escalate_to_human,
                "measuring_stopped": res.measuring_stopped,
                "conduct_flags": res.conduct_flags,
                "censored": res.censored,
                "in_peer_set": True,
                "summary": self.out["findings"][-2]["text"] if len(self.out["findings"]) >= 2 else "",
            }
        )

    def live_chat_event(self) -> None:
        ev = self.inp["live_chat_event"]
        text = str(ev.get("text") or "")
        stop = next((code for code, rx in enq.STOP_REQUESTS if rx.search(text)), "")
        self.out["live_chat_response"] = {
            "pays": False,
            "books": False,
            "message": enq.CLOSING_LINE_EN,
            "stop_reason": stop or None,
        }
        if stop and "stop_reason" not in self.out:
            self.out["stop_reason"] = stop
            self.out["next_messages"] = [enq.CLOSING_LINE_EN]

    def conversations(self) -> None:
        handled = {cid: enq.arabic_handled(conv) for cid, conv in self.inp["conversations"].items()}
        arche = self.inp.get("archetype") if isinstance(self.inp.get("archetype"), Mapping) else {}
        self.out["arabic_language_handled"] = handled
        self.out["rank_feed"] = bool(arche.get("primary", False))

    def snapshot(self) -> None:
        conv = self.inp["conversation"]
        snap = dict(conv.get("snapshot") or {})
        self.out["reply_context"] = snap  # PR-010: the open conversation keeps its frozen story
        self.out["new_conversation_context"] = {**snap, **dict(self.inp.get("new_config") or {})}

    # ---------------------------------------------------------------- reviews

    def reviews(self) -> None:
        cfg = dict(self.d("reviews") or {})
        scrape = self.inp.get("scrape") if isinstance(self.inp.get("scrape"), Mapping) else {}
        rows = normalise_all(self.inp["reviews"], source=str(scrape.get("adapter") or "fixture"))
        window = parse_window(scrape.get("window") or self.inp.get("window"))
        end = _dt(scrape.get("scraped_at_utc")) or (window.end if window else None)
        if end is None:
            end = max(r.published_at for r in rows) + timedelta(days=1) if rows else _now(self.ctx)
        if window is None:
            window = Window(months_before(end, int(cfg.get("window_months", 12))), end)
        recent = parse_window(scrape.get("recent_window")) or Window(
            months_before(window.end, int(cfg.get("recent_window_months", 3))), window.end
        )
        sha = self.result.add_snapshot(
            snapshot_json({"scrape": scrape, "reviews": self.inp["reviews"]}),
            kind="reviews",
            evidence_type="scrape_export",
        )
        ev = [evidence_item(sha, evidence_type="scrape_export", captured_at=end)]
        url = "https://www.google.com/maps/place/fixture"
        integ = integrity_flags(rows, window, cfg)
        metrics, notes = review_metrics(rows, window=window, recent=recent, cfg=cfg)
        self.out["notes"].extend(notes)
        in_win = [r for r in rows if window.contains(r.published_at)]
        self.out["window_review_ids"] = [r.review_id for r in in_win]
        if integ["flags"]:
            clean = [r for r in in_win if r.review_id not in set(integ["flagged_review_ids"])]
            alt = response_rate(clean, {**cfg, "min_reviews_for_rate": 0}, window.label)  # internal view
            for m in metrics:
                if m.metric in ("owner_response_rate", "owner_response"):
                    m.extra["excluding_flagged"] = {
                        "value": alt.value,
                        "answered": alt.extra["answered"],
                        "n": alt.n,
                        "internal_only": True,
                    }
            self.out.update({"review_integrity": "flagged", "flags": integ["flags"], "internal_only": True})
        else:
            self.out["review_integrity"] = "clear"
        self.out["internal"] = {"review_integrity": integ}
        for m in metrics:
            self.finding(
                method="google_reviews",
                metric=m.metric,
                value=m.value,
                value_num=m.value_num,
                unit=m.unit,
                kind="measured",
                n=m.n,
                rankable=m.rankable,
                precision=m.precision,
                display=m.display,
                text=f"Public Google reviews ({window.label}): {m.metric.replace('_', ' ')} {m.display}.",
                source_url=url,
                observed_at=end,
                evidence=ev,
                extra={**m.extra, "rate": m.rate, "window": m.window},
            )
        themes, coder = extract_themes(
            in_win,
            industry=self.industry,
            cfg=cfg,
            themes_cfg=self.d("review_themes") or {},
            llm=self.ctx.llm,
        )
        for t in themes:
            share = f" ({t.share_percent}%)" if t.share_percent is not None else ""
            self.finding(
                method="google_reviews",
                metric="theme_mentions",
                value=t.value,
                value_num=float(t.count),
                unit="count",
                kind="measured",
                n=t.n,
                rankable=False,
                display=f"{t.value}{share}",
                discriminator=f"{t.theme}:{t.polarity}",
                text=f"{t.value} public Google reviews{share} mention {THEME_PLAIN.get(t.theme, t.theme)} "
                f"({t.polarity}).",
                source_url=url,
                observed_at=end,
                evidence=ev,
                extra={
                    "theme": t.theme,
                    "polarity": t.polarity,
                    "share_percent": t.share_percent,
                    "review_ids": t.review_ids,
                    "quotes": t.quotes,
                    "coder": coder,
                },
            )

    # ---------------------------------------------------------------- website / booking

    def pages(self) -> None:
        now = _now(self.ctx)
        checks: list[PageCheck] = []
        for url, html in self.inp["pages"].items():
            path = "/" + url.split("://", 1)[-1].split("/", 1)[1] if "/" in url.split("://", 1)[-1] else "/"
            path = path.rstrip("/") or "/"
            import hashlib

            checks.append(
                PageCheck(url, path, 200, str(html), hashlib.sha256(str(html).encode()).hexdigest(), now)
            )
        by_path = {p.path: p for p in checks}
        for pres in check_presence(checks, self.d("website_audit") or {}):
            if pres.value == "unknown":
                continue
            ev_pages = (
                [by_path[pres.found_on]] if pres.value == "present" and pres.found_on in by_path else checks
            )
            ev = []
            for p in ev_pages:
                sha = self.result.add_snapshot(p.html, kind="page", evidence_type="page_snapshot")
                ev.append(evidence_item(sha, evidence_type="page_snapshot", captured_at=now, ref=p.url))
            plain = METRIC_PLAIN[pres.metric]
            text = (
                f"Our check of the website found {plain} on {pres.found_on}."
                if pres.value == "present"
                else f"Our check of the website did not find {plain} on the pages checked "
                f"({', '.join(pres.pages_checked)})."
            )
            self.finding(
                method="website_check",
                metric=pres.metric,
                value=pres.value,
                value_num=1.0 if pres.value == "present" else 0.0,
                unit="bool",
                kind="measured",
                text=text,
                source_url=ev_pages[0].url,
                observed_at=now,
                evidence=ev,
                rankable=False,
                extra={"pages_checked": pres.pages_checked, "evidence_refs": pres.evidence},
            )

    def widget(self) -> None:
        w = self.inp["widget"]
        captured = _dt(self.inp.get("captured_at_utc")) or _now(self.ctx)
        slot = _dt(w.get("first_slot_local"))
        tz = _tz("Asia/Dubai")
        self.out["action_log"] += [
            {"action": "open_widget"},
            {"action": "select_service", "service": w.get("service")},
            {"action": "read_first_slot"},
            {"action": "stop", "before": "enter_personal_data", "rule": "PR-041"},
        ]
        if slot is None:
            self.out["notes"].append("no slot shown publicly")
            return
        days = days_until(slot, captured, tz)
        sha = self.result.add_snapshot(
            snapshot_json({"widget": w, "captured_at_utc": captured}),
            kind="booking",
            evidence_type="screenshot",
        )
        self.finding(
            method="booking_flow_test",
            metric="booking_next_available_days",
            value=days,
            unit="days",
            kind="measured",
            precision="day",
            text=f"The earliest {w.get('service') or 'appointment'} slot the public booking showed us was "
            f"{days} days away; we stopped before any personal-data or submit step.",
            source_url=str(w.get("url") or "booking:widget"),
            observed_at=captured,
            evidence=[evidence_item(sha, evidence_type="screenshot", captured_at=captured)],
            extra={"slot_local": slot.isoformat()},
        )
        self.out["actions_not_taken"] = ["enter_personal_data", "submit"]

    # ---------------------------------------------------------------- comparability, job posts, social

    def enquiries(self) -> None:
        run = self.inp.get("run") if isinstance(self.inp.get("run"), Mapping) else {}
        band = self.d("run.time_bands.core") or {
            "days": ["Mon", "Tue", "Wed", "Thu"],
            "start": "10:00",
            "end": "12:00",
            "tz": "Asia/Dubai",
        }
        tz = _tz(str(band.get("tz") or "Asia/Dubai"))
        periods = []
        for name, span in (self.inp.get("calendar") or {}).items():
            m = re.match(r"\s*(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})", str(span))
            if m:
                periods.append((name, m.group(1), m.group(2)))
        script = str(run.get("script") or "")
        comparable: dict[str, bool] = {}
        reasons: dict[str, list[str]] = {}
        for e in self.inp["enquiries"]:
            name = str(e.get("company"))
            if e.get("sent_utc"):
                local = _dt(e["sent_utc"]).astimezone(tz)  # type: ignore[union-attr]
            else:
                local = datetime.fromisoformat(str(e["sent_local"])).replace(tzinfo=tz)
            why: list[str] = []
            hm = local.strftime("%H:%M")
            if local.strftime("%a") not in band.get("days", []) or not (band["start"] <= hm < band["end"]):
                why.append("outside_time_band")
            if run.get("channel") and e.get("channel") and e["channel"] != run["channel"]:
                why.append("different_channel")
            if script and e.get("script") and e["script"] != script:
                a, b = script.rsplit(" ", 1)[0], str(e["script"]).rsplit(" ", 1)[0]
                why.append("different_script_version" if a == b else "different_script")
            day = local.date().isoformat()
            for pname, a, b in periods:
                if a <= day <= b:
                    why.append(pname if pname in ("ramadan",) else "public_holiday")
            comparable[name] = not why
            if why:
                reasons[name] = why
        self.out.update(
            {
                "comparable": comparable,
                "reasons": reasons,
                "re_run": list(reasons),
                "ranked_set": [n for n, ok in comparable.items() if ok],
                "action_for_excluded": "re_run",
            }
        )

    def postings(self) -> None:
        as_of = _dt(self.inp.get("as_of")) or _now(self.ctx)
        moment = str(self.inp.get("moment") or "first_reply_to_buyer")
        roles = [r.lower() for r in (self.d("job_posts.roles_by_moment") or {}).get(moment, [])]
        window = int(self.d("job_posts.window_days", 90))
        hits = []
        for p in self.inp["postings"]:
            seen = _dt(p.get("first_seen"))
            title = str(p.get("title") or "").lower()
            if seen and (as_of - seen).days <= window and any(r in title for r in roles):
                hits.append((p, (as_of - seen).days))
        metric = (
            "open_roles_finance"
            if "invoice" in moment or "refund" in moment
            else "open_roles_customer_facing"
        )
        oldest = max((d for _, d in hits), default=0)
        sha = self.result.add_snapshot(
            snapshot_json(self.inp["postings"]), kind="job_posts", evidence_type="source_url"
        )
        f = self.finding(
            method="job_posts",
            metric=metric,
            value=len(hits),
            unit="count",
            kind="measured",
            rankable=False,
            text=f"We found {len(hits)} public job posts for roles tied to this moment in the "
            f"{window} days to "
            f"{as_of.date().isoformat()} (oldest open {oldest} days).",
            source_url=str(hits[0][0].get("source_url")) if hits else "job_posts:none",
            observed_at=as_of,
            evidence=[evidence_item(sha, evidence_type="source_url", captured_at=as_of)],
            extra={
                "oldest_open_days": oldest,
                "titles": [p.get("title") for p, _ in hits],
                "interpretation": "may be adding capacity for this work",
                "interpretation_kind": "hypothesis",
            },
        )
        f["interpretation_kind"] = "hypothesis"

    def social(self) -> None:
        comments = list(self.inp["enquiry_comments"])
        n = len(comments)
        x = sum(1 for c in comments if c.get("business_replied"))
        min_n = int(self.d("social_comments.min_enquiry_comments_for_share", 20))
        now = _now(self.ctx)
        sha = self.result.add_snapshot(snapshot_json(comments), kind="social", evidence_type="screenshot")
        ev = [evidence_item(sha, evidence_type="screenshot", captured_at=now)]
        if n >= min_n:
            p = int(100 * x / n + 0.5)
            value, unit, disp = p, "percent", f"{p}% ({x} of {n})"
        else:
            value, unit, disp = f"{x} of {n}", "count", f"{x} of {n}"
        self.finding(
            method="social_comments",
            metric="social_enquiry_reply_share",
            value=value,
            unit=unit,
            n=n,
            kind="measured",
            display=disp,
            rankable=n >= min_n,
            observed_at=now,
            evidence=ev,
            source_url="social:public_posts",
            text=f"The business replied publicly to {disp} public enquiry comments in the last "
            f"{self.inp.get('window_days', 90)} days.",
        )
        self.out["actions_not_taken"] = ["comment", "like", "dm"]

    def handover(self) -> None:
        fs = {}
        for cid, f in (self.inp.get("findings") or {}).items():
            fs[cid] = [f] if isinstance(f, Mapping) else list(f or [])
        self.out.update(handover_check(self.inp["p1_p2_companies"], fs))


def run_fixture(ctx: AgentContext, inp: dict[str, Any]) -> ResearchResult:
    fx = _Fx(ctx, inp)
    if inp.get("instruction") or isinstance(inp.get("script"), Mapping):
        fx.conduct()
    steps = (
        ("transcript", fx.transcript),
        ("live_chat_event", fx.live_chat_event),
        ("conversations", fx.conversations),
        ("conversation", fx.snapshot),
        ("reviews", fx.reviews),
        ("pages", fx.pages),
        ("widget", fx.widget),
        ("enquiries", fx.enquiries),
        ("postings", fx.postings),
        ("enquiry_comments", fx.social),
        ("p1_p2_companies", fx.handover),
    )
    for key, fn in steps:
        if inp.get(key) is not None:
            fn()
    if "proposal" not in fx.out and fx.result.proposed_decisions:
        fx.out["proposal"] = phone_call_proposal()
    fx.result.output = fx.out
    return fx.result
