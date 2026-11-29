"""Agent 8: Person Profiler. A person card for every named person the Buyer Mapper found, so two people at the
same company never get the same message (SOP §8).

Input shapes (job kind ``agent.person_profiler``, payload ``{"input": {...}}``):
- ``{"campaign_company_id": ...}``: the live path. Every lead at a company on the APPROVED target list is
  profiled in one job, so colleagues can be compared (PP-033). Optional: ``problem`` (slow_reply |
  booking_delay | bookkeeping_errors; else read from the approved brief's offer), ``sender`` ({name}),
  ``team_confirmation`` ({sender, attended}), ``sources_by_person`` ({person_id: [source, ...]}) for sources
  the integrator already fetched, ``force`` (rebuild cards younger than ``freshness.recheck_days``).
- ``{"lead_id": ..., "first_touch_due"?: date, "force"?: bool}``: one person (a refresh before first touch,
  PP-035); colleagues' stored cards are compared but never changed.
- ``{"lead_id": ..., "event": {"type": "reply", "channel", "text"}}``: a deletion request or an objection to
  profiling: the card is deleted at once, only the suppression hash stays (PP-008).
- the test-set shapes (``person`` / ``people`` + recorded ``sources``, ``request``, ``existing_card``):
  ``inline.py`` runs the same engine.

Live sources, in this order (PP-036: free public pages first, LinkedIn last):
1. ``Person.card["sources"]`` (the Buyer Mapper's attributed sightings) and ``sources_by_person`` from the
   payload, in the README source shape;
2. stored ``Finding`` rows for the company or the person with ``kind`` "hook" (or "public_fact" with an
   ``extra.source_type``), a ``source_url`` and a date;
3. the person's LinkedIn profile through the budgeted reader ``linkedin_profile`` (Unipile through a healthy
pool
   account, ``notify`` off, inside the 50-a-day cap; Apify only when the registry allows it), only with the
   campaign's ``linkedin_profile_reading`` switch on (D1, G1). A search engine's preview is not a read (G2).

The agent never contacts anyone, never likes, follows or connects, never reads a refused source type, never
writes (``persist.py`` does, after the job), and never builds a card for an erased, suppressed or Do-not-
contact person. The LLM is not needed: every rule is deterministic; the LLM judge grades the test set.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from paralax.agents.base import AgentContext, AgentResult, LoggedDecision
from paralax.agents.person_profiler import checks as _checks  # noqa: F401  (registers the hard checks)
from paralax.agents.person_profiler.engine import (
    AGENT,
    Campaign,
    Env,
    PersonIn,
    Profiler,
    delete_card,
)
from paralax.agents.person_profiler.inline import run_inline, to_src
from paralax.agents.person_profiler.rules import CARD_FIELDS, Src, as_date, clip15, dget, profile_sources
from paralax.agents.registry import register_agent
from paralax.orchestrator.errors import Permanent
from paralax.services import trail

SN_GAP = (
    "role start date, recent posts and own texts for the person card are not in Sales Navigator data (PP-002)"
)
WAIT_REASONS = frozenset({"daily_read_cap_reached", "daily_activity_budget_reached", "cap_reached"})
# Buyer Mapper source types (its README) -> Person Profiler source types (defaults sources.*_types)
BM_TYPES = {
    "linkedin_profile": "professional_profile_public",
    "independent_press": "press_trade_media",
    "company_press_release": "company_website",
    "marketplace_profile": "company_website",
    "google_review_reply_signed": "company_social_page",
    "dmcc_business_directory": "people_search_or_broker",  # a forbidden source for the Buyer Mapper too
}


def defaults_sha256(ctx: AgentContext) -> str:
    blob = json.dumps(
        {"base": ctx.defaults.base, "policies": ctx.defaults.policies}, sort_keys=True, default=str
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def _version(ctx: AgentContext) -> dict[str, str]:
    kb = ctx.knowledge
    return {
        "playbook": kb.version.lstrip("v") if kb else str(ctx.defaults.get("playbook_version")),
        "defaults_sha256": defaults_sha256(ctx),
    }


def _jsonable(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, Mapping):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple | set):
        return [_jsonable(x) for x in v]
    return v


def _decisions(out: Mapping[str, Any], *, company_id: str | None = None) -> list[LoggedDecision]:
    logged = []
    leads = out.get("leads") or {}
    for pid, card in (out.get("cards") or {}).items():
        hooks = card.get("hooks") or []
        logged.append(
            LoggedDecision(
                choice=f"card for {pid}: {card.get('decision')}"
                + (f" ({card['escalate_reason']})" if card.get("escalate_reason") else "")
                + f", {card.get('usable_hook_count', 0)} usable hook(s)",
                options_considered=["card", "escalate"],
                reasoning=(
                    f"identity {(card.get('identity') or {}).get('match')}; lead hook "
                    f"{hooks[0]['source'] if hooks else 'none'}; "
                    f"flags {', '.join(card.get('flags') or []) or 'none'}; "
                    f"{len(card.get('excluded') or [])} item(s) excluded"
                ),
                confidence=float(card.get("identity_confidence") or 0.0),
                lead_id=leads.get(pid),
                company_id=company_id,
                rule_ids=["PP-005", "PP-020", "PP-021", "PP-023", "PP-039"],
            )
        )
    if out.get("decision") in ("delete", "refuse"):
        logged.append(
            LoggedDecision(
                choice=f"{out['decision']}: {out.get('refused') or out.get('escalate_reason') or ''}".strip(),
                reasoning=str(out.get("explanation") or ""),
                company_id=company_id,
                rule_ids=["PP-008"] if out["decision"] == "delete" else ["PP-002", "PP-003", "PP-004"],
            )
        )
    for pid in out.get("deleted") or []:
        logged.append(
            LoggedDecision(
                choice=f"card deleted for {pid}",
                reasoning="erased, suppressed, Do-not-contact or a deletion request: "
                "only the suppression hash stays",
                lead_id=leads.get(pid),
                company_id=company_id,
                rule_ids=["PP-008"],
            )
        )
    return logged


@register_agent(AGENT)
class PersonProfiler:
    name = AGENT
    version = "1.0"

    def run(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        if inp.get("campaign_company_id") or inp.get("lead_id"):
            return self._run_live(ctx, inp)
        now = ctx.clock.now()
        if inp.get("today"):
            now = datetime.combine(as_date(inp["today"]), datetime.min.time(), tzinfo=now.tzinfo).replace(
                hour=12
            )
        out = run_inline(inp, ctx.defaults, now, _version(ctx))
        out["version"] = _version(ctx)
        return AgentResult(output=_jsonable(out), logged_decisions=_decisions(out))

    # ------------------------------------------------------------------ live

    def _run_live(self, ctx: AgentContext, inp: dict[str, Any]) -> AgentResult:
        from sqlalchemy import select

        from paralax.db.models import Campaign as CampaignRow
        from paralax.db.models import CampaignCompany, Company, Lead, Person
        from paralax.domain.suppression import is_suppressed

        if ctx.session is None:
            raise Permanent("person_profiler: a live run needs a database session")
        s = ctx.session
        only_lead: Any = None
        if inp.get("lead_id"):
            only_lead = s.get(Lead, str(inp["lead_id"]))
            if only_lead is None:
                raise Permanent(f"person_profiler: unknown lead {inp['lead_id']}")
            cc = s.get(CampaignCompany, only_lead.campaign_company_id)
        else:
            cc = s.get(CampaignCompany, str(inp["campaign_company_id"]))
        if cc is None:
            raise Permanent("person_profiler: unknown campaign company")
        co = s.get_one(Company, cc.company_id)
        camp = s.get_one(CampaignRow, cc.campaign_id)
        now = ctx.clock.now()
        env = Env(today=now.date(), now=now, d=ctx.defaults, version=_version(ctx))
        base: dict[str, Any] = {
            "mode": "campaign",
            "campaign_company_id": cc.id,
            "company_id": co.id,
            "campaign_id": cc.campaign_id,
            "version": env.version,
            "cards": {},
            "leads": {},
            "deleted": [],
            "skipped": [],
            "deferred": [],
            "notify": [],
            "actions": [],
        }

        # a deletion request or an objection: delete at once, whatever else is true (PP-008, locked)
        if only_lead is not None and isinstance(inp.get("event"), Mapping):
            out = delete_card(only_lead.person_id, text=str(inp["event"].get("text") or ""), env=env)
            res = {
                **base,
                **out,
                "deleted": [only_lead.person_id],
                "leads": {only_lead.person_id: only_lead.id},
            }
            res["run_log"] = env.run_log
            transitions = []
            from paralax.domain.lead_states import can_transition

            if only_lead.state != "do_not_contact" and can_transition(only_lead.state, "do_not_contact"):
                transitions.append(
                    (only_lead.id, "do_not_contact", "person_profiler: deletion request (PP-008)")
                )
            return AgentResult(
                output=_jsonable(res),
                transitions=transitions,
                logged_decisions=_decisions(res, company_id=co.id),
            )

        if not cc.in_approved_target_list:  # PP-002: cards (and reads) only for people who will be messaged
            return AgentResult(output={**base, "decision": "not_on_approved_target_list"})
        if is_suppressed(s, company_id=co.id):
            return AgentResult(output={**base, "decision": "company_suppressed"})

        from paralax.services.campaign_options import option

        campaign = Campaign(
            country=str(co.country or (camp.target_countries or ["AE"])[0] or "AE").upper(),
            industry=str(inp.get("industry") or ""),
            problem=str(inp.get("problem") or self._problem(s, camp)),
            linkedin_reading=bool(option(camp, "linkedin_profile_reading")),
            sender=str((inp.get("sender") or {}).get("name") or ""),
            team_confirmation=inp.get("team_confirmation")
            if isinstance(inp.get("team_confirmation"), Mapping)
            else None,
        )
        leads = list(
            s.scalars(
                select(Lead)
                .where(Lead.campaign_company_id == cc.id)
                .order_by(Lead.wave, Lead.created_at, Lead.id)
            )
        )
        prof = Profiler(env)
        fixed: list[str] = []
        order: list[str] = []
        recheck_days = int(dget(ctx.defaults, "freshness.recheck_days") or 14)
        for lead in leads:
            person = s.get(Person, lead.person_id)
            if person is None or person.is_company_contact:
                continue
            existing = dict(person.card or {})
            mine = only_lead is None or lead.id == only_lead.id
            if person.erased_at is not None:
                if mine:
                    base["skipped"].append({"lead_id": lead.id, "reason": "erased"})
                continue
            if lead.state == "do_not_contact" or is_suppressed(s, person_id=person.id):
                if mine and any(k in existing for k in CARD_FIELDS if k not in ("person_id",)):
                    base["deleted"].append(person.id)  # PP-008: a DNC person keeps only the suppression hash
                    base["leads"][person.id] = lead.id
                elif mine:
                    base["skipped"].append({"lead_id": lead.id, "reason": "suppressed_or_do_not_contact"})
                continue
            pin = PersonIn(
                id=person.id,
                name=person.full_name,
                title=person.title,
                company=co.name,
                company_id=co.id,
                wave=lead.wave,
                profile_url=person.profile_url or "",
                lead_id=lead.id,
            )
            if not mine:  # a colleague's stored card: compared (PP-033), never changed
                if existing.get("hooks") is not None and existing.get("decision") == "card":
                    prof.cards[person.id] = existing
                    prof.people[person.id] = pin
                    fixed.append(person.id)
                continue
            built = as_date(existing.get("built_at"))
            if (
                built is not None
                and not inp.get("force")
                and existing.get("card_version")
                and (as_date(inp.get("first_touch_due")) or env.today) - built <= _days(recheck_days)
            ):
                base["skipped"].append({"lead_id": lead.id, "reason": "card_fresh"})
                if existing.get("hooks") is not None:
                    prof.cards[person.id] = existing
                    prof.people[person.id] = pin
                    fixed.append(person.id)
                continue
            if built is not None:
                env.log("recheck", person=person.id, rules=["PP-035"])
            sources, note = self._sources(ctx, s, person, co, lead, inp, env, campaign, base)
            card = prof.build(pin, sources, campaign, reader_note=note)
            if (
                built is not None
                and card.get("escalate_reason") == "identity"
                and existing.get("identity", {}).get("match") in ("confirmed", "probable")
            ):
                base["actions"] += ["recheck", "close_card", "notify_buyer_mapper"]
                base["notify"].append(
                    {"to_agent": "buyer_mapper", "person_id": person.id, "reason": "current_company_changed"}
                )
                card["flags"].append("stale_card")
            base["leads"][person.id] = lead.id
            order.append(person.id)
        extra = prof.colleagues(fixed + order, fixed=set(fixed))
        cards = {pid: prof.cards[pid] for pid in order}
        decisions = [c["decision"] for c in cards.values()]
        out = {
            **base,
            "decision": "profiled",
            "any_escalation": "escalate" in decisions,
            "cards": cards,
            "run_log": env.run_log,
            **extra,
        }
        human = [
            {
                "kind": "manual_review",
                "lead_id": out["leads"].get(pid),
                "reason": f"person_profiler: escalate {c['escalate_reason']} for person {pid} (PP-037)",
            }
            for pid, c in cards.items()
            if c.get("decision") == "escalate"
        ]
        for pid, c in cards.items():
            basis: list[Any] = [trail.rule(x) for x in ("PP-005", "PP-020", "PP-025")]
            for h in c.get("hooks") or []:
                src = str(h.get("source") or "")
                if src[:2] in ("F:", "S:"):
                    basis.append(trail.finding(src[2:]))
            ctx.trail.output(
                "person_card",
                pid,
                intent="what to say to this person, from public facts only",
                based_on=basis,
                person_id=pid,
            )
        return AgentResult(
            output=_jsonable(out), logged_decisions=_decisions(out, company_id=co.id), human_tasks=human
        )

    # ------------------------------------------------------------------ live helpers

    @staticmethod
    def _problem(s: Any, camp: Any) -> str:
        from paralax.db.models import Brief

        brief = s.get(Brief, camp.approved_brief_id) if camp.approved_brief_id else None
        offer = f"{getattr(brief, 'offer', '')} {getattr(brief, 'direction', '')}".lower()
        if "bookkeep" in offer or "accounting" in offer or "vat" in offer:
            return "bookkeeping_errors"
        if "booking" in offer or "appointment" in offer:
            return "booking_delay"
        return "slow_reply"

    def _sources(
        self,
        ctx: AgentContext,
        s: Any,
        person: Any,
        co: Any,
        lead: Any,
        inp: Mapping[str, Any],
        env: Env,
        campaign: Campaign,
        base: dict[str, Any],
    ) -> tuple[list[Src], dict[str, Any]]:
        from sqlalchemy import or_, select

        from paralax.db.models import Finding

        out: list[Src] = []
        given = list((person.card or {}).get("sources") or []) + list(
            ((inp.get("sources_by_person") or {}).get(person.id)) or []
        )
        for i, x in enumerate(given):
            if not isinstance(x, Mapping):
                continue
            y = dict(x)
            y["type"] = BM_TYPES.get(str(y.get("type") or ""), y.get("type"))
            y.setdefault("id", y.get("sid") or f"B{i + 1}")
            y.setdefault("about", "person")
            y["date"] = (
                y.get("date") or y.get("published_at") or (y.get("observed_at") if y.get("kind") else None)
            )
            out.append(to_src(y, person_name=person.full_name))
        rows = s.scalars(
            select(Finding).where(
                Finding.company_id == co.id,
                or_(Finding.person_id == person.id, Finding.person_id.is_(None)),
                Finding.kind.in_(("hook", "public_fact")),
                Finding.source_url != "",
            )
        )
        for f in rows:
            extra = dict(f.extra or {})
            if extra.get("from_card"):
                continue  # our own citation record of a card hook (copywriter.hooks), not a source
            if extra.get("read_via") == "linkedin_profile":
                continue  # a talking point from a LinkedIn read: the read itself comes in below (cache)
            stype = str(extra.get("source_type") or ("company_website" if f.kind == "hook" else ""))
            if not stype:
                continue  # research measurements are the Copywriter's proof, not person hooks
            out.append(
                Src(
                    id=f"F:{f.id}",
                    url=f.source_url,
                    type=stype,
                    about="person" if f.person_id else "company",
                    kind=str(extra.get("post_kind") or ""),
                    date=as_date(extra.get("published_at") or f.observed_at),
                    language=str(extra.get("language") or ""),
                    excerpt=clip15(f.text),
                    via="finding",
                )
            )
        out += self._site_feature_sources(s, co)
        note: dict[str, Any] = {}
        cached = _cached_read(person.card, env, ctx.defaults)
        if person.profile_url and campaign.linkedin_reading and cached:
            # talking_points.collect already read this profile through the budgeted reader: reuse it, so one
            # card never spends two of the account's 50 daily reads (D1)
            env.log("linkedin_read_reused", person=person.id, via=cached["via"], rules=["PP-002"])
            note["account"] = cached["via"]
            out += profile_sources(cached["profile"], url=person.profile_url, via=cached["via"])
        elif person.profile_url and campaign.linkedin_reading:
            profile, via = self._read_linkedin(ctx, person, lead, env, base)
            if profile:
                note["account"] = via
                out += profile_sources(profile, url=person.profile_url, via=via)
        elif person.profile_url:
            env.log("not_read", person=person.id, reason="linkedin_profile_reading_off", rules=["PP-002"])
        return out, note

    @staticmethod
    def _site_feature_sources(s: Any, co: Any) -> list[Src]:
        """A thin card still gets one honest, company-level line: something our own website check FOUND on
        the company's site (a WhatsApp link, a live chat, online booking, a contact form). Only what is
        present: an absent feature would read as a criticism, and the research RESULT (a reply time) is
        never used here, because message 1 must not state it (CW-012). Sourced to our check, dated by it,
        labelled so it is not mistaken for company news."""
        from sqlalchemy import select

        from paralax.db.models import Finding

        newest: dict[str, Any] = {}
        for f in s.scalars(
            select(Finding)
            .where(
                Finding.company_id == co.id,
                Finding.method == "website_check",
                Finding.kind == "measured",
                Finding.metric_key.in_(tuple(SITE_FEATURES)),
                Finding.source_url != "",
            )
            .order_by(Finding.observed_at)
        ):
            newest[f.metric_key] = f  # oldest first: the newest check wins
        out: list[Src] = []
        present = [m for m, f in newest.items() if f.value_num == 1.0]
        absent = [m for m, f in newest.items() if f.value_num != 1.0]
        if len(present) == 1 and absent:
            # P5 (owner, 30 Nov 2026): "the only way in we found" is an insight a lone present feature is not.
            # Neutral by construction: what we found, on the pages we checked; never "you have no ...".
            f = newest[present[0]]
            out.append(
                Src(
                    id=f"S:{f.id}",
                    url=f.source_url,
                    type="company_website",
                    about="company",
                    date=as_date(f.observed_at),
                    excerpt=clip15(
                        f"on the pages we checked, {SITE_FEATURES[present[0]]} was the only way in"
                    ),
                    via="finding",
                    extra={"site_feature": True, "only_option": True},
                )
            )
            return out
        for metric, f in newest.items():
            if f.value_num != 1.0:
                continue  # not found on the pages checked: never turned into a hook on its own
            out.append(
                Src(
                    id=f"S:{f.id}",
                    url=f.source_url,
                    type="company_website",
                    about="company",
                    date=as_date(f.observed_at),
                    excerpt=clip15(f"its website offers {SITE_FEATURES[metric]}"),
                    via="finding",
                    extra={"site_feature": True},
                )
            )
        return out

    def _read_linkedin(
        self, ctx: AgentContext, person: Any, lead: Any, env: Env, base: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """PP-002 (locked): Unipile (the registry's budgeted reader) first, one profile, notify off; Apify
        only when
        Unipile can't get the profile AND the registry allows it (an approved Gate 4 decision); a used-up cap
        means wait for tomorrow, never Apify."""
        from paralax.adapters.capabilities.linkedin_profile import BudgetedProfileReader
        from paralax.adapters.impl._common import AdapterNotConfigured
        from paralax.orchestrator.linkedin_budget import ProfileReadRefused

        readers: list[tuple[str, Any]] = []
        try:
            primary = ctx.adapters["linkedin_profile"]
            readers.append(
                (
                    str(getattr(primary, "implementation", "") or getattr(primary, "name", "") or "unipile"),
                    primary,
                )
            )
        except (KeyError, AdapterNotConfigured) as exc:
            env.log("linkedin_not_read", person=person.id, reason=str(exc)[:120], rules=["PP-002"])
            return None, ""
        if readers[0][0] != "apify" and ctx.session is not None and ctx.campaign_id:
            try:
                from paralax.adapters.registry import get_adapter

                fallback = get_adapter(
                    "linkedin_profile",
                    "apify",
                    session=ctx.session,
                    campaign_id=ctx.campaign_id,
                    clock=ctx.clock,
                )
                readers.append(("apify", trail.traced(fallback, "linkedin_profile", ctx.trail)))
            except AdapterNotConfigured:
                pass  # no approved Apify decision: wait for the cap instead
        for name, reader in readers:
            env.log(
                "linkedin_lookup",
                person=person.id,
                via=name,
                notify=False,
                one_at_a_time=True,
                rules=["PP-002"],
            )
            try:
                with ctx.trail.because(trail.option("linkedin_profile_reading", True), trail.rule("PP-002")):
                    if isinstance(reader, BudgetedProfileReader):
                        got = reader.read_profile(
                            person.profile_url, agent=AGENT, lead_id=lead.id, sn_gap=SN_GAP, job_id=ctx.job_id
                        )
                    else:
                        got = reader.read_profile("", person.profile_url)
            except ProfileReadRefused as exc:
                env.log(
                    "linkedin_read_refused", person=person.id, via=name, reason=exc.reason, rules=["PP-002"]
                )
                if exc.reason in WAIT_REASONS:
                    base["deferred"].append({"person_id": person.id, "reason": exc.reason})
                    return None, ""
                continue
            except Exception as exc:  # noqa: BLE001 - a failed read is logged, the card is built without it
                env.log("linkedin_read_error", person=person.id, via=name, error=type(exc).__name__)
                continue
            if got:
                return dict(got), name
        return None, ""


SITE_FEATURES = {
    "whatsapp_click_to_chat": "a WhatsApp click-to-chat link",
    "live_chat_widget": "a live-chat widget",
    "online_booking": "online booking",
    "contact_form": "a contact form",
}


def _cached_read(card: Mapping[str, Any] | None, env: Env, d: Any) -> dict[str, Any] | None:
    """A LinkedIn read cached on the card by ``talking_points.collect`` (minimised; younger than
    ``freshness.recheck_days``), or None."""
    cache = (card or {}).get("linkedin_read")
    if not isinstance(cache, Mapping) or not isinstance(cache.get("profile"), Mapping):
        return None
    try:
        read_at = datetime.fromisoformat(str(cache.get("read_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if read_at.tzinfo is None:
        from datetime import UTC

        read_at = read_at.replace(tzinfo=UTC)
    if env.now - read_at > _days(int(dget(d, "freshness.recheck_days") or 14)) or read_at > env.now:
        return None
    return {"via": str(cache.get("via") or "unipile"), "profile": dict(cache["profile"])}


def _days(n: int) -> Any:
    from datetime import timedelta

    return timedelta(days=n)
