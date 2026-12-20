# Paralax Outreach OS — Project Context

> Final workspace extension: strategy/opportunities and connected company/person/message review are implemented.
> See `docs/CONNECTED_WORKSPACE_CONTEXT.md` and `docs/design/DESIGN_INSPIRATION.md`.

> Agency correction: New campaign defines a prospect audience containing many companies, not one website.
> Reuse the agency identity; see `docs/AGENCY_WORKFLOW_CONTEXT.md` for the current flow.

> Current owner clarification: Explee is workflow inspiration only, never a runtime provider.
> Historical connector/H6 recommendations below are superseded by
> `docs/decisions/2026-12-19-workflow-inspiration-only.md`.


> Hand-off document for a fresh Claude Code session. It holds everything decided so far for the new project.
> Written 6 Nov 2026, from the DubiCars project (`Desktop/ScraperForClients`) and the "Paralax Outreach OS SOP (V3, 5 Nov 2026)".
> **Status: design agreed. Nothing is built yet.** **Timeline: 7 days** (decision #19): MVP at the end of day 2, the full working system at the end of day 7. One combined spec for the week, then build.
>
> **The base of this system is the Paralax Outreach OS SOP (V3):** https://claude.ai/artifact/WMe3GF4SMXUTYm5x2J7Wjz. Read it before writing any spec.
> - **From the SOP:** the 12 agents, their KPIs, the Direction Brief, lead states, principles, channel limits and conduct rules. The SOP is the source of truth for these.
> - **Added in this file:** how to build it (architecture, adapters, approvals, training, build order, risks).
> - **If the two ever disagree** on what an agent does, follow the SOP and flag the conflict to the user.

---

## 1. What we are building

A general outreach system that turns **one direction from one person into booked meetings with ideal clients**, for **any industry** (car dealers, a jewellery brand that needs accounting help, anything) and **any channel** (email/Gmail, LinkedIn, WhatsApp, later calls, forms and tenders).

Twelve specialised agents do the work, coordinated by one orchestrator. Each agent:
- does one job
- has its own KPI
- is "trained": it has a playbook, worked examples and a test set it must pass

**North star:** signed clients ÷ companies contacted.

**What makes it different:** messages are not generic pitches. Every first message leads with **measured research about that specific company**, for example:

> "Your team took 126 minutes on average to answer a WhatsApp enquiry. We can get that under 2."

It then follows with a **curiosity hook**, for example: "want to see how you compare with your top 3 competitors?" That earns a reply before any ask, and makes us credible.

### Where this came from
`Desktop/ScraperForClients` (the DubiCars project) is the working prototype of this idea, built for one site, one channel and one industry:
- **Scraped:** all ~1,223 UAE car dealers on DubiCars, ranked into tiers.
- **Mystery-shopped:** three personas (Ronit, Harman, Ali) messaged dealers through DubiCars' own WhatsApp button, via Unipile.
- **Agent:** an AI agent chatted with the dealers 24/7.
- **Analyzer:**
  - measured reply times (working hours only)
  - classified human, AI bot, auto-reply or no reply
  - decided "could be our client" as Yes / Potentially / No
  - wrote everything to Excel and Google Sheets

**Result:** median first human reply of 126 minutes, 58% took an hour or more, 30% took 8 hours or more, and 3 couldn't handle Arabic. That gave us **48 qualified "Potential Clients"**.

The new project generalises this into the 12-agent system described in the SOP.

---

## 2. Decisions already made (do not re-litigate)

| # | Decision | Choice |
|---|---|---|
| 1 | Build vs buy | **Adapter-based / swappable.** Our own implementation by default; paid or cheap tools plug in as boosts or replacements (e.g. our scraper + TinyFish as a booster). Rule: build it ourselves unless it's complex AND a cheap tool already does it well. |
| 2 | Autonomy | **Approve the campaign, spot-check messages.** Human approval of (1) the Direction Brief, (2) the qualified target list, (3) a sample of messages from each batch before the batch sends. Agents send the rest within limits. Defined cases always escalate to a human. |
| 3 | Hosting | **Cloud server (~$10–25/month) with a web dashboard** in the end. **Initial build and testing run locally on the laptop, with the dashboard.** Design for a no-rewrite move: same code and DB, different host. |
| 4 | Users | **Internal only.** Ronit + team (Harman, Ali, …) log in and see all campaigns; each person's sending accounts are linked to them. No client workspaces or multi-tenancy. |
| 5 | Foundation | **Fresh codebase** (`paralax-os`), porting proven DubiCars parts after refactoring them. DubiCars keeps running untouched until replaced. **No off-the-shelf agent framework** (LangGraph/CrewAI): our own orchestrator = job queue + lead-state machine. |
| 6 | Build order | **7-day build (decision #19, section 12).** Capability order inside the week: core + gates → research, proxy, report, copywriter, email (MVP) → WhatsApp + LinkedIn → reach prep → conversation → analyst → hardening + server. |
| 7 | "Trained" agents | No fine-tuning. Each agent = **playbook** (knowledge base distilled from real sources: research papers, proven sales methods) + **worked examples** (good/bad) + **test set with a pass score** it must reach before touching real prospects + **feedback loop** (the Analyst's weekly review updates playbooks from real results). The Copywriter must be trained "like a proper good salesman, built on research papers". |
| 8 | Campaigns | **None for now.** Build the whole system first and make it bulletproof. |
| 9 | Agent autonomy | **Agents think and decide; they don't just follow a script.** Everything in this file and the SOP (channels, sequences, word limits, touch counts, timings, tactics) is a **default and starting point, not a fixed rule**. Each agent reasons about the specific company, person and situation and chooses what fits. Examples: sending a short personalised video in one case but not another; a voice note instead of text; a different channel order; a different first-message angle; more or fewer follow-ups. **Any decision that departs from the approved plan or defaults needs human approval before it's acted on** (see section 3a). Only the hard guardrails in section 3 can never be overridden by an agent. |
| 10 | People per company | **No fixed number** (not "top 3"). Reach the **maximum number of relevant people** at each company. The Buyer Mapper decides who is relevant. |
| 11 | Proxy research | **Not only mystery-shopping.** The proxy method fits the context: posing as a customer, scraping Google reviews, social media comments, job posts, website and booking-flow tests, app-store reviews, public filings, etc. The Proxy Researcher picks the methods (new methods → decision proposal). |
| 12 | Timing | **Capability-bound, not time-bound.** No fixed timelines (e.g. "reply in 15 minutes", "7-day improvement loop", "week 4"). Reply **as fast as possible**. Improvements are triggered **when campaign results arrive or KPIs miss expectations**, not on a calendar. |
| 13 | Platform limits | **Don't be bound by one account's limits: scale capacity** (section 3b). Multiple WhatsApp numbers / Unipile connections when one is at risk; multiple sending domains and inboxes for email (e.g. ~25 emails per domain per day); pre-warmed inboxes from a provider instead of waiting ~2 weeks for warm-up. Where something costs money, the agent finds the best plan and works out whether paying makes sense, then proposes it for approval. |
| 14 | Per-account limits | **No hard ceilings.** Per-account numbers (~25/domain/day, 20–30 WhatsApp chats/number/day, ~20 LinkedIn requests/account/day) are **adaptive defaults**: the agent lowers or rests an account automatically on risk signals, and may **propose** raising a healthy account's volume, with evidence, for approval (Gate 4). The only fixed limits are those the platform itself enforces (provider quotas, LinkedIn's own invite cap); adapters report these and agents plan around them. No cap on total volume. |
| 15 | Alerts | Dashboard alert centre **plus email for critical alerts** (account banned/suspended, worker down, sending paused, stale version), sent through a Gmail account via an app password in `.env`. No Telegram. |
| 16 | Target market & law | **Primary target: UAE.** Per-country compliance check in the content gate, UAE first: Personal Data Protection Law (PDPL), TDRA rules for marketing messages (opt-out, allowed hours), WhatsApp/LinkedIn policies, an opt-out in every message ("reply STOP" keeps the no-links rule). Other countries plug in later. |
| 17 | Tech stack | Python (latest, 3.14, by default; milestone 1 verifies every key library installs and runs; if one doesn't, use 3.13 until it does. One line in the Docker image). FastAPI + Jinja + HTMX, SQLAlchemy + Alembic, **PostgreSQL everywhere** (Docker Desktop on the laptop, same Compose stack as the server), own DB-backed job queue, Playwright, pytest. |
| 18 | Phase 1 shape | Superseded by #19: day 1 is the first slice. Originally: an early **"first slice"** milestone: brief form → queue → one gate → one stub lead through its states → a basic dashboard, so the system is visibly working early. The rest of Phase 1 is built on top. |
| 19 | Timeline | **7 days of intensive build with Claude Code.** MVP (one full email campaign end to end) by end of **day 2**; all channels, all 12 agents at a working level, approvals incl. agent decisions, KPI dashboard, on a server by end of **day 7**. The architecture (adapters, gates, DB design, agent contract, decision proposals) is kept so the system deepens after week 1 without a rewrite. Safety gates are in from day 1. Depth items move to after week 1 (section 12). Daily demo instead of approval stops between steps. |

---

## 3. Principles & guardrails (non-negotiable)

These come from the SOP and from DubiCars lessons, and must be enforced in code, not just in prompts.

1. **Mass reach, one-to-one messages.** Every message is specific to that company and person.
2. **Proof before pitch.** Lead with what we measured about them.
3. **Earn the reply before the ask.** The first message has a curiosity gap, no links and no booking ask.
4. **Evidence only.** Every claim about the target must trace back to a stored research finding with its source. Estimates are labelled as estimates. A message whose claims can't be traced is blocked. Numbers that come from **our own approved brief or offer** (e.g. "under 2 minutes", "a 20-minute call") are on an allow-list, so the number check doesn't block them.
5. **Change one variable at a time** per improvement round, so results are attributable.
6. **Scale capacity, keep each account healthy.** Volume is spread across many accounts (numbers, domains, inboxes). Per-account limits are adaptive defaults, not hard ceilings (decision #14): agents throttle or rest risky accounts and may propose more volume for healthy ones. Extra accounts add capacity; they are **never** used to keep messaging people who blocked, reported or opted out, or to carry on from an account that was banned. Rising spam reports mean the messages need fixing, not more accounts. Verified contacts only.
7. **Do-not-contact is honoured on every channel,** immediately. Personal data is deleted on request.
8. **Research is read-only and human-paced.** No connection requests or exports during research. Public information only, never logging in through the company's own account.
9. **Proxy research** (any method; when posing as a customer):
   - never impersonate a named real person
   - never take more of the company's time than a genuine enquiry would
   - answer truthfully if asked "are you a bot?", then hand over
   - never negotiate, pay, book or visit
10. **Comply with the law of the target country** (UAE first: PDPL, TDRA marketing rules, platform policies); an opt-out in every message.
11. **Escalate to a human:** payment or pricing talk, legal or angry replies, bot questions, personal-data requests, anything the agent isn't confident about.
12. **Secrets** (API keys, tokens) live only in `.env` / a secrets store. Never in code, chat or logs.

---

## 3a. Agent decision-making (autonomy with approval)

Each agent has its own "brain": it reasons over its playbook, the research on that company and person, and past results, then decides what to do. It is not a fixed pipeline step.

**Three kinds of decisions:**

| Kind | Example | What happens |
|---|---|---|
| **Within the approved plan / defaults** | Writing the first email inside the approved sequence; picking which of two verified emails to use | The agent acts on its own and logs the decision with its reasoning |
| **New or non-default decision** | Sending a personalised video or voice note; switching a company from email to LinkedIn; adding an extra touch; a new message angle; using a paid tool not yet approved; changing timing or caps within the guardrails | The agent writes a **decision proposal**: what, why, the evidence, the expected effect, cost and risk. The proposal goes to the dashboard's approval queue, and **nothing happens until a human approves**. Once approved, a decision can be saved as a new default, for this campaign or globally, so it doesn't need approval again. |
| **Against a hard guardrail** | Messaging an unverified contact, going past a limit the platform itself enforces, an untraceable claim, contacting a do-not-contact lead | **Not allowed.** Blocked in code; the agent can't propose it |

**What this means for the build:**
- **Decision log:** every agent decision is recorded (inputs, options considered, choice, reasoning, confidence) so the Analyst can learn which decisions work.
- **Decision proposals** are a first-class object, alongside the brief, target-list and message-sample approvals. Proposals are approved per item or per batch ("approve videos for all P1 companies in this campaign").
- **Approved defaults:** the set of tactics an agent may use without asking. It starts from the SOP and grows as proposals are approved.
- **Agents have a capability toolbox** (text, video, voice note, report attachment, channel choice, timing), and their playbooks teach when each one fits. Adding a new capability later doesn't change the orchestrator.
- **KPIs include decision quality:** the approval rate of proposals, and the outcome of approved decisions vs defaults.

---

## 3b. Scaling channel capacity

A Channel Infrastructure capability (part of the Channel Operators' toolbox) manages a **pool of sending accounts** per channel:
- **Email:** many sending domains (lookalikes of the main domain) × several inboxes each, ~25 sends per domain per day by default (adaptive, decision #14) spread across inboxes, rotated automatically. Use pre-warmed inboxes from a provider where available rather than a 2-week warm-up. Candidates to evaluate: Instantly, Smartlead, Mailforge/Infraforge, Maildoso, Zapmail. Each inbox has SPF/DKIM/DMARC configured and its reputation tracked.
- **WhatsApp:** several numbers (team numbers / Unipile connections). A number showing risk signals (blocks, reports, delivery drops) is rested and its load moved to healthy numbers.
- **LinkedIn:** several team accounts, each within its own daily limits.
- **Health monitor:** per-account reputation, bounces, blocks, spam signals and vendor/subscription status, alerting immediately.
- **Cost decisions:** when capacity needs a paid service, the agent compares plans (price per inbox/domain/number, limits, warm-up included) and writes a decision proposal with the cheapest plan that meets the need, or a recommendation not to pay.

---

## 4. The input: Direction Brief

Five fields. Agent 1 **sends the brief back** if the problem or the dated goal is missing.

| Field | Example |
|---|---|
| Direction (the problem we solve) | Dealers lose leads because WhatsApp enquiries wait hours for a reply |
| Offer | WhatsApp lead-handling system: instant first reply, inventory lookup, reply suggestions |
| Geography | UAE |
| Goal (a number with a date) | 10 meetings by 15 Dec 2026 |
| Limits | Budget, channels allowed, languages, do-not-target list |

## 5. Lead states

`New → Contacted → Engaged → Replied → Warm → Meeting booked → Proposal sent → Won`
Side exits: `Lost`, `Cold`, `Do not contact` (terminal; blocks all channels).

Every state change is an event with a timestamp and an actor (agent or person), so the Analyst can rebuild any timeline.

---

## 6. The 12 agents

Each agent has inputs, outputs, a KPI, a playbook, a test set, and adapters (swappable tools). Starting KPI targets are recalibrated once real campaign results arrive. The jobs, limits and tactics below are **defaults**: each agent decides how best to do its job in each case, under section 3a.

### Research phase
| # | Agent | Job | Output | KPI |
|---|---|---|---|---|
| 1 | **Market Mapper** | Validate the brief; list the industries and companies in the geography, with website, phone and size signals | Company list | 90% coverage of the market |
| 2 | **Qualifier** | Score size, hard intent (e.g. job posts for the role our offer replaces) and soft intent | Priority 1 / 2 / 3 | Priority 1 converts at ≥2× Priority 3 |
| 3 | **Buyer Mapper** | Find **every relevant person** at each company, in waves: W1 signers **and** the person who runs the function (GM, head of sales), W2 the hands-on manager who feels the pain daily, W3 influencers (SOP definitions; W2 by default 3 days after W1, W3 only if nobody replied; defaults, changeable via Gate 4). No fixed number | People per company, with relevance and confidence | Coverage of relevant decision makers per Priority 1 company (no fixed cap) |
| 4 | **Proxy Researcher** | Gather measured evidence about each company using whichever proxy methods fit the context: posing as a customer (scripts + archetypes, timestamped logs, any channel), Google reviews, social media comments, job posts, website/booking-flow tests, app reviews, public data | Measured findings with sources (e.g. reply time, complaint themes, language handling, human vs bot) | 100% of Priority 1–2 companies have findings before outreach |
| 5 | **Report Builder** | Industry view + a one-page report per company from the findings | Reports | 100% have a report before the first message |

### Reach phase
| # | Agent | Job | Output | KPI |
|---|---|---|---|---|
| 6 | **Channel Strategist** | Choose channels and sequencing per company and person | Channel plan | Cost per meeting within ±25% of forecast |
| 7 | **Contact Finder** | Verified contact details only | Verified email / phone / LinkedIn | 80% of Wave 1 have a verified primary-channel detail |
| 8 | **Person Profiler** | A card per person with ≥2 sourced hooks from public info | Person cards | 70% of Wave 1 have 2+ hooks |
| 9 | **Copywriter** | Individual sequences, "jab, jab, jab, right hook": (1) curiosity-gap first message, no links → (2) the report → (3) a free insight → (4) booking ask. Pre-send checklist: <60 words for chat, <80 for email, every claim traced to evidence. | Message sequences | 15% first-message reply rate |
| 10 | **Channel Operators** | Send per channel through a pool of accounts (section 3b), each within its health limits; manage capacity and rotation | Sent messages, delivery status, account health | Zero bans; deliverability |

### Convert phase
| # | Agent | Job | Output | KPI |
|---|---|---|---|---|
| 11 | **Conversation Manager** | Reply as fast as possible; follow up as the conversation needs (SOP cadence as the default starting point); classify outcomes; book via Cal.com / Calendly; meeting structure; proposal follow-ups | Conversations, meetings | Reply speed; 25% of positive replies → meetings |
| 12 | **Analyst** | Live dashboard and timelines. When results arrive or a KPI misses expectations, it names the weakest agent and tests one change; updates playbooks | Reports, playbook updates | ≥50% of changes improve their target |

**Per-account starting defaults (from the SOP; adaptive, not ceilings, decision #14; total volume scales by adding accounts, section 3b):**
- **Email:** lookalike sending domains, ~25 sends per domain per day, ~30 per inbox per day, pre-warmed or 2–3 week warm-up; SPF/DKIM/DMARC, bounce <2%, complaints <0.1%, no tracking pixel
- **WhatsApp:** 20–30 new chats per number per day; never the founder's personal line
- **LinkedIn:** ~20 connection requests per account per day (LinkedIn's own weekly invite limit is a real platform limit)

---

## 7. Architecture (recommended; confirm in the Step 1 spec)

```
Direction Brief (dashboard)
        │  approve #1
        ▼
┌──────────────────── Orchestrator ────────────────────┐
│ job queue + lead-state machine + scheduler            │
│ enforces: approvals, caps, do-not-contact, evidence   │
└───┬────────────┬───────────────┬───────────────┬─────┘
    ▼            ▼               ▼               ▼
 Research     Reach prep      Copywriter      Convert
 agents 1–5   agents 6–8      agent 9         agents 10–11
    │            │               │  approve #2 (target list), #3 (message sample)
    └────────────┴──── shared DB (companies, people, findings, ────┘
                       evidence, messages, events, KPIs)
                               │
                        Analyst (12) → dashboard, results-triggered reviews, playbook updates
Adapters layer (swappable): scraper, contact-finder, verifier, enrichment,
                            sender-email, sender-linkedin, sender-whatsapp, calendar, LLM
```

### Units (each one clear purpose, testable alone)
- **Orchestrator:**
  - a durable job queue (jobs survive restarts; retries with backoff; idempotent)
  - a lead-state machine (allowed transitions only)
  - a scheduler (send windows, caps, follow-up timers)
  - gates (approvals, decision proposals, do-not-contact, evidence check)
- **Shared database:** companies, people, findings (each with source + timestamp), evidence links, messages, events, KPI snapshots, playbook versions, approvals, decision log, decision proposals, approved defaults, users, sending accounts.
- **Agents:** each agent reasons about its job and decides what to do (section 3a). It is run as `run(job) → result` with declared inputs and outputs, a playbook file, a test set and a capability toolbox. Every decision is logged; anything outside the approved defaults becomes a decision proposal instead of an action. It never talks to tools directly; it goes through adapters.
- **Adapters:** one interface per capability, plus implementations (ours first, paid as plug-ins). Selected per campaign in config. Each adapter reports cost and success for the KPI view.
- **LLM layer:** multi-provider with fallback (as in DubiCars `dubicars/llm.py`: OpenAI → Gemini → Claude), with strict JSON schemas and per-task model choice. Stronger models for judgement tasks: in DubiCars the small model misclassified human vs bot, and the full model fixed it.
- **Dashboard (web):**
  - login per team member
  - Direction Brief form
  - approval queues (brief, target list, message samples, agent decision proposals)
  - leads and conversations
  - per-agent KPI cards
  - sending-account health
  - plus Google Sheets / Excel exports
- **Workers:** long-running processes for senders and the scheduler, with a watchdog. Locally they run on the laptop (keep-awake); later on the server.

### Stack (agreed, decision #17)
- **Python**, latest version (3.14) by default, verified at milestone 1; 3.13 as fallback
- **FastAPI** + server-rendered pages (Jinja + HTMX) for the dashboard: simple, no separate frontend build
- **PostgreSQL everywhere** (Docker on the laptop and on the server), SQLAlchemy + Alembic migrations, own DB-backed job queue
- **Playwright** for browser work
- **pytest** for tests
- `.env` for secrets
- **Hosting later:** one small VPS running Docker Compose: app, workers, DB

---

## 8. Adapter catalogue (plug-ins available if needed)

| Capability | Ours (default) | Plug-in options |
|---|---|---|
| Scraping / market mapping | Playwright + httpx scrapers (DubiCars-style), Google Maps listings | TinyFish (booster), Apify, Scrap.io; sources: Google Maps, Dubizzle, DubiCars, Indeed, Bayt |
| Intent signals | Job-board scrapers | Indeed, Bayt, LinkedIn job posts via Apify |
| Decision makers / people | Public web + LinkedIn public pages (read-only, human pace) | LinkedIn Sales Navigator, Apollo, SignalHire, ContactOut, Lusha, Kaspr |
| Enrichment | Website + public sources | Clay |
| Email verification | (none — always use a verifier) | NeverBounce, ZeroBounce |
| Email sending | Gmail / SMTP with our own rotation and caps | Instantly, Smartlead; pre-warmed inboxes: Mailforge/Infraforge, Maildoso, Zapmail (evaluate) |
| WhatsApp | Unipile (ported from DubiCars) | — |
| LinkedIn messaging | Unipile LinkedIn | — |
| Calendar booking | — | Cal.com, Calendly |
| Reports / docs | Generated HTML / PDF | Claude Docs |
| Tracker | Built-in DB + dashboard | Google Sheets export (gspread service account) |

**Rule:** before buying credits, test competing tools against each other on the same sample, as the SOP requires.

---

## 9. Training method (applies to every agent)

1. **Playbook:** a versioned Markdown knowledge base for the agent, distilled from real sources and cited.
   - **Copywriter sources:** cold-outreach reply studies, curiosity-gap research (Loewenstein), reciprocity and persuasion (Cialdini), The Challenger Sale, SPIN Selling, Gap Selling, proven cold-email frameworks, plus Paralax's jab-jab-right-hook rules and the pre-send checklist.
   - **Proxy Researcher:** mystery-shopping methodology, the DubiCars archetype scripts, review and social-listening analysis, and other proxy-research methods.
   - **Qualifier:** ICP and intent-scoring methods.
2. **Worked examples:** good and bad outputs, with why.
3. **Test set + pass score:** a fixed set of inputs with graded expected outputs (automated checks + LLM-as-judge rubric). An agent must reach its pass score before working on real prospects. The test set grows from real mistakes.
4. **Feedback loop:** the Analyst ties outcomes (replies, meetings) back to playbook versions and proposes one change whenever results arrive or a KPI misses expectations. Every playbook change is versioned and A/B-measurable.

---

## 10. Lessons from DubiCars (build these in from day one)

| Lesson | What happened | Design response |
|---|---|---|
| Laptop sleep / lid | Sends paused for hours | Keep-awake locally; server later; jobs resume, no burst catch-up |
| Code changes not picked up | The runner kept old code: a Google Sheet stayed stale for a day | Worker restart on deploy; a version shown on the dashboard; a health check that alerts on a stale version |
| Wrong-car sends | A sold listing's page showed other dealers' buttons; 9 enquiries went to the wrong dealer | Verify every outgoing message targets the intended entity (reference/ID match) before sending |
| Lost queue items | Connection drops burned queue items | A failed or stopped send returns the item to the queue and pauses the channel |
| Vendor account suspended | Unipile free trial reused → suspended; nothing sent for 11 days | Account-health monitor per sending account, alerting immediately; no trial juggling |
| Human vs bot misclassification | The small model called short human replies "auto-replies" | Strong model + explicit decision rules + reply-timing features; test set of labelled chats |
| Too much chatting | The agent kept talking after it had enough | A stop rule (enough data → hand over) |
| Time zones | Times reported in laptop time (IST) vs Dubai | Store UTC; display in the campaign's time zone, labelled |
| Excel locked while open | Files couldn't be written | Atomic saves; retry; the DB is the source of truth, files are exports |
| Mid-conversation story changes | Export country changed India → Qatar | Per-conversation snapshot of persona/story; changes apply to new conversations only |
| Data reset | Harman/Ali reset lost history from reports | Never delete history; archive/version it; resets only affect queues |
| Sharing sheets | The Drive API was unavailable for the service account | Ask the user for the sheet link + Editor share to the service account; write values only to keep their formatting |

---

## 11. Reusable code in `Desktop/ScraperForClients` (port, don't copy blindly)

| File | What to reuse |
|---|---|
| `dubicars/unipile.py`, `dubicars/unipile_relay.py` | Unipile client (accounts, hosted connect links, chats, messages, archive), send flow, reference check (`other_car`) |
| `dubicars/llm.py` | Multi-provider JSON completion with timeouts and fallback |
| `dubicars/analysis.py` | Working-hours latency, message-kind classification, AI who-replied judgement, client-fit rules |
| `dubicars/responder.py` | Conversation agent: guardrails, handoff topics, bot question, language barrier, stop rule (`enough_data`), story snapshot (`cfg(settings, row)`) |
| `dubicars/daemon.py` | 24/7 runner loop, pacing, pause-on-failure, heartbeat, periodic refresh |
| `dubicars/relay.py` | Queue ordering (priority list, rotation), stagger between personas |
| `dubicars/whatsapp.py` | Playwright browser with Cloudflare handling |
| `dubicars/report.py`, `dubicars/gsheet.py` | Excel (atomic saves, chat images) + Google Sheets push (service account, values-only mode) |
| `dubicars/cleanup.py`, `targets.py`, `expand.py`, `directory_lists.py`, `dealer_ids.py` | Data cleaning, de-duplication, ranking/tiers, directory crawling |
| `dubicars/dashboard_data.py` | KPI export idea for the dashboard |
| `tests/` | ~155 pytest tests: patterns for testing agents without network |

**DubiCars data to import later as the first worked example:** `data/outreach.db` (+ `data/personas/*/`), `outputs/dubicars_ranked_target_companies.xlsx`, the Potential Clients sheet.

**Live links:**
- **Dealer analysis sheet:** https://docs.google.com/spreadsheets/d/1CzEcVZvWsGrZElhGJN1n6LRM6T159voVSCoISK9_hEc/edit
- **Potential Clients sheet:** https://docs.google.com/spreadsheets/d/1VhXsDESVKdXK_5Uhz698tVVlIc8p1WvQKRenB1hYDBs/edit
- **SOP artifact:** https://claude.ai/artifact/WMe3GF4SMXUTYm5x2J7Wjz
- **Service account for Sheets:** `dubicars-agent@dubicars-sheet.iam.gserviceaccount.com` (key file path in `.env` as `GOOGLE_SERVICE_ACCOUNT_FILE`)

---

## 12. Build plan: 7 days (decision #19)

| Day | Delivered | Done when |
|---|---|---|
| **1** | Repo, DB + migrations, queue, lead-state machine, gates (suppression/opt-out, evidence with offer allow-list, target verification), login, brief form, approvals page, Gmail alert notifier | A brief is entered and approved; a test lead moves through its states; a suppressed lead is blocked |
| **2 · MVP** | Market Mapper, Qualifier, Proxy Researcher (Google reviews + website/booking checks), Report Builder, Copywriter (evidence-checked), Gmail/SMTP sending through pre-warmed inboxes, reply inbox | **One full email campaign runs end to end** on real UAE companies: list → findings → report → messages → sample approved → sent → replies visible |
| **3** | WhatsApp + LinkedIn senders via Unipile (ported from DubiCars), account pools, rotation, adaptive volumes, health checks | Sends on all three channels with rotation and automatic throttling |
| **4** | Buyer Mapper (all relevant people, SOP waves), Contact Finder + email verifier, Person Profiler, Channel Strategist | Verified contacts and person cards with sourced hooks; channel plan per person |
| **5** | Conversation Manager (reply classification, fast replies, follow-ups, booking link, escalations), agent decision proposals (Gate 4), UAE compliance check | Replies handled; a decision proposal waits for approval and resumes on approval; UAE checks enforced |
| **6** | Analyst + KPI dashboard (12 agent cards), basic training harness (test sets for Copywriter and reply classifier), WhatsApp mystery-shop proxy | KPIs visible and traceable; agents gated by test sets |
| **7** | Crash/restart and guardrail tests, deploy to a VPS (Docker, Postgres, HTTPS), demo | Runs 24/7 on the server; guardrail suite green |

**Before any real prospect is messaged:** half a day verifying the safety gates (suppression, opt-out, evidence, target check, compliance).

**Deferred to after week 1 (depth, not structure):** full per-agent test sets and LLM-judge calibration (≥80% agreement), Arabic test sets, tool bake-offs, the Copywriter research sprint at full depth, TOTP, backup restore drills, lawyer review of the UAE pack, more proxy methods, experiment framework at full depth. Real KPI tuning needs live data over time.

**What the user prepares (by day 1–2):** Docker Desktop (else SQLite first, Postgres on the server), OpenAI key, alert Gmail + app password, Unipile active with numbers connected, **pre-warmed inboxes + sending domains** (warm-up can't be compressed), a real test brief (industry, offer, UAE).

---

## 13. Open questions (decide in the relevant step's spec)

- LLM: OpenAI primary (probable; confirm before milestone 5), with a configurable monthly budget cap.
- Which contact-finder / scraper tools to test first (run the comparison test before buying credits).

**Answered (6–8 Nov):** Postgres in Docker; own Gmail/SMTP is the default email sender (Instantly a plug-in); English + Arabic at launch; the human-messaging and humanizer skills are built from scratch in Phase 5; alerts on dashboard + email; personal data of non-repliers erased after 6 months (scrub + hashed suppression entry); private GitHub repo with Actions CI; both build-order changes accepted.
- Starting KPI targets: recalibrated once real results arrive.
- Which pre-warmed inbox provider and how many domains/inboxes/numbers to start with (agent proposes, with costs).

---

## 14. Instructions for the next Claude session

1. Read this whole file first. The decisions in section 2 are settled; don't re-ask them.
2. Create the new project folder `paralax-os` (git repo) and copy this file into it as `docs/PROJECT_CONTEXT.md`.
3. Follow the **7-day plan** in section 12: one combined spec for the week, then build day by day, tests alongside code, a demo at the end of each day. Use parallel subagents for independent work.
4. Each agent ships with at least a basic playbook, examples and KPI in week 1; depth (full test sets, judge calibration) comes after week 1.
5. Keep DubiCars (`Desktop/ScraperForClients`) running and untouched; only read from it to port code.
6. Never put secrets in code or chat. Ask the user to place keys in `.env`.
