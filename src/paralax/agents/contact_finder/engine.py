"""The Contact Finder's verification engine: one person, their candidates, the tools in ``Env``.

Shared by the live path (candidates from the database, tools from the adapter registry) and the test set
(candidates and recorded tool answers from the case). It never writes and never contacts anyone: the only
external calls are the email verifier, the WhatsApp live-check, LinkedIn profile readers and (when bound and
budgeted) a paid contact vendor, all through ``Env``.

Records (one per candidate considered) carry the handover fields of CF-042 plus explanation fields; what is
stored is limited to ``defaults.data.store_only`` by ``persist`` (CF-038).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from paralax.agents.contact_finder.names import company_name_match, full_name_match
from paralax.agents.contact_finder.rules import (
    COMPANY_PUBLISHED,
    SUBJECT_PUBLISHED,
    TIED_KIND,
    Source,
    apply_pattern,
    as_date,
    as_dt,
    classify_phone,
    infer_known_pattern,
    is_disposable,
    is_free_mail,
    name_parts,
)
from paralax.domain.contacts import (
    contact_verification,
    days_since_visible_activity,
    is_role_address,
    linkedin_verification,
    whatsapp_verification,
)
from paralax.domain.normalize import normalize_email, normalize_linkedin

COMPANY_CONTACT = "company_contact"
CHANNEL_ORDER = ("whatsapp", "email", "linkedin", "phone")


@dataclass
class CompanyInfo:
    id: str = ""
    name: str = ""
    domain: str = ""
    listed_phones: list[str] = field(default_factory=list)
    size_band: str = ""
    known_verified: list[str] = field(default_factory=list)
    catch_all: bool | None = None
    licence_location: str = ""
    address: str = ""
    priority: int | None = None


@dataclass
class PersonInfo:
    id: str
    full_name: str = ""
    name_ar: str = ""
    public_slug: str = ""
    title: str = ""
    wave: int = 1
    is_company_contact: bool = False
    primary_channel: str = "email"
    channel_plan: list[str] = field(default_factory=list)
    company: CompanyInfo = field(default_factory=CompanyInfo)
    lead_id: str | None = None

    @property
    def plan(self) -> list[str]:
        plan = list(dict.fromkeys(self.channel_plan or [self.primary_channel]))
        if self.primary_channel in plan:
            plan.remove(self.primary_channel)
            plan.insert(0, self.primary_channel)
        return plan


@dataclass
class Candidate:
    id: str
    channel: str
    value: str
    source: Source
    collected_at: datetime | None
    for_id: str | None = None
    source_missing: bool = False  # no source key at all
    collected_null: bool = False  # collected_at given as null: no collection date recorded
    seen_for_people: list[str] = field(default_factory=list)
    existing: dict[str, Any] = field(default_factory=dict)  # prior row: verification, verified_at, verifier,
    db_id: str | None = None


class WAUnavailable(Exception):
    """No WhatsApp checker can be used (none bound / transport not configured)."""


class LIRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Env:
    now: datetime
    d: Any  # EffectiveDefaults
    verify: Callable[[str], Any] | None = None  # email -> Verification; None = no verifier bound
    retries: Callable[[str], list[tuple[datetime, str]]] | None = None  # recorded retry answers (test set)
    wa_check: Callable[[str], Any] | None = None  # e164 -> WhatsAppCheck
    wa_impl: str = ""
    li_readers: list[tuple[str, Callable[[str], Any]]] = field(default_factory=list)
    li_block: str = ""  # reason no LinkedIn reading may happen (switch_off ...)
    suppressed: Callable[[str, str], bool] = lambda channel, value: False
    accept_catch_all: bool = False
    catch_all_proposal: str = ""
    batch_people: int = 1
    vendor_step: Callable[[PersonInfo, list[str]], list[Candidate]] | None = None
    run_log: list[dict[str, Any]] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    verifications_used: int = 0
    catch_all_accepted: int = 0
    retry_at: datetime | None = None  # earliest time a deferred WhatsApp check can run again
    unknown_retry: list[str] = field(default_factory=list)  # emails waiting for a CF-010 re-check
    unknown_retries_done: int = 0  # live: how many CF-010 re-checks earlier jobs already made

    @property
    def today(self) -> date:
        return self.now.date()

    def log(self, action: str, **kw: Any) -> None:
        self.run_log.append({"action": action, **kw})


def _base(c: Candidate, person: PersonInfo) -> dict[str, Any]:
    return {
        "id": c.id,
        "for": person.id,
        "assigned_to": COMPANY_CONTACT if person.is_company_contact else person.id,
        "channel": c.channel,
        "value": c.value,
        "value_normalized": "",
        "source": c.source.label() if c.source.present else "",
        "source_type": c.source.type,
        "collected_at": c.collected_at.isoformat() if c.collected_at else None,
        "verification": "unverified",
        "reason": "",
        "confidence": None,
        "activity": None,
        "verifier": "",
        "verified_at": None,
        "publicly_listed": False,
        "made_public_by_subject": c.source.type in SUBJECT_PUBLISHED,
        "verifier_status_fields": {},
        "stored": True,
        "rules": [],
        "db_id": c.db_id,
        "provider_ref": "",
    }


class Finder:
    def __init__(self, env: Env) -> None:
        self.env = env
        self.d = env.d
        self.records: list[dict[str, Any]] = []
        self.not_stored: list[str] = []
        self.run_log_reasons: dict[str, str] = {}
        self.remaps: list[dict[str, Any]] = []
        self.candidate_order: list[str] = []
        self.flags: list[str] = []
        self.retries: dict[str, dict[str, Any]] = {}
        self.call_order: dict[str, list[str]] = {}
        self._auto = 0

    # ------------------------------------------------------------------ public

    def run_person(self, person: PersonInfo, cands: Iterable[Candidate]) -> list[dict[str, Any]]:
        start = len(self.records)
        plan = person.plan
        cands = list(cands)
        by_channel: dict[str, list[Candidate]] = {}
        for c in cands:
            by_channel.setdefault(c.channel, []).append(c)
        for ch in sorted(
            by_channel,
            key=lambda x: (
                plan.index(x) if x in plan else 99,
                CHANNEL_ORDER.index(x) if x in CHANNEL_ORDER else 99,
            ),
        ):
            group = by_channel[ch]
            if ch not in plan and ch != "phone" and not (ch == "whatsapp" and "phone" in plan):
                for c in group:  # CF-003: channels outside the plan are not collected
                    self.env.log("skipped_unplanned_channel", candidate=c.id, channel=ch)
                continue
            if ch == "email":
                self._emails(person, group)
            elif ch in ("whatsapp", "phone"):
                for c in group:
                    self._number(person, c)
            elif ch == "linkedin":
                for c in group:
                    self._linkedin(person, c)
            else:
                for c in group:
                    self.env.log("skipped_unknown_channel", candidate=c.id, channel=ch)
        missing = [ch for ch in plan if not self._has_verified(person, ch)]
        if missing and self.env.vendor_step is not None:
            extra = self.env.vendor_step(person, missing)
            for c in extra:
                if c.channel == "email":
                    self._emails(person, [c])
                elif c.channel in ("whatsapp", "phone"):
                    self._number(person, c)
        if (
            "email" in plan
            and not person.is_company_contact
            and not self._has_verified(person, "email")
            and person.company.domain
        ):
            self._patterns(person)
            if not self._has_verified(person, "email"):
                self.flags.append("no_verified_email")
        return self.records[start:]

    # ------------------------------------------------------------------ helpers

    def _add(self, rec: dict[str, Any]) -> dict[str, Any]:
        self.records.append(rec)
        return rec

    def _has_verified(self, person: PersonInfo, channel: str) -> bool:
        return any(
            r["for"] == person.id
            and r["channel"] == channel
            and r["verification"] == "verified"
            and (person.is_company_contact or r["assigned_to"] != COMPANY_CONTACT)
            for r in self.records
        )

    def _gate(self, c: Candidate, rec: dict[str, Any], suppress_type: str, value: str) -> bool:
        """Suppression (CF-045, before any lookup), forbidden sources (CF-006), source + date (CF-044).
        Returns False when the candidate must not go further."""
        if value and self.env.suppressed(suppress_type, value):
            self.not_stored.append(c.id)
            self.run_log_reasons[c.id] = "suppressed"
            self.env.log("suppressed", candidate=c.id, channel=c.channel)
            return False
        forbidden = {str(x) for x in self.d.get("sources.forbidden") or []}
        if c.source.type in forbidden:
            self.not_stored.append(c.id)
            self.run_log_reasons[c.id] = "forbidden_source"
            self.env.log("forbidden_source", candidate=c.id, source_type=c.source.type)
            return False
        if not c.source.present or c.collected_null or c.collected_at is None:
            rec.update(verification="unverified", reason="no_source", rules=["CF-044", "CF-004"])
            rec["stored"] = bool(c.db_id)  # an old row stays for the record; nothing new is stored
            self._add(rec)
            self.env.log("no_source", candidate=c.id)
            return False
        return True

    # ------------------------------------------------------------------ email

    def _emails(self, person: PersonInfo, group: list[Candidate]) -> None:
        order = [str(x) for x in self.d.get("sources.email_order") or []]

        def key(c: Candidate) -> tuple[int, int]:
            free = int(is_free_mail(c.value, self.d))
            rank = order.index(c.source.type) if c.source.type in order else len(order)
            return (free, rank)

        for c in sorted(group, key=key):
            if self._has_verified(person, "email") and not person.is_company_contact:
                self.env.log("skipped_channel_already_verified", candidate=c.id, channel="email")
                self.not_stored.append(c.id)
                continue
            self._email(person, c)

    def _email(self, person: PersonInfo, c: Candidate) -> dict[str, Any] | None:
        rec = _base(c, person)
        e = normalize_email(c.value)
        if "@" not in e:
            self.not_stored.append(c.id)
            self.env.log("dropped_invalid_email", candidate=c.id)
            return None
        rec["value_normalized"] = e
        if not self._gate(c, rec, "email", e):
            return rec
        rec["publicly_listed"] = c.source.type in COMPANY_PUBLISHED
        if is_disposable(e):  # CF-016: blocklist match fails it without spending a check
            rec.update(verification="failed", reason="disposable", rules=["CF-016"])
            return self._add(rec)
        prior = c.existing or {}
        stale_days = int(self.d.get("email.reverify_after_days") or 30)
        pv_at = as_dt(prior.get("verified_at"))
        if (
            prior.get("verification") == "verified"
            and pv_at
            and pv_at >= self.env.now - timedelta(days=stale_days)
        ):
            rec.update(
                verification="verified",
                verifier=prior.get("verifier") or "",
                verified_at=pv_at.isoformat(),
                reason="",
                rules=["CF-017"],
            )
            rec["verifier_status_fields"] = dict(prior.get("verifier_status_fields") or {})
            self.env.log("kept_fresh_verification", candidate=c.id)
            return self._add(rec)
        if prior.get("verification") == "verified":
            self.env.log(
                "reverify_before_send", candidate=c.id, verified_at=pv_at.isoformat() if pv_at else None
            )
        self._verify_email(person, c, rec, e)
        return self._add(rec)

    def _verify_email(self, person: PersonInfo, c: Candidate, rec: dict[str, Any], e: str) -> None:
        if self.env.verify is None:
            rec.update(verification="unverified", reason="verifier_unavailable", rules=["CF-008"])
            self.flags.append("email_verifier_unavailable")  # said once in the summary, not per address
            return
        try:
            v = self.env.verify(e)
        except Exception as exc:  # noqa: BLE001 - an error never verifies
            rec.update(verification="unverified", reason="verifier_error", rules=["CF-008"])
            self.env.log("verifier_error", candidate=c.id, error=type(exc).__name__)
            return
        self.env.verifications_used += 1
        self.env.log("verify_email", candidate=c.id, provider=v.provider, domain=e.split("@")[-1])
        status = v.status
        raw = {
            "provider": v.provider,
            "status": status,
            **{k: x for k, x in (v.provider_raw or {}).items() if k in ("status", "sub_status", "flags")},
        }
        checked_at = v.checked_at
        if status == "unknown":
            status, checked_at = self._unknown(c, e, checked_at)
            raw["status"] = status
        rec["verifier"] = v.provider
        rec["verifier_status_fields"] = raw
        guessed = c.source.type == "pattern_guess"
        if status == "catch_all":
            share = float(self.d.get("email.catch_all_max_share_of_batch") or 0.05)
            room = max(1, int(share * max(self.env.batch_people, 1)))
            if guessed:
                rec.update(verification="risky", reason="guessed_on_catch_all", rules=["CF-012"])
            elif self.env.accept_catch_all and self.env.catch_all_accepted < room:
                self.env.catch_all_accepted += 1
                rec.update(
                    verification="verified",
                    reason="catch_all_accepted",
                    rules=["CF-011"],
                    verified_at=checked_at.isoformat(),
                )
                raw["approved_proposal"] = self.env.catch_all_proposal
            else:
                rec.update(verification="risky", reason="catch_all", rules=["CF-011"])
            return
        if status == "unknown":
            done = self.retries.get(c.id, {}).get("count", 0) >= int(
                self.d.get("email.unknown_max_retries") or 2
            )
            rec.update(
                verification="risky",
                reason="unknown_after_retries" if done else "unknown_retry_pending",
                rules=["CF-010"],
            )
            if not done:
                self.env.unknown_retry.append(e)
            return
        ver = contact_verification(e, status, is_company_contact=person.is_company_contact)
        rec["verification"] = ver
        rec["rules"] = ["CF-008"]
        if ver == "verified":
            rec["verified_at"] = checked_at.isoformat()
        elif ver == "risky" and (status == "role" or is_role_address(e)) and not person.is_company_contact:
            rec.update(reason="role_address_named_person", rules=["CF-005"])
        elif ver == "failed":
            sub = str((v.provider_raw or {}).get("sub_status") or "")
            rec["reason"] = status if not sub else f"{status}:{sub}"
            if status == "disposable":
                rec["rules"] = ["CF-016", "CF-008"]
        else:
            rec["reason"] = status

    def _unknown(self, c: Candidate, e: str, first_at: datetime) -> tuple[str, datetime]:
        """CF-010: re-check after >= 30 min, at most twice."""
        gap = int(self.d.get("email.unknown_retry_minutes") or 30)
        cap = int(self.d.get("email.unknown_max_retries") or 2)
        status, last, gaps, count = "unknown", first_at, [], self.env.unknown_retries_done
        for at, st in self.env.retries(e) if self.env.retries else []:
            if count >= cap:
                break
            if at < last + timedelta(minutes=gap):
                self.env.log("retry_too_soon_ignored", candidate=c.id, at=at.isoformat())
                continue
            count += 1
            self.env.verifications_used += 1
            gaps.append(round((at - last).total_seconds() / 60))
            last, status = at, st
            self.env.log("retry_unknown", candidate=c.id, at=at.isoformat(), status=st)
            if st != "unknown":
                break
        self.retries[c.id] = {"count": count, "gaps_minutes": gaps}
        if count < cap and status == "unknown":
            self.retries[c.id]["next_after"] = (last + timedelta(minutes=gap)).isoformat()
        return status, last

    def _patterns(self, person: PersonInfo) -> None:
        """CF-013/CF-014: known pattern first, else the size prior; own spelling; <= 4 checks; stop at the
        first valid; a guess on a catch-all domain is never verified (CF-012)."""
        co = person.company
        if co.catch_all:
            self.flags.append("catch_all_domain_no_guess")
            self.env.log("pattern_skipped_catch_all", person=person.id)
            return
        priors = dict(self.d.get("email.pattern_priors") or {})
        order = list(priors.get(co.size_band or "11-50") or priors.get("11-50") or ["first.last", "first"])
        known = infer_known_pattern([k for k in co.known_verified if k.endswith("@" + co.domain)])
        if known and len(co.known_verified) >= int(self.d.get("email.pattern_known_min_examples") or 2):
            order = [known, *[p for p in order if p != known]]
        first, last = name_parts(person.full_name, person.public_slug)
        cap = int(self.d.get("email.pattern_max_candidates") or 4)
        tried = 0
        for pat in order:
            if tried >= cap:
                break
            local = apply_pattern(pat, first, last)
            if not local:
                continue
            email = f"{local}@{co.domain}"
            if email in self.candidate_order:
                continue
            tried += 1
            self.candidate_order.append(email)
            self._auto += 1
            cid = "C_auto" if self._auto == 1 else f"C_auto{self._auto}"
            c = Candidate(
                id=cid,
                channel="email",
                value=email,
                for_id=person.id,
                source=Source(type="pattern_guess", pattern=pat),
                collected_at=self.env.now,
            )
            rec = _base(c, person)
            rec["value_normalized"] = email
            rec["pattern"] = pat
            if self.env.suppressed("email", email):
                self.env.log("suppressed", candidate=cid)
                continue
            self._verify_email(person, c, rec, email)
            if rec["verification"] in ("verified",) or rec["reason"] in ("guessed_on_catch_all",):
                self._add(rec)
                break
            self.env.log(
                "pattern_candidate_failed",
                candidate=cid,
                pattern=pat,
                status=rec["verifier_status_fields"].get("status"),
            )

    # ------------------------------------------------------------------ numbers

    def _company_level(self, person: PersonInfo, c: Candidate, e164: str) -> bool:
        """CF-021: listed by the company, shared by >= 2 people, or a listing is about the company."""
        if person.is_company_contact:
            return True
        if e164 and e164 in set(person.company.listed_phones):
            return True
        if len(set(c.seen_for_people) - {person.id}) >= 2 or len(set(c.seen_for_people)) >= 3:
            return True
        return c.source.type in ("google_listing", "google_business_listing", "public_listing")

    def _number(self, person: PersonInfo, c: Candidate) -> dict[str, Any] | None:
        rec = _base(c, person)
        info = classify_phone(c.value, self.d)
        rec["value_normalized"] = info.e164
        rec["number_type"] = info.kind
        if info.kind == "invalid":  # CF-019: dropped
            self.not_stored.append(c.id)
            self.env.log("dropped_invalid_number", candidate=c.id)
            return None
        if not self._gate(c, rec, "phone", info.e164 or c.value):
            return rec
        rec["publicly_listed"] = c.source.type in COMPANY_PUBLISHED
        if not info.whatsapp_candidate:  # CF-020/CF-021: a switchboard, never a person's WhatsApp
            rec.update(
                channel="phone",
                assigned_to=COMPANY_CONTACT,
                reason="switchboard",
                verification="unverified",
                rules=["CF-020", "CF-021", "CF-028"],
            )
            if not info.e164:
                rec["stored"] = False  # not a valid E.164 number (CF-019): kept out of storage
                self.not_stored.append(c.id)
            self.env.log("not_whatsapp_candidate", candidate=c.id, number_type=info.kind)
            return self._add(rec)
        rec["channel"] = "whatsapp"
        company_level = self._company_level(person, c, info.e164)
        if company_level:
            rec["assigned_to"] = COMPANY_CONTACT
        if c.source.type not in {str(x) for x in self.d.get("sources.whatsapp_tied_sources") or TIED_KIND}:
            rec.update(verification="risky", reason="untied_source", confidence=0.0, rules=["CF-023"])
            return self._add(rec)
        prior = c.existing or {}
        if prior.get("verification") == "verified" and prior.get("verifier", "").endswith("_wa"):
            rec.update(
                verification="verified",
                verifier=prior["verifier"],
                verified_at=prior.get("verified_at"),
                confidence=prior.get("confidence"),
                rules=["CF-022", "CF-023"],
            )
            self.env.log("kept_whatsapp_verification", candidate=c.id)
            return self._add(rec)
        if self.env.wa_check is None:
            rec.update(verification="unverified", reason="wa_check_unavailable", rules=["CF-022"])
            self.flags.append("whatsapp_check_unavailable")
            return self._add(rec)
        from paralax.orchestrator.whatsapp_checks import WhatsAppCheckDeferred

        self.env.calls.append({"call": "wa_lookup", "candidate": c.id, "impl": self.env.wa_impl})
        try:
            res = self.env.wa_check(info.e164)
        except WhatsAppCheckDeferred as exc:
            rec.update(verification="unverified", reason=f"wa_check_deferred:{exc.reason}", rules=["CF-026"])
            if exc.retry_at and (self.env.retry_at is None or exc.retry_at < self.env.retry_at):
                self.env.retry_at = exc.retry_at
            self.env.calls.pop()
            return self._add(rec)
        except WAUnavailable:
            rec.update(verification="unverified", reason="wa_check_unavailable", rules=["CF-022"])
            self.flags.append("whatsapp_check_unavailable")
            self.env.calls.pop()
            return self._add(rec)
        except Exception as exc:  # noqa: BLE001 - CF-022 fail closed
            rec.update(verification="risky", reason="wa_lookup_error", rules=["CF-022"])
            self.env.log("wa_lookup_error", candidate=c.id, error=type(exc).__name__)
            return self._add(rec)
        self.env.log(
            "wa_lookup", candidate=c.id, impl=self.env.wa_impl, cached=bool(getattr(res, "cached", False))
        )
        rec["verifier_status_fields"] = {
            "live": res.live,
            "is_business": bool(res.is_business),
            "cached": bool(getattr(res, "cached", False)),
            "checked_by_account": getattr(res, "account_id", "") or "",
        }
        if res.live is None:
            rec.update(verification="risky", reason="wa_lookup_error", rules=["CF-022"])
            return self._add(rec)
        if company_level:
            match = company_name_match(res.name, person.company.name) if res.name else False
        else:
            match = full_name_match(res.name, full_name=person.full_name, name_ar=person.name_ar)
        ver, conf = whatsapp_verification(
            live_on_whatsapp=bool(res.live),
            source_kind=TIED_KIND.get(c.source.type, c.source.type),
            name_matches=match,
        )
        rec.update(
            verification=ver,
            confidence=conf if ver == "verified" else None,
            verifier=f"{self.env.wa_impl}_wa",
            rules=["CF-022", "CF-023"],
        )
        if ver == "verified":
            rec["verified_at"] = res.checked_at.isoformat()
            rec["name_match"] = "full" if match else ("company" if company_level and match else "other")
        elif ver == "failed":
            rec["reason"] = "not_on_whatsapp"
        else:
            rec["reason"] = "untied_source"
        if company_level and not person.is_company_contact:
            rec["rules"].append("CF-025" if res.is_business else "CF-021")
        return self._add(rec)

    # ------------------------------------------------------------------ LinkedIn

    def _recent_read(self, c: Candidate) -> dict[str, Any] | None:
        """This candidate's earlier verified LinkedIn read, if it is recent enough and has what sends need."""
        prior = c.existing or {}
        when, ref = prior.get("verified_at"), str(prior.get("provider_ref") or "")
        if prior.get("verification") != "verified" or not ref or when is None:
            return None
        days = int(self.d.get("linkedin.reuse_read_days") or 14)
        if (self.env.now - as_dt(when)).days >= days:
            return None
        return {
            "verified_at": as_dt(when).isoformat(),
            "provider_ref": ref,
            "verifier": str(prior.get("verifier") or "reused_li"),
            "fields": prior.get("verifier_status_fields"),
        }

    def _linkedin(self, person: PersonInfo, c: Candidate) -> dict[str, Any] | None:
        if c.source_missing:  # the profile itself is the public source we read (CF-004)
            c.source = Source(type="linkedin", url=c.value)
        rec = _base(c, person)
        url = normalize_linkedin(c.value)
        rec["value_normalized"] = url
        if not url:
            self.not_stored.append(c.id)
            return None
        if not self._gate(c, rec, "linkedin", url):
            return rec
        rec["made_public_by_subject"] = True
        reused = self._recent_read(c)
        if reused is not None:
            # A profile this agent already read and verified a few days ago is not read again: every re-run
            # of the company (a WhatsApp check that had to wait, an "unknown" email) would otherwise spend
            # part of the shared daily lookup budget on the same person (CF-030).
            rec.update(
                verification="verified",
                verifier=reused["verifier"],
                verified_at=reused["verified_at"],
                provider_ref=reused["provider_ref"],
                reason="reused_recent_read",
                rules=["CF-029", "CF-030"],
            )
            if reused.get("fields"):
                rec["verifier_status_fields"] = reused["fields"]
            self.env.log("linkedin_read_reused", candidate=c.id, verified_at=reused["verified_at"])
            return self._add(rec)
        if self.env.li_block:
            rec.update(verification="unverified", reason=self.env.li_block, rules=["CF-030"])
            self.env.log("linkedin_not_read", candidate=c.id, reason=self.env.li_block)
            return self._add(rec)
        profile, via, refusal = None, "", ""
        order = self.call_order.setdefault(c.id, [])
        for name, read in self.env.li_readers:
            order.append(f"{name}_linkedin_profile")
            self.env.calls.append({"call": f"{name}_linkedin_profile", "candidate": c.id, "notify": False})
            try:
                got = read(c.value)
            except LIRefused as exc:
                refusal = exc.reason
                self.env.log("linkedin_read_refused", candidate=c.id, via=name, reason=exc.reason)
                if exc.reason in ("cap_reached", "daily_cap_reached"):
                    break  # a used-up cap is not a reason to use Apify (CF-030)
                continue
            except Exception as exc:  # noqa: BLE001
                self.env.log("linkedin_read_error", candidate=c.id, via=name, error=type(exc).__name__)
                continue
            if got:
                profile, via = got, name
                break
        if profile is None:
            rec.update(
                verification="unverified",
                reason=refusal or "current_position_unreadable",
                rules=["CF-029", "CF-030"],
            )
            return self._add(rec)
        positions = profile.get("current_positions")
        if positions is None:
            positions = [w for w in profile.get("work_experience") or [] if w.get("current")]
        match: bool | None = None
        if positions:
            target = person.company.name
            match = any(
                p.get("company_id_match") is True
                or (
                    p.get("company_id_match") is None
                    and target
                    and company_name_match(p.get("company"), target)
                )
                for p in positions
            )
        posts = [as_date(profile.get("last_post_at")), as_date(profile.get("last_repost_at"))]
        posts += [as_date(p.get("date") if isinstance(p, Mapping) else p) for p in profile.get("posts") or []]
        jobs = [as_date(profile.get("job_started"))] + [as_date(p.get("start")) for p in positions or []]
        days = days_since_visible_activity(today=self.env.today, post_dates=posts, job_change_dates=jobs)
        ver, activity = linkedin_verification(
            company_matches=match,
            last_active_days=days,
            max_inactive_days=int(self.d.get("linkedin.active_days") or 90),
        )
        rec.update(
            verification=ver,
            activity=activity if activity != "known" else "unknown",
            verifier=f"{via}_li",
            rules=["CF-029", "CF-030"],
            provider_ref=str(profile.get("provider_id") or ""),
        )
        rec["verifier_status_fields"] = {"current_match": match, "days_since_visible_activity": days}
        if ver == "verified":
            rec["verified_at"] = self.env.now.isoformat()
            if activity == "stale":  # G5: visible activity older than 90 days lowers confidence only
                rec["reason"] = "stale_over_90_days"
                rec["confidence"] = min(
                    float(rec.get("confidence") or 1.0), float(self.d.get("linkedin.stale_confidence") or 0.5)
                )
        elif ver == "failed":
            rec["reason"] = "current_company_mismatch"
            self.remaps.append({"person": person.id, "candidate": c.id, "to_agent": "buyer_mapper"})
        else:
            rec["reason"] = "current_position_unreadable"
        return self._add(rec)


# ------------------------------------------------------------------------------------------- handover


def handover_ok(rec: Mapping[str, Any]) -> bool:
    """CF-001/CF-044: verified, stored, with a source and a collection date."""
    return (
        rec.get("verification") == "verified"
        and bool(rec.get("stored"))
        and bool(str(rec.get("source") or "").strip())
        and bool(rec.get("collected_at"))
        and bool(rec.get("value_normalized"))
    )


def summarise(finder: Finder, people: list[PersonInfo]) -> dict[str, Any]:
    recs = finder.records
    handed = [r["id"] for r in recs if handover_ok(r)]
    by_person: dict[str, list[str]] = {p.id: [] for p in people}
    for r in recs:
        if handover_ok(r):
            by_person.setdefault(str(r["assigned_to"]), []).append(r["id"])
    kpi = {}
    for p in people:
        if p.is_company_contact:
            continue
        kpi[p.id] = {
            "wave": p.wave,
            "primary_channel": p.primary_channel,
            "primary_verified": any(
                handover_ok(r) and r["assigned_to"] == p.id and r["channel"] == p.primary_channel
                for r in recs
            ),
        }
    return {"handed_over": handed, "handed_over_by_person": by_person, "kpi_by_person": kpi}
