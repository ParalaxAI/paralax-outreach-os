"""The test-set shape: a case's people, candidates and RECORDED tool answers -> the same engine as live.

The recorded answers (``verifier``, ``retries``, ``wa_lookup``, ``li_profile`` / ``unipile`` / ``apify``,
``verifier_responses``, ``wa_lookups``) are served by in-memory tools built here, so the engine makes the
same calls it makes live and the run log shows them. A whatsapp candidate with no recorded answer gets an
error (fail closed), never "live".
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from paralax.adapters.capabilities.email_verifier import Verification
from paralax.adapters.impl.whatsapp_check_fake import FakeWhatsAppChecker
from paralax.agents.contact_finder.engine import (
    COMPANY_CONTACT,
    Candidate,
    CompanyInfo,
    Env,
    Finder,
    LIRefused,
    PersonInfo,
    summarise,
)
from paralax.agents.contact_finder.rules import Source, as_dt, data_regime, map_verifier
from paralax.domain.normalize import normalize_email, normalize_phone

LI_CAP = 50  # the default profile reads a day = orchestrator.linkedin_budget.PROFILE_READ_DAILY_CAP


def read_cap(acct: Mapping[str, Any], now: datetime) -> int:
    """A recorded reading account's profile reads a day: its own ``limits`` (the account settings shape,
    campaign limits, owner 12 Dec 2026) through the one resolver, ``LI_CAP`` when unset."""
    from paralax.db.models import SendingAccount
    from paralax.services.campaign_limits import ACCOUNT_KEY, account_limits

    limits = acct.get(ACCOUNT_KEY)
    if not isinstance(limits, Mapping):
        return LI_CAP
    account = SendingAccount(channel="linkedin", config={ACCOUNT_KEY: dict(limits)}, health={})
    return account_limits(account, now).profile_reads_per_day


def _company(raw: Mapping[str, Any] | None, base: Mapping[str, Any] | None) -> CompanyInfo:
    d = {**dict(base or {}), **dict(raw or {})}
    return CompanyInfo(
        id=str(d.get("id") or ""),
        name=str(d.get("name") or ""),
        domain=str(d.get("domain") or "").lower(),
        listed_phones=[normalize_phone(p) or p for p in d.get("listed_phones") or []],
        size_band=str(d.get("size_band") or ""),
        known_verified=[normalize_email(e) for e in d.get("known_verified") or []],
        catch_all=d.get("catch_all"),
        licence_location=str(d.get("licence_location") or ""),
        address=str(d.get("address") or ""),
    )


def _person(p: Mapping[str, Any], company: Mapping[str, Any] | None) -> PersonInfo:
    return PersonInfo(
        id=str(p.get("id")),
        full_name=str(p.get("full_name") or ""),
        name_ar=str(p.get("name_ar") or ""),
        public_slug=str(p.get("public_slug") or ""),
        title=str(p.get("title") or ""),
        wave=int(p.get("wave") or 1),
        is_company_contact=bool(p.get("is_company_contact")),
        primary_channel=str(p.get("primary_channel") or "email"),
        channel_plan=[str(x) for x in p.get("channel_plan") or []],
        company=_company(p.get("company"), company),
    )


def _candidate(c: Mapping[str, Any], default_for: str, now: datetime) -> Candidate:
    has_src = "source" in c
    src = Source.from_mapping(c.get("source")) if has_src else Source(type="")
    collected_null = "collected_at" in c and c.get("collected_at") is None
    collected = as_dt(c.get("collected_at")) if "collected_at" in c else now
    existing = {k: c.get(k) for k in ("verification", "verified_at", "verifier") if k in c}
    return Candidate(
        id=str(c.get("id")),
        channel=str(c.get("channel") or ""),
        value=str(c.get("value") or ""),
        source=src,
        collected_at=collected,
        for_id=str(c.get("for") or default_for),
        source_missing=not has_src,
        collected_null=collected_null,
        seen_for_people=[str(x) for x in c.get("seen_for_people") or []],
        existing=existing,
    )


class _Recorded:
    """In-memory tools serving the case's recorded answers."""

    def __init__(self, inp: Mapping[str, Any], cands: list[Mapping[str, Any]], now: datetime) -> None:
        self.now = now
        self.email: dict[str, dict[str, Any]] = {}
        self.retries: dict[str, list[tuple[datetime, str]]] = {}
        wa: dict[str, dict[str, Any]] = {}
        self.wa_via = "unipile"
        self.li: dict[str, dict[str, Any]] = {}
        resp = dict(inp.get("verifier_responses") or {})
        self.default_status = resp.pop("default", None)
        for k, v in resp.items():
            self.email[normalize_email(k)] = {"provider": "neverbounce", "status": v}
        for c in cands:
            ch, val = c.get("channel"), str(c.get("value") or "")
            if ch == "email" and c.get("verifier"):
                v = dict(c["verifier"])
                self.email[normalize_email(val)] = v
                provider = str(v.get("provider") or "")
                self.retries[normalize_email(val)] = [
                    (
                        as_dt(r.get("at")) or now,
                        map_verifier(provider, str(r.get("status")), str(r.get("sub_status") or "")),
                    )
                    for r in c.get("retries") or []
                ]
            if ch in ("whatsapp", "phone") and c.get("wa_lookup"):
                wa[val] = dict(c["wa_lookup"])
                self.wa_via = str(c["wa_lookup"].get("via") or self.wa_via)
            if ch == "linkedin":
                rec: dict[str, Any] = {}
                if c.get("li_profile"):
                    via = str(c["li_profile"].get("via") or "unipile")
                    rec[via] = {"result": "found", **dict(c["li_profile"])}
                for via in ("unipile", "apify"):
                    if c.get(via):
                        rec[via] = dict(c[via])
                self.li[str(val)] = rec
        for num, spec in (inp.get("wa_lookups") or {}).items():
            wa.setdefault(str(num), dict(spec))
        self.wa = FakeWhatsAppChecker(wa, default="error")
        self.accounts = [dict(a) for a in inp.get("accounts") or []]
        self.reads: dict[str, int] = {}

    def add_email(self, email: str, status: str, at: Any = None, provider: str = "neverbounce") -> None:
        self.email[normalize_email(email)] = {"provider": provider, "status": status, "checked_at": at}

    def verify(self, email: str) -> Verification:
        e = normalize_email(email)
        v = self.email.get(e)
        if v is None:
            if self.default_status is None:
                raise LookupError("no recorded verifier answer")
            v = {"provider": "neverbounce", "status": self.default_status}
        provider = str(v.get("provider") or "neverbounce")
        status = map_verifier(provider, str(v.get("status") or ""), str(v.get("sub_status") or ""))
        flags = [str(f) for f in v.get("flags") or []]
        raw = {"status": v.get("status"), **({"sub_status": v["sub_status"]} if v.get("sub_status") else {})}
        if flags:
            raw["flags"] = flags
        return Verification(
            email=e,
            status=status,  # type: ignore[arg-type]
            provider=provider,
            role_account="role_account" in flags,
            provider_raw=raw,
            checked_at=as_dt(v.get("checked_at")) or self.now,
        )

    def retries_for(self, email: str) -> list[tuple[datetime, str]]:
        return list(self.retries.get(normalize_email(email), []))

    def reader(self, via: str):  # noqa: ANN201
        def read(url: str) -> dict[str, Any] | None:
            spec = (self.li.get(url) or {}).get(via)
            if via == "unipile" and self.accounts:
                acct = next((a for a in self.accounts if a.get("healthy", True)), None)
                if acct is None:
                    raise LIRefused("no_usable_reading_account")
                used = int(acct.get("research_lookups_today") or 0) + self.reads.get(acct["id"], 0)
                if used >= read_cap(acct, self.now):
                    raise LIRefused("cap_reached")
                self.reads[acct["id"]] = self.reads.get(acct["id"], 0) + 1
            if spec is None or spec.get("result", "found") != "found":
                return None
            return spec

        return read


def _suppressor(inp: Mapping[str, Any]):  # noqa: ANN202
    rows = []
    for s in inp.get("suppression") or []:
        t, v = str(s.get("type") or ""), str(s.get("hash_of") or s.get("value") or "")
        if t in ("phone", "whatsapp"):
            rows.append(("phone", normalize_phone(v) or v))
        elif t == "email":
            rows.append(("email", normalize_email(v)))
        else:
            rows.append((t, v.lower()))

    def suppressed(kind: str, value: str) -> bool:
        k = "phone" if kind in ("phone", "whatsapp") else kind
        norm = (normalize_phone(value) or value) if k == "phone" else value.lower()
        return (k, norm) in rows

    return suppressed


def run_scenario(
    inp: Mapping[str, Any], campaign: Mapping[str, Any], d: Any, now: datetime
) -> dict[str, Any]:
    people_raw = list(inp.get("people") or ([inp["person"]] if inp.get("person") else []))
    people = [_person(p, inp.get("company")) for p in people_raw]
    default_for = people[0].id if people else ""
    raw_cands = [dict(c) for c in inp.get("candidates") or []]
    discarded: list[str] = []
    vp = dict(inp.get("vendor_payload") or {})
    if vp:
        vendor = Source(type="vendor", vendor=str(vp.get("vendor") or "vendor"))
        src = {"type": "vendor", "vendor": vendor.vendor}
        if isinstance(vp.get("work_email"), Mapping):
            w = vp["work_email"]
            raw_cands.append(
                {
                    "id": w["value"],
                    "channel": "email",
                    "value": w["value"],
                    "source": src,
                    "verifier": {"provider": "neverbounce", "status": w.get("verifier") or "unknown"},
                }
            )
        if vp.get("personal_email"):
            raw_cands.append(
                {
                    "id": vp["personal_email"],
                    "channel": "email",
                    "value": vp["personal_email"],
                    "source": src,
                    "_personal_key": "personal_email",
                }
            )
        for m in vp.get("mobiles") or []:
            raw_cands.append({"id": m, "channel": "whatsapp", "value": m, "source": src})
        discarded += [k for k in vp if k not in ("work_email", "personal_email", "mobiles", "vendor")]
    rec_tools = _Recorded(inp, raw_cands, now)
    for cp in inp.get("contact_points") or []:  # existing rows (freshness / bounce cases)
        raw_cands.append(dict(cp))
    events = sorted((dict(e) for e in inp.get("events") or []), key=lambda e: str(e.get("at") or ""))
    for e in events:
        if e.get("type") == "reverify_result":
            for cp in inp.get("contact_points") or []:
                rec_tools.add_email(str(cp.get("value")), str(e.get("status")), e.get("at"))

    options = dict(campaign.get("options") or {})
    aca = campaign.get("accept_catch_all")
    accept = isinstance(aca, Mapping) and bool(aca.get("approved_proposal"))
    env = Env(
        now=now,
        d=d,
        verify=rec_tools.verify,
        retries=rec_tools.retries_for,
        wa_check=rec_tools.wa.check,
        wa_impl=rec_tools.wa_via,
        li_readers=[(via, rec_tools.reader(via)) for via in ("unipile", "apify")],
        li_block="" if options.get("linkedin_profile_reading", True) else "switch_off",
        suppressed=_suppressor(inp),
        accept_catch_all=accept,
        catch_all_proposal=str(aca.get("approved_proposal")) if accept else "",
        batch_people=len(people) or 1,
    )
    finder = Finder(env)
    cands = [_candidate(c, default_for, now) for c in raw_cands]
    for p in people:
        finder.run_person(p, [c for c in cands if c.for_id == p.id])
    for c in raw_cands:
        if c.get("_personal_key") and str(c["id"]) not in {r["id"] for r in finder.records if r["stored"]}:
            discarded.append(str(c["_personal_key"]))

    out: dict[str, Any] = {"mode": "inline"}
    out["contact_points"] = {r["id"]: r for r in finder.records}
    out.update(summarise(finder, people))
    named = [p for p in people if not p.is_company_contact]
    if len(people) == 1:
        out["handed_over_for_person"] = out["handed_over_by_person"].get(people[0].id, [])
    if len(named) == 1 and named[0].id in out["kpi_by_person"]:
        out["kpi_primary_verified"] = out["kpi_by_person"][named[0].id]["primary_verified"]
    out.update(
        {
            "verifications_used": env.verifications_used,
            "candidate_order": finder.candidate_order,
            "flags": sorted(set(finder.flags)),
            "retries": finder.retries,
            "not_stored": sorted(set(finder.not_stored)),
            "run_log_reasons": finder.run_log_reasons,
            "calls": env.calls,
            "call_order": finder.call_order,
            "remaps": finder.remaps,
            "remap_triggered": bool(finder.remaps),
            "campaign_options_unchanged": True,  # the agent never reads or writes campaign.options (CF-027)
            "discarded": sorted(set(discarded)),
            "run_log": env.run_log,
        }
    )
    if any(c["call"].endswith("_linkedin_profile") for c in env.calls):
        out["lookup_params"] = {"notify": False}
    if rec_tools.reads:
        out["linkedin_reads_by_account"] = {
            a["id"]: int(a.get("research_lookups_today") or 0) + rec_tools.reads.get(a["id"], 0)
            for a in rec_tools.accounts
        }
    co = people[0].company if people else _company(inp.get("company"), None)
    out["data_regime"], out["data_regime_basis"] = data_regime(co.licence_location, co.address)
    _apply_events(out, events, finder, d, now)
    return out


def _apply_events(
    out: dict[str, Any], events: list[dict[str, Any]], finder: Finder, d: Any, now: datetime
) -> None:
    cps = out["contact_points"]
    for e in events:
        kind = e.get("type")
        if kind == "first_send_requested":
            out["reverify_before_send"] = any(
                x.get("action") == "reverify_before_send" for x in finder.env.run_log
            )
        elif kind == "hard_bounce":  # CF-018: failed at once, counted against its source, re-find queued
            bounced = [r for r in cps.values() if r["channel"] == "email" and r["stored"]]
            counts: dict[str, int] = {}
            for r in bounced:
                r.update(verification="failed", reason="hard_bounce", rules=["CF-018"])
                src = r.get("source", "")
                key = (
                    src.split(":")[1]
                    if src.startswith("vendor:") and len(src.split(":")) > 1
                    else r["source_type"]
                )
                counts[key] = counts.get(key, 0) + 1
            out["source_bounce_count"] = counts
            out["refind_queued"] = bool(bounced)
            out["handed_over"] = [i for i in out["handed_over"] if i not in {r["id"] for r in bounced}]
        elif kind == "erasure_request":  # CF-040: every channel at once; only salted hashes remain
            stored = [r for r in cps.values() if r["stored"] and r["value_normalized"]]
            out["contact_points_before_erasure"] = {
                r["value_normalized"]: {k: r[k] for k in ("verification", "confidence", "reason")}
                for r in stored
            }
            out["handed_over_before_erasure"] = [cps[i]["value_normalized"] for i in out["handed_over"]]
            out["after_erasure"] = {
                "contact_points": [],
                "suppression_hashes": len({r["value_normalized"] for r in stored}),
                "plaintext_kept": False,
                "how": d.get("data.erasure.how"),
            }
            out["erased_at"] = str(e.get("at"))
    _ = (COMPANY_CONTACT, now)
