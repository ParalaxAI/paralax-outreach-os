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

### Day 6: learning, reporting, mystery-shop
- **Analyst (Agent 12):**
  - research sprint, then build;
  - KPI cards for all 12 agents, traceable to events;
  - result-triggered reviews;
  - decision-quality KPIs.
- **Training harness:** agents blocked from live work until they pass (already in place for the built agents).
- **Larger test sets:** Copywriter ≥30 already; reply classifier ~30 labelled chats.
- **Google Sheets export** (you provide the Sheet before Day 6).
- **WhatsApp mystery-shop proxy:**
  - archetype scripts;
  - conduct guardrails: no named person, truthful when asked, stop rule, never pay, book or negotiate;
  - working-hours latency.
  - It needs a dedicated number.

### Day 7: harden and deploy (unchanged)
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
