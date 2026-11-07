# Paralax Outreach OS: 7-day build plan (Rev 5, 8 Nov 2026)

## Context

We're building the 12-agent outreach system defined in the SOP (V3) and `PROJECT_CONTEXT.md` (decisions #1–19). One Direction Brief becomes evidence-led, one-to-one outreach on email, WhatsApp and LinkedIn, then booked meetings.

**Timeline (#19):**
- **MVP by end of day 2:** one full email campaign on real UAE companies.
- **By end of day 7:** all channels, all 12 agents at a working level, approvals including agent decisions, a KPI dashboard, running on a VPS.

**Kept intact, so nothing needs a rewrite after week 1:**
- adapters, gates and the DB design
- the agent contract and decision proposals (Gate 4)
- account pools
- every safety gate, from day 1
- decisions #14–18

`Desktop/Paralax Outreach OS` (empty) becomes the repo. DubiCars stays read-only.

**Way of working:**
- Large chunks, with parallel subagents for independent agents and adapters.
- Tests written alongside the code; the **guardrail suite must pass every day**.
- A demo at the end of each day instead of approval stops.
- I only stop to ask when truly blocked.
- Each day starts with a list of what I need from you.

---

## 1. Risks I need you to see before we start

1. **Cold WhatsApp vs WhatsApp's own policy.**
   - Meta's WhatsApp Business policy expects people to have opted in before a business messages them. Cold first-touch to personal mobiles is the most likely way to get numbers banned. DubiCars messaged dealers' *published business* numbers, which is much safer.
   - **I'll enforce:** first-touch WhatsApp only to numbers the company **publicly lists for enquiries** (website, Google Maps, listing sites). Personal mobiles from contact finders are used only after the person has engaged on another channel. This rule lives in the compliance pack, and an agent can propose exceptions through Gate 4.
2. **LinkedIn automation vs LinkedIn's terms.**
   - LinkedIn's User Agreement forbids software that automates activity, so automating it via Unipile carries account-restriction risk.
   - **I'll enforce:** human pacing with jitter; LinkedIn's own invite limit (reported by the adapter) as the hard limit; connection notes with no pitch and no link; message only after they accept; no profile scraping through our sender accounts; stop and rest the account at the first restriction warning.
3. **The day-2 MVP depends on things only you can set up** (§6, day 1–2 list): pre-warmed inboxes with DNS, an email-verifier key, a company data source, and an OpenAI key. Without them, day 2 runs against a test inbox instead of real prospects.
4. **Gaps in the day-2 contact data.**
   - Buyer Mapper and Contact Finder are day 4, so the MVP campaign writes to **company-level public addresses** (info@, sales@, from the website or Maps) that pass the verifier.
   - "Verified contacts only" is locked, so the **email verifier moves to day 2**.
   - Named decision makers start on day 4.
5. **Every agent is built on research from week 1** (Rev 6). A separate research subagent produces each agent's cited knowledge base the day before that agent is built (the Copywriter on days 1–2), in parallel with the build, so no days are added. What stays deferred is test-set **size** and judge calibration, not the research.
6. **UAE law.**
   - The compliance pack is our reading of PDPL, the TDRA marketing rules and platform policies, not legal advice.
   - Exact TDRA allowed hours and rules get researched and cited on day 1. Phone numbers will also be checked against the UAE Do-Not-Call Registry once calls are added.
   - A lawyer's review stays on the after-week-1 list. **I recommend it before scaling volume.**

---

## 2. Architecture (unchanged in structure; built thin in week 1)

**Stack (#17)**
- Python 3.14 (3.13 fallback, checked on day 1), uv
- FastAPI + Jinja + HTMX
- SQLAlchemy 2 + Alembic, Pydantic v2
- Playwright, httpx, pytest + Hypothesis, ruff, gitleaks
- Docker Compose (`db`, `web`, `worker`, `scheduler`)
- **Database:** Postgres in Docker if Docker Desktop works on day 1. **Otherwise SQLite through SQLAlchemy** (WAL mode, one worker, `BEGIN IMMEDIATE` claims), switching to Postgres on the VPS on day 7. All SQL goes through SQLAlchemy, and the queue claim has a Postgres path (`SKIP LOCKED`) and a SQLite path behind one function, both covered by the same tests.

**Repo**

```
docs/   PROJECT_CONTEXT.md (copied from ScraperForClients on day 1), SOP snapshot, specs/week1-design.md, runbook.md
src/paralax/
  core/          config (.env), clock, logging with secret redaction, version
  db/            models, repositories, Alembic migrations
  domain/        pure logic: lead_states, suppression, evidence, checklist, volumes, normalize
  orchestrator/  queue, worker, reaper, scheduler, outbox, pipeline, gates/, watchdog
  compliance/    base.py + uae.py (rule packs per country)
  agents/        base.py, registry.py, handover.py, 01_market_mapper/ … 12_analyst/
                 (each: agent.py, kpis.py, acceptance.py, playbook/, defaults.yaml, examples/, testset/)
  adapters/      capabilities/ (llm, places, web_fetch, reviews, email_sender, inbox, email_verifier,
                 unipile_whatsapp, unipile_linkedin, people_finder, calendar, notifier, blob_store, sheet_export)
                 impl/ (fakes for all, plus real ones), middleware (timeouts, retry, metering, redaction)
  training/      eval runner, hard checks, LLM judge (basic)
  web/           routes, templates, static (htmx, css)
  cli.py
tests/  unit/ integration/ guardrails/ e2e/
```

**Data model** (built on day 1; a table gets filled on the day its agent lands)
- **People and accounts:** users; account_pools, sending_domains, sending_accounts (adaptive `current_daily_volume`, `platform_limit`, health, risk, status including resting and banned); capacity_plans
- **Campaigns:** campaigns (tz, target_countries, send_windows); briefs (versioned); number_allowlist (from the approved brief and offer)
- **Market and people:** industries, companies (with **country and location**), campaign_companies (priority, scores, owner, company_lock), people, leads (person × campaign; state, wave, buying_role), contact_points (verified status and source; `publicly_listed` flag for WhatsApp)
- **Evidence:** findings (kind, method, metric, value, source_url, observed_at), evidence (blobs and snapshots), reports
- **Messages:** sequences (the plan as data), message_batches, messages, message_claims (finding_id or `source=offer`), send_attempts (outbox), threads
- **Control:** events (append-only), approvals (brief | target_list | message_sample | decision | escalation), decision_log, decisions (Gate 4), policies (approved defaults), human_tasks, handover_checks, suppressions (salted hash, never deleted), erasure_requests, compliance_packs, alerts
- **Running the system:** jobs, heartbeats, kill_switches, adapter_bindings, adapter_calls
- **KPIs and training:** kpi_definitions, kpi_snapshots, playbook_versions, eval_runs

**Orchestrator**
- **Durable DB queue:** idempotency keys, leases plus a reaper, retry with backoff. A `ChannelProblem` requeues the job without using up an attempt and pauses the account. A 4xx error fails only that job.
- **A state change and the next job commit together.**
- **Outbox sends:** intent → send → result. If the result is unknown, the attempt is checked against the provider, **never blindly resent**.
- **Lead-state machine:** the full SOP transition table (New … Won, Lost, Cold, DNC). Code defines what is legal; *when* it happens comes from each lead's plan.
- **Company lock:** any reply at a company pauses everyone there.
- **Scheduler:** single instance. It plans sends per account from the adaptive volume, the platform limit, the send window ∩ the country pack's allowed hours, and jitter. It never catches up in a burst after downtime.

**Gates.** Every send passes all of them inside the send transaction. Each block writes an event.
1. **Approvals:** brief approved; company in the approved target-list snapshot; batch sample approved; agent qualified (day 6+).
2. **Do-not-contact:** suppressions (person, contact, company, domain); terminal states; company lock; brief do-not-target list. A block or report from a person suppresses them everywhere.
3. **Evidence:** every prospect claim cites a finding. Every number matches a cited finding **or the offer allow-list**. A prospect claim that uses an allow-listed number still needs a finding.
4. **Channel health:**
   - an active, non-resting account
   - under its adaptive volume
   - **under the platform-reported limit (hard)**
   - kill switches off
   - a banned account's threads are never continued elsewhere
   - a pool-wide complaint spike sets the pool to `paused_for_review`, with no pool growth
5. **Target verification:** the recipient is the lead's **verified** contact for this person and company, and platform thread references match. **It fails closed.**
6. **Content:**
   - **Locked:** proof before pitch; message 1 has no links and no booking ask; names correct; unique within the company; no empty fields.
   - **Defaults:** word limits, one question, banned phrases. Changeable through Gate 4.
7. **Decisions (Gate 4):** any non-default action needs an approved decision or policy covering its scope.
8. **Compliance (UAE pack first):**
   - **Country:** from the **company's location first**; fallback is phone country code, then email ccTLD. No pack → blocked.
   - **Every message:** an opt-out line ("Reply STOP to opt out", plus Arabic for Arabic messages; text only in message 1); TDRA allowed hours; sender identification.
   - **Inbound:** STOP, unsubscribe and the Arabic equivalents → suppressed on every channel at once.
   - **PDPL:** a lawful-basis record per campaign; data minimisation; erasure; the 6-month retention job.
   - **Concrete platform checks:**
     - *WhatsApp:* the number is verified live on WhatsApp; first touch only to publicly listed business numbers; one-to-one only, never broadcast; message 1 is text only; at most one unanswered follow-up before a reply (default); blocks and reports rest the number and suppress the person; never a founder's personal line.
     - *LinkedIn:* within LinkedIn's own invite limit; human pacing; note with no pitch or link; message only after they accept; rest the account on any warning; no scraping via sender accounts.

**Adapters:** one Protocol per capability, with a fake for each. Bindings are set per campaign in the DB. Every call is metered (cost and success). Contract tests run on the fakes now and on the real implementations as they arrive.

**Agents:**
- `run(ctx, input) → AgentResult` (output, proposed transitions, findings, proposed decisions, cost).
- Internally an LLM reasoning loop with step, token and cost budgets, working through adapters only. The orchestrator is the single writer.
- Each agent declares `defaults.yaml` and its capability toolbox. A non-default choice becomes a `decisions` row and a Gate 4 approval. You can approve per item, per batch, or as a campaign or global policy.
- Every decision goes in `decision_log`.

**Alerts (#15):** a dashboard alert centre, plus a Gmail app-password email for critical alerts (banned or suspended or at-risk account, worker down, sending paused, stale version). Repeats are grouped. The alert account is never a sending account.

**Dashboard (minimal):**
- login (argon2 + CSRF; TOTP deferred)
- brief form
- **approvals** (brief, target list, message samples, **agent decisions**, escalations)
- leads + timeline
- **reply inbox**
- KPI cards
- sending accounts and pools
- a small health/alerts strip with versions and kill switches

---

## 3. Day by day

Each day ends with: the guardrail suite green, an updated runbook, and a demo to you (screenshots plus a short note).

**Day 1: Core and safety**
- **Do:**
  - repo, private GitHub repo, CI, gitleaks
  - copy the updated `PROJECT_CONTEXT.md` into `docs/`
  - the short week spec (`docs/specs/2026-11-xx-week1-design.md`)
  - Python 3.14 library check
  - DB (Postgres or the SQLite fallback) and migrations for the full model
  - queue, worker, reaper, scheduler skeleton, outbox
  - lead-state machine
  - **gates 1, 2, 3, 5 and 8's opt-out and inbound-STOP checks**
  - login, brief form (with offer allow-list extraction), approvals page
  - Gmail alert notifier, events and timeline
- **Parallel subagents:** (a) DB + queue + state machine; (b) gates + guardrail tests; (c) web (login, brief, approvals) + notifier.
- **Done when:** a brief is entered and approved; a stub lead moves through every state; a suppressed lead is blocked; a "worker down" alert arrives by email.

**Day 2: MVP email campaign**
- **Do:**
  - **Market Mapper:** a companies source (Google Places API, Apify Maps or an equivalent), plus website fetch.
  - **Qualifier:** size and intent signals, with evidence per score.
  - **Proxy Researcher:** Google reviews (themes and response stats) through the **reviews adapter, backed by a reviews scraper** (Apify Google Maps Reviews or Outscraper). Google Places only returns 5 reviews per place, so **Places supplies the company list only**. Plus website and booking-flow checks (reply-channel presence, form response, booking availability). All with stored evidence.
  - **Report Builder:** a one-page HTML report per company, plus an industry view.
  - **Copywriter:** built on the full research sprint from days 1–2 (cited playbook, human-messaging and humanizer playbooks, examples, test set, all finished before the first real send); messages carry `message_claims`.
  - **Email verifier adapter** (moved up from day 4).
  - **SMTP sender over pre-warmed inboxes** with pool rotation and adaptive volume.
  - **IMAP reply inbox** into threads.
  - Approval pages for the target list and message samples.
- **Midday safety check (half day, before any real send):**
  - Run the guardrail suite plus manual red-team sends to our own seed inboxes: suppression, opt-out, evidence with the allow-list, target verification, compliance hours and opt-out line, the outbox crash test.
  - **Real prospects are messaged only after this passes and you approve the target list and the sample.**
  - **The safety check is never shortened to hit day 2.** If day 2 runs long, the first real send moves to **day 3 morning**, and day 2 ends with the full campaign run against our seed inboxes.
- **Parallel subagents:** (a) Market Mapper + Qualifier; (b) Proxy Researcher + Report Builder; (c) Copywriter; (d) email sender, verifier and inbox.
- **Done when:** list → findings → report → messages → you approve the sample → a small batch goes out to real UAE companies → replies appear in the inbox.

**Day 3: WhatsApp + LinkedIn, account pools**
- **Do:**
  - Port the Unipile client (`dubicars/unipile.py`, with injectable transport) into WhatsApp and LinkedIn adapters.
  - Fail-closed target reference checks (fixing the DubiCars `other_car` fail-open).
  - Pools across all channels: rotation; adaptive volumes (throttle on risk, raise through Gate 4); platform limits reported by the adapters; health checks (bounces, blocks, delivery drops, subscription status); resting; the complaint-spike pause.
  - The concrete WhatsApp and LinkedIn compliance checks.
  - Inbound capture from both channels.
  - **Shared Unipile account with DubiCars.** The same Unipile account and Ronit's WhatsApp number carry the DubiCars dealer chats. You stop the DubiCars agent before day 3, but its chats stay on the account.
    - **Inbound is filtered by our own records, never by "everything on the account":** a chat is picked up only if its provider thread id is in our `threads` table, or the sender matches one of **our own leads' contact points** *and* we sent to that contact first.
    - Every other chat is **ignored**: not stored, not classified, never answered. That includes all DubiCars dealer conversations.
    - On first connect, the existing chat ids are recorded as `foreign_threads` so they can never be adopted later.
    - This filter is covered by guardrail tests: a DubiCars-style dealer chat on the same account gets no reply and no record.
    - Outbound target verification also refuses any thread id that isn't ours.
- **Done when:**
  - sends work on all three channels with rotation and automatic throttling
  - every WhatsApp and LinkedIn guardrail test passes
  - a test inbound from a non-lead chat on the shared account is ignored

**Day 4: Reach prep**
- **Do:**
  - **Buyer Mapper:** every relevant person, SOP waves, relevance and confidence; read-only, human-paced.
  - **Contact Finder:** adapters plus the verifier; publicly listed numbers are flagged.
  - **Person Profiler:** cards with 2+ sourced hooks.
  - **Channel Strategist:** a channel plan per person, stored as data.
  - The Copywriter is upgraded to use person cards (wave-specific messages).
- **Parallel subagents:** one per agent.
- **Done when:** verified contacts, person cards with sourced hooks, and a channel plan for each person.

**Day 5: Convert + decisions + full compliance**
- **Do:**
  - **Conversation Manager:** reply classification (strong model, explicit rules, ported DubiCars handoff logic); replies as fast as possible; follow-up plans (SOP cadence as the default); booking link (Cal.com or Calendly adapter); escalations to human tasks; a stop rule.
  - **Gate 4 end to end:** proposals, approve per item or batch, approved defaults and policies.
  - The full UAE compliance pack: TDRA hours and PDPL records.
  - The 6-month retention job.
- **Done when:**
  - replies are classified and answered or escalated
  - a proposal waits for approval and the work resumes on approval
  - UAE checks are enforced and tested

**Day 6: Analyst, KPIs, training, mystery-shop**
- **Do:**
  - **Analyst:** KPI cards for all 12 agents, traceable to events; result-triggered reviews (a KPI miss or enough outcomes) that name the weakest agent and propose one change.
  - Decision-quality KPIs.
  - **Training harness:** runs every agent's research-built test set (each research sprint delivers one; the Copywriter's has ≥30 cases, and the reply classifier gets ~30 labelled chats starting from DubiCars), with pass scores. Unqualified agents are blocked from live jobs.
  - **Google Sheets export (values only, existing service-account approach, ported from `gsheet.py`):** tabs for leads, findings and verdicts, pushed on demand and on a schedule; the DB stays the source of truth; you share the sheet with the service account as Editor.
  - **WhatsApp mystery-shop proxy:** archetype scripts; proxy conduct guardrails (no named person; truthful "are you a bot?" then hand over; stop rule; time budget; never pay, book or negotiate); working-hours latency, ported from `analysis.py`.
- **Done when:** KPIs are visible and traceable, the agents are gated by their test sets, and one mystery-shop run produces findings.

**Day 7: Harden and deploy**
- **Do:**
  - crash/restart tests (kill a worker mid-job and mid-send → no duplicates)
  - the full guardrail suite
  - VPS: Docker Compose, Postgres (data migrated from SQLite if we used it), Caddy HTTPS, nightly `pg_dump`, version stamps and stale-worker alerts
  - the runbook
  - the demo
- **Done when:** it runs 24/7 on the server, the guardrail suite is green, and the laptop isn't needed.

**Research track (Rev 6, runs in parallel with the build; no days added).** Each agent's knowledge base lives in its own versioned folder (`src/paralax/agents/<agent>/playbook/` with `PLAYBOOK.md` (cited, checkable rules), `SOURCES.md`, `CHANGELOG.md`), plus `defaults.yaml`, `examples/` and `testset/`. Numbers are verified from primary sources. Each sprint runs the day before its agent is built:

| Research runs | For agents built on | Agents and topics |
|---|---|---|
| Day 1 → before the first real send | Day 2 | **Copywriter (full sprint):** Loewenstein, Cialdini, Challenger, SPIN, Gap Selling, HBR lead response, JOLT, prospect theory, Voss, cold-email reply studies; plus the human-messaging and humanizer playbooks |
| Day 1 | Day 2 | Market Mapper (market mapping, coverage, Places API, dedupe); Qualifier (ICP, intent scoring, lead-scoring research); Proxy Researcher (mystery-shopping standards, speed-to-lead, review analysis, website/booking audits); Report Builder (benchmark reporting) |
| Day 2 | Day 3 | Channel Operators (email deliverability and authentication, WhatsApp Business and LinkedIn policies, account-health signals) |
| Day 3 | Day 4 | Buyer Mapper (buying committees, roles), Contact Finder (verification methods), Person Profiler (personalisation research), Channel Strategist (channel economics) |
| Day 4 | Day 5 | Conversation Manager (SPIN, Voss, objection handling, reply classification, speed-to-lead) |
| Day 5 | Day 6 | Analyst (experiment design, small-sample statistics, sequential testing); mystery-shop scripts for the proxy |

**Deferred to after week 1 (depth, not structure):**
- larger per-agent test sets, plus LLM-judge calibration (≥80% agreement)
- larger Arabic test sets
- tool bake-offs
- TOTP, restore drills
- lawyer review of the UAE pack
- more proxy methods
- the experiment framework at full depth
- Excel export (Sheets ships on day 6)

---

## 4. What I need from you

**Before or on day 1:**
- **Docker Desktop installed** (or I fall back to SQLite).
- **`OPENAI_API_KEY`** in `.env` (OpenAI as primary; Gemini and Claude keys are optional fallbacks).
- **The alert Gmail account and its app password**, plus the recipient addresses, in `.env`.
- A **real test brief**: direction, offer (with the numbers you're happy to claim, e.g. "under 2 minutes"), UAE, a dated goal, limits.

**By the morning of day 2 (the MVP is blocked without these):**
- **Pre-warmed inboxes and sending domains:** a provider (Mailforge/Infraforge, Zapmail or Maildoso), SMTP/IMAP credentials in `.env`, SPF/DKIM/DMARC passing. If you want, I'll compare plans first and post a cost proposal on day 1.
- **An email-verifier key** (NeverBounce or ZeroBounce).
- **A Google Places API key** (company list) **and an Apify or Outscraper key** (the Google Maps reviews scraper for the Proxy Researcher).
- **Time from you for the Gate 2 (target list) and Gate 3 (sample) approvals** after the midday safety check.

**By day 3:** Unipile active (no trial reuse) with team WhatsApp numbers and LinkedIn accounts connected. **Stop the DubiCars agent first** (it shares the Unipile account and Ronit's number).

**By day 5:** a Cal.com or Calendly booking link.

**By day 6:** the Google Sheet link, shared as Editor with the service account (key path in `.env` as `GOOGLE_SERVICE_ACCOUNT_FILE`).

**By day 7:** a VPS (≈$10–25/month; Hetzner or DigitalOcean) with SSH access, and a domain or subdomain for HTTPS.

---

## 5. Verification (checked daily; the full run on day 7)

- `pytest`: unit, integration, guardrail and e2e. The guardrail suite covers every locked rule:
  - suppression and STOP
  - evidence with the allow-list
  - target verification (fails closed)
  - platform limits, banned-account threads, the complaint-spike pause
  - an unapproved volume raise or decision
  - the compliance pack (missing opt-out, outside hours, no pack for the country, a non-public WhatsApp first touch)
  - an unqualified agent
  - kill switches, the reply lock
- **Crash tests:** kill the worker mid-job and mid-send → the job resumes, with no duplicate send.
- **Daily demo path:** brief → approve → agents → target list approval → sample approval → send (seed inboxes, then real prospects from day 2) → reply in the inbox → the timeline shows every step and gate block → KPIs update.
- **Alerts:** stopping the worker sends a "worker down" email and shows a dashboard banner.
- **Day 7:** the same demo path on the VPS over HTTPS with the laptop off.

After you approve this plan: Day 1 starts with the "what I need from you" list, then the build.
