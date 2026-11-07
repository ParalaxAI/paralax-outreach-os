# Week 1 design spec (7-day build)

Status: approved plan → this spec. Short by design (decision #19). Source of truth for *what* agents do: SOP V3 + `docs/PROJECT_CONTEXT.md`. Plan: `docs/BUILD_PLAN_7_DAYS.md`.

## 1. Goal and scope

- **Day 2 MVP:** one email campaign, end to end, on real UAE companies: list → findings → report → messages → sample approved → sent → replies visible.
- **Day 7:** all three channels, all 12 agents at a working level, approvals including agent decisions, a KPI dashboard and a Sheets export, running 24/7 on a VPS.
- **Week 1 is a working level, not depth.** Deferred items are in the plan (§3, "Deferred").

## 2. Architecture

```
Dashboard (FastAPI + Jinja, plain forms)  ──►  services/ (brief, approvals, decisions)
        │                                              │
        ▼                                              ▼
Orchestrator: DB job queue ─ worker(s) ─ scheduler ─ watchdog ─ outbox
        │            handlers call agents; agents return results; orchestrator is the single writer
        ▼
Agents 1–12 (agents/<name>/: agent.py, defaults.yaml, playbook/, testset/, kpis.py)
        │  only through adapters
        ▼
Adapters (capabilities/ + impl/; fake for every capability; metered into adapter_calls)
        │
Gates (orchestrator/gates/) run inside the send transaction, before any provider call
DB: SQLite (WAL) on the laptop until Docker is ready → Postgres on the VPS (same SQLAlchemy models + Alembic)
```

**Invariants**
- All times are UTC in the DB and shown in the campaign's time zone.
- Lead state changes only through `db.events.transition_lead`, and every change writes an event.
- A send happens only via `orchestrator.outbox.send_via_outbox`, after `run_send_gates` allows it. An unknown outcome is never resent.
- Inbound messages are accepted only on our own threads and contact points. Chats on a shared Unipile account (DubiCars) are never adopted.
- Secrets live only in `.env`. Logs are redacted.

## 3. Data model

44 tables, defined in `src/paralax/db/models/`, initial migration `20261108_…_initial_schema`. Groups:
- accounts and pools
- campaigns, briefs and the offer allow-list
- market (companies, campaign_companies, people, leads, contact_points)
- evidence (findings, evidence, reports)
- messages (sequences, batches, messages, message_claims, send_attempts, threads, foreign_threads)
- control (events, approvals, decision_log, decisions, policies, human_tasks, handover_checks, suppressions, erasure_requests, compliance_packs, alerts)
- ops (jobs, heartbeats, kill_switches, adapter_bindings, adapter_calls)
- KPIs and training

## 4. Gates (run in order, all evaluated, any block stops the send; each block → `gate.blocked` event)

| # | Gate | Locked rules (no agent can change them) | Defaults (changeable through Gate 4) |
|---|---|---|---|
| 1 | Approvals | brief approved; company in the approved target list; batch sample released; agent qualified (day 6) | sample size 10% (min 5, max 25) |
| 2 | Do-not-contact | suppressions (person, contact hash, company, domain); a block or report suppresses the person everywhere; terminal lead states; company reply lock; brief do-not-target; allowed channels | |
| 3 | Evidence | every prospect claim → a finding for this company/person, sourced, timestamped, not stale; estimates labelled; every number matches a cited finding or the **offer allow-list**; a prospect claim using an allow-listed number still needs a finding | |
| 4 | Channel health | platform-reported limits (hard); account and pool status; kill switches; never continue a banned account's threads; a complaint spike pauses the pool | per-account and per-domain volumes (adaptive: lowered automatically, raised only through Gate 4) |
| 5 | Target verification | verified contact of this person and company; thread belongs to this lead; **fails closed** | |
| 6 | Content | proof before pitch; message 1 has no links and no booking ask; names correct; no other campaign company named; unique within the company; no empty fields | <60 words chat / <80 email (opt-out line excluded); one question at the end; no price in message 1; banned phrases |
| 7 | Decisions | non-default actions need an approved decision or policy | |
| 8 | Compliance | country = company location → phone region → email ccTLD; **no pack = blocked**; opt-out line in every message; allowed hours; sender identification; WhatsApp and LinkedIn platform checks (below) | |

## 5. UAE compliance pack v1 (provisional; needs legal review before scaling volume)

**Allowed hours: Monday–Friday 09:00–18:00 Asia/Dubai.**
- This is the conservative intersection of:
  - Cabinet Resolution 56/2024 on telemarketing: calls 09:00–18:00, and TDRA Do-Not-Call Registry checks for phone channels ([Clyde & Co](https://www.clydeco.com/en/insights/2024/07/uae-tightens-telemarketing-regulations-what-you-ne), [Al Tamimi](https://tamimi.com/news/new-uae-telemarketing-regulations-what-you-need-to-know), [official text](https://uaelegislation.gov.ae/en/legislations/2519/download)).
  - TDRA guidance on unsolicited electronic marketing: promotional messages reportedly 07:00–21:00 with a mandatory opt-out ([Telerivet](https://www.telerivet.com/blog/uae-sms-compliance-tdra-ad-prefix), [Unifonic](https://www.unifonic.com/en/resources/navigating-uaes-sms-compliance-landscape-a-guide-for-businesses)). These are secondary sources and must be verified.
- The hours live in the pack's rules dict, so they can be changed after review.

**Opt-out in every message:**
- English: "Reply STOP to opt out."
- Arabic: "للإلغاء، أرسل STOP."
- Text only, so message 1 stays link-free.
- Inbound STOP or unsubscribe, in English or Arabic → suppressed on every channel immediately.

**PDPL:**
- lawful-basis note per campaign
- data minimisation
- erasure on request (scrub personal data, keep a hashed suppression entry)
- personal data of non-repliers erased after 6 months

**WhatsApp:**
- the number is live on WhatsApp
- **first touch only to publicly listed business numbers**
- one-to-one only
- message 1 text only
- at most 2 unanswered outbound messages
- never a founder's personal line
- blocks and reports rest the number and suppress the person

**LinkedIn:**
- the platform invite limit is hard
- the note has no link and no pitch
- message only after they accept
- rest the account on any warning
- no scraping through sender accounts

## 6. Agents (week-1 working level)

**Contract:** `run(ctx, input) → AgentResult`. The result holds output, proposed transitions, findings, proposed decisions and cost.
- Inside, the agent runs an LLM loop with budgets.
- Each agent's defaults live in `defaults.yaml`.
- A departure from a default becomes a `Decision` and a Gate 4 approval.
- Every choice goes in `decision_log`.

**Day by day:**

| Day | Agents |
|---|---|
| 2 | Market Mapper (Google Places for the list), Qualifier, Proxy Researcher (reviews scraper: Apify/Outscraper; website and booking checks), Report Builder, Copywriter (full research sprint) |

**Every agent is built on its own research-based knowledge base** (`agents/<agent>/playbook/` with PLAYBOOK.md, SOURCES.md and CHANGELOG.md, plus defaults.yaml, examples/ and testset/). A research subagent produces it the day before the agent is built, in parallel with the build. Only test-set size and judge calibration are deferred.
| 4 | Buyer Mapper, Contact Finder, Person Profiler, Channel Strategist |
| 5 | Conversation Manager |
| 6 | Analyst; WhatsApp mystery-shop proxy |

## 7. Testing

- **Unit, integration and web tests**, with `tests/guardrails/` (marker `guardrail`): one red test per locked rule. It must pass every day.
- **Crash tests:**
  - a worker killed mid-job
  - a crash between the outbox intent and the send → never resent
- **Before any real prospect is messaged:** a half-day safety check (guardrail suite plus red-team sends to our seed inboxes). This check is never shortened.
