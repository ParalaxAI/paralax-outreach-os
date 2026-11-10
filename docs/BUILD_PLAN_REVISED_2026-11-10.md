# Revised build plan: WhatsApp first (10 Nov 2026)

Owner decision of 10 Nov 2026: restructure the rest of the 7-day plan so the complete WhatsApp outreach system works end to end today. Nothing from the original plan (`docs/BUILD_PLAN_7_DAYS.md`) is dropped. Every remaining item is either done, moved to a named day, or flagged below.

## Where we are (checked against the repo, 10 Nov)

- **Built on test data:** Market Mapper, Qualifier, Proxy Researcher, Report Builder, Copywriter, Channel Operators. They cover the email path end to end; WhatsApp and LinkedIn sending, chat replies, account health and the Accounts page were added on Day 3.
- **Research done, no agent code:** Buyer Mapper, Contact Finder, Person Profiler, Channel Strategist.
- **Not started:** Conversation Manager and Analyst (no research yet).
- **Not built yet in the orchestrator:**
  - **Send planning** (`Scheduler.plan_sends` is still a stub). Today a send is queued per message as soon as its batch is released. Spreading sends with random gaps across the day is not built yet.
  - **Webhooks** for incoming messages. Replies are polled once a minute.

## What is realistic today, honestly

**Our quality bar for an agent:** a cited playbook, SOURCES.md, defaults.yaml, examples, a test set, and `paralax eval` passing.

**The real-model part of that bar can't be met today by any agent.** `paralax eval` with the real model needs `OPENAI_API_KEY`, which isn't set. Every new agent will pass its test set on the test model; the real-model eval waits for the key, as it already does for the five built agents. Live jobs stay blocked until then.

**Building all six missing agents today is not achievable to that bar.** Conversation Manager and Analyst still need their research sprint (a cited knowledge base), and a research sprint plus a careful build is most of a day per agent.

**What WhatsApp actually needs**, in the order the pieces are used:

| Step | Agent | Status |
|---|---|---|
| 1 | Market Mapper → Qualifier → Proxy Researcher → Report Builder | built |
| 2 | **Contact Finder**: verified WhatsApp numbers, with source and date | research done, build today |
| 3 | Copywriter (WhatsApp channel) | built |
| 4 | Approvals → batch send through the 8 gates and the outbox | built; batch pacing to add |
| 5 | Channel Operators: pool, caps, health | built; WhatsApp-specific signals to add |
| 6 | **Conversation Manager**: read every reply, STOP everywhere, complaint/block signals, pause the company, hand over to you, truthful "yes, this is automated" | research + build today |

**First messages go to companies, not named people.** Messages to named people need the Buyer Mapper and Person Profiler. The first WhatsApp campaign therefore goes to each company's verified published business number, as the Day-2 email MVP did. Buyer Mapper and Person Profiler move to Day 5 without blocking WhatsApp.

## The new order

### Today (Day 4): the full WhatsApp system

**1. Contact Finder (Agent 7)**
- **Builds:** the agent, from its v1.3 knowledge base (45 rules, 68 sources, 25 test cases).
- **Delivers:** verified WhatsApp numbers, live on WhatsApp and from a source tied to the company (decision D4), with source and date stored.
- **Also:** emails through the verifier, and LinkedIn platform IDs (which LinkedIn sends need).
- **Done when:** test set passes on the test model, wired into the pipeline after the Report Builder.

**2. Conversation Manager (Agent 11)**
- **Research sprint first** (cited playbook, SOURCES.md, defaults, examples, test set). Topics: reply classification, STOP and complaint handling, speed-to-lead, handover rules, objection handling, honest automation disclosure.
- **Then the build:**
  - classify each reply (STOP / complaint / not interested / question / positive / out of office / "are you a bot?");
  - STOP → suppressed on every channel;
  - complaint or block → account-health signal;
  - any reply → company paused;
  - drafts go through the same gates;
  - escalations go to you as tasks.
- **Fixed rules:** it never negotiates, pays, books or visits, and if asked it says truthfully that the message is automated.
- **Booking:** the booking link arrives before Day 5; until then a booking request is handed to you.

**3. WhatsApp transport**
- Comparison delivered to you first (Step 3). **Built only after your go-ahead**, behind the existing WhatsApp adapter interface.

**4. WhatsApp system (Step 4)**
- **Bulk first message:** a batch job over an approved target list, every message through the 8 gates and the send-once outbox.
- **Pacing:**
  - per-number caps of 20–50 new chats a day; ramp only with your approval;
  - random gaps between sends;
  - sending hours in the recipient's time zone;
  - every message unique.
- **Pool health:** automatic pause on send failures, blocks, a low reply rate or a disconnect.
- **Replies:** webhook into the Conversation Manager.
- **Session health:** a logged-out or QR-needed state raises an alert and pauses that number.
- **Dashboard:** a "Connect a number" flow on the Accounts page.
- **Numbers:** dedicated Paralax numbers only. The DubiCars number is refused in code for Paralax sending.

**5. Dry run on test data**
- Everything above on the test transport and shown to you before anything real. **Nothing goes live on a real number without your explicit go-ahead.**

### Next after the WhatsApp system: Explee data connector (owner request, 10 Nov)
Built right after the WhatsApp system is done: at the end of today if time allows, otherwise first thing on Day 5. It isn't needed for today's WhatsApp path. The Contact Finder's free sources (company websites, Google listings) cover companies' published WhatsApp numbers, and the Contact Finder is built with a pluggable paid-vendor step so Explee drops in without rework.
- **Data endpoints only:** company search (by description, by domains), people search, email enrichment (single and batch), phone enrichment, dedup lists, balance. Never the "autogtm" outreach product: a guardrail test proves no sending, campaign or inbox endpoint is ever called.
- **Connector pattern:** a real adapter (key `EXPLEE_API_KEY` in `.env`, missing key → not configured, like Places), plus a test adapter with recorded fixtures so every test runs without a key. API facts are checked against the live docs first, and any difference is reported to the owner.
- **Market Mapper:** an optional extra company source next to Google Places, merged and de-duplicated with existing records.
- **Contact Finder:** a paid fallback in the waterfall. Free sources first, then Explee basic, then premium for Priority 1 targets only.
- **Phone lookups:** off by default. If turned on, a found number still goes through the normal WhatsApp checks, because a work phone isn't proof of WhatsApp.
- **Spend control:**
  - a per-campaign Explee budget in the brief (default $10), plus a global monthly cap in config;
  - at the cap: hard stop, an alert, and a Gate 4 proposal to raise it;
  - balance checked before batch jobs;
  - out of credits (402): Explee calls pause and you get an alert; the campaign carries on with other sources;
  - rate limited (429): back off; batch endpoints wherever available.
- **Every result is cached** with source "explee", date and cost. Known companies and people are pushed to Explee's dedup lists so we never pay twice. Every Explee fact is stored as evidence with source and date.
- **Dashboard:** Explee spend per campaign and month to date, plus the remaining balance, on the campaign page, the Accounts page and System health.
- **First real test** runs only after the key is added and the owner says go: about 50 UAE companies, data only, no sending. The report covers companies found, emails found (basic vs premium), cost, and how it compares with the free sources.

### Day 5: reaching named people + full compliance
- Buyer Mapper (Agent 3)
- Person Profiler (Agent 8)
- Channel Strategist (Agent 6)
- Copywriter upgrade: messages to named people from person cards
- Booking link adapter (Cal.com or Calendly; you provide the link before Day 5)
- Full UAE compliance pack: TDRA hours confirmed, PDPL lawful-basis records
- 6-month retention job
- Reply inbox page
- *(Gate 4 end to end was a Day-5 item; it is already done.)*

### Day 6: research planner, chat-based research (mystery-shop), Analyst
**Order** (most important first):
1. **Research Planner** (owner request, 10 Nov; Proxy Researcher upgrade): the agent decides HOW to research each campaign instead of a fixed industry lookup.
   - **The plan:** reads the approved brief (industry, offer, goal, countries, and a new optional "How should we research?" field) plus the playbook. It writes a research plan:
     - the "moment" the offer improves;
     - the chosen methods, with a reason each;
     - sample size, expected cost and time, and risks;
     - which findings feed the Qualifier.
     The industry table stays as worked examples and a fallback only, and the planner works for any industry.
   - **Owner instructions win.** An instruction that breaks a locked rule is not silently ignored: the plan names the rule, explains why, and offers the closest allowed alternative.
   - **Approval:** the plan goes to the Approvals page in plain language, and research waits for approval. A later re-plan that only uses methods already approved for that campaign is auto-approved.
   - **New methods:** a method not on the approved menu becomes a Gate 4 proposal (PR-045: what, why, evidence format, conduct check, cost, risk, a pilot on 3–5 companies). Nothing runs until approved; approved methods can be saved as defaults.
   - **Tests:**
     - plans for 6+ industries, two of them not in the table;
     - following the owner's instructions;
     - refusing a locked-rule instruction, with the reason;
     - a new-method proposal;
     - the car-dealer plan choosing `whatsapp_enquiry`.
2. **WhatsApp mystery-shop = the planner's `whatsapp_enquiry` method** (the DubiCars approach):
   - sends enquiries, collects replies, measures response time and quality, analyses the chats, and feeds findings to the Qualifier;
   - reply classification uses DubiCars' `analysis.py` as a read-only reference;
   - runs only from a dedicated mystery-shop number, never a sending number;
   - all conduct rules apply: no named person, truthful when asked, stop rule, never pay, book or negotiate, working-hours latency.
3. **Live talking points** (owner, 10 Nov): dated, cited points for named people and companies, from three sources: company news via web search, the company website's news/blog page, and LinkedIn profile and posts via Unipile once connected. Every point carries a source URL and a date, and the 90-day stale rule applies. If nothing is found, the Copywriter falls back to a company-level angle and records why.
4. **Copywriter waves 2 and 3** (owner, 10 Nov): per-role angles for managers (W2) and influencers (W3), with tests. W2 goes out 3 working days after W1; W3 only if nobody at the company replied. Every wave has a message before going live.
5. **Analyst (Agent 12):**
   - research sprint, then build;
   - KPI cards for all 12 agents, traceable to events;
   - result-triggered reviews;
   - decision-quality KPIs.
6. **Training harness:** agents stay blocked from live work until they pass (already in place). Larger test sets: Copywriter ≥30 already; reply classifier ~30 labelled chats.

**Moved to Day 7 to make room:**
- the Google Sheets export;
- the Explee connector (test adapter; real key later).

Both are small and independent of the rest. **At risk:** Day 6 now has six items. The research planner, the WhatsApp enquiry method, talking points and waves 2–3 are needed before going live, so they come first. If Day 6 runs long, the Analyst's build and KPI cards move to Day 7 (its research sprint still runs on Day 6), and the owner is told.

### Day 7: harden and deploy
- **Morning:** Google Sheets export and the Explee connector (moved from Day 6).
- Crash and restart tests, with no duplicate sends.
- Full guardrail suite.
- **Server** (you provide it before Day 7): Docker Compose, Postgres (data moved from SQLite), Caddy HTTPS, nightly backups, version stamps and stale-worker alerts.
- If WAHA or Evolution is chosen, it runs on the same server.
- Runbook and final demo.

## Every remaining item and where it now lands

| Item (original day) | Now | Note |
|---|---|---|
| Contact Finder (Day 4) | **Day 4 (today)** | first, WhatsApp needs it |
| Conversation Manager (Day 5) | **Day 4 (today)** | moved up; research sprint first |
| WhatsApp transport + bulk + pacing + session health + connect-number flow (Day 3 "live") | **Day 4 (today)** | on test data; live only on your go-ahead |
| Send planning with random gaps (Day 1 skeleton, Day 2 hook) | **Day 4 (today)** | needed for anti-ban pacing |
| Webhook inbound (new) | **Day 4 (today)** | polling stays as a fallback |
| Explee data connector (new, 10 Nov) | **Day 7 morning** (moved twice: Day 5 → Day 6 → Day 7) | needs `EXPLEE_API_KEY` for the real test only |
| Research Planner (new, 10 Nov) | **Day 6** | with the mystery-shop as its `whatsapp_enquiry` method |
| Google Sheets export (Day 6) | **Day 7 morning** | you provide the Sheet before then |
| Buyer Mapper (Day 4) | **Day 5** | moved; WhatsApp starts with company numbers |
| Person Profiler (Day 4) | **Day 5** | moved |
| Channel Strategist (Day 4) | **Day 5** | moved; until then the brief's channels and the company's verified contacts decide |
| Copywriter upgrade for person cards (Day 4) | **Day 5** | moved |
| Booking link adapter (Day 5) | Day 5 | unchanged |
| Full UAE compliance pack, retention job (Day 5) | Day 5 | unchanged |
| Reply inbox page (Day 3 carry-over) | Day 5 | |
| Gate 4 end to end (Day 5) | done | already built |
| Analyst + KPIs + decision-quality KPIs (Day 6) | Day 6 | unchanged |
| Sheets export, mystery-shop proxy (Day 6) | Day 6 | unchanged |
| Crash tests, VPS, Postgres, backups, runbook (Day 7) | Day 7 | unchanged |
| Real-model evals for every agent | **when the OpenAI key arrives** | blocks all live work |
| Email: real inboxes, verifier key, red-team safety check, first real email batch (Day 2) | **when keys arrive** | unchanged steps |
| LinkedIn live test, Sales Navigator settings check (Day 3) | **when Unipile is renewed** | LinkedIn stays on Unipile |
| Complaint/block signals into account health (Day 3 carry-over) | **Day 4 (today)** | from the Conversation Manager |

## At risk (flagged)

1. **Real-model evals and every live send.** Both are blocked until `OPENAI_API_KEY` is in `.env`.
2. **Day 5 load.** Three agents plus the compliance pack and retention job. If it slips, the reply inbox page moves to Day 6.
3. **Day 6 load.** The Analyst still needs its research sprint, plus KPIs, Sheets and mystery-shop. The mystery-shop proxy is the first candidate to move to after week 1 if Day 6 runs long; you would be asked first.
4. **Real WhatsApp numbers.** Going live depends on your transport choice and on dedicated Paralax numbers (SIMs or eSIMs), which only you can get.
5. **Lawyer review** of the UAE rules (sending hours; whether the 2024 marketing resolution covers WhatsApp). Recommended before volume grows.
6. **Unofficial WhatsApp clients and bans.** Unipile, WAHA and Evolution all connect as a linked device, which WhatsApp's terms don't allow. This is the ban risk you accepted (decision B1); pacing and pool health reduce it but can't remove it.
