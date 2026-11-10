# Owner decisions: 9 November 2026

Decided by Ronit (owner) after the Day 1 report. These override any conflicting playbook default; the hard guardrails listed at the end are unaffected.

## A. Approved operating decisions

| # | Decision | Where it lives |
|---|---|---|
| A1 | SQLite on the laptop until the server, then Postgres | `.env` `DATABASE_URL`; Alembic migrations run on both |
| A2 | UAE sending hours **Mon–Fri 09:00–18:00 Asia/Dubai**, provisional until legal review | `src/paralax/compliance/uae.py` (`UAE_RULES`) |
| A3 | HBR "Short Life of Online Sales Leads" figures are **banned from messages** (paywalled, not verified) | Copywriter playbook; Proxy Researcher and Report Builder playbooks |
| A4 | **No recording** in mystery-shopping; no named staff in findings | Proxy Researcher playbook (PR-031) |
| A5 | Role addresses (info@, sales@) are accepted as verified **only for company-level contacts** (`people.is_company_contact`), never for named people | Contact verification (Day 2 Market Mapper, Day 4 Contact Finder) |

## B. Risks accepted by owner, 2026-11-09

The research flagged four legal/platform-policy risks. The owner has read them and **accepts the risks**. The fully automated approach stays. Each one is a **per-campaign switch** (`campaigns.options`, dashboard → campaign → "Owner switches", admin only, every change logged as `campaign.options_changed`). All are **on by default** and can be turned off at any time without code changes. Agents can never propose changes to these switches (`campaign.` keys are locked in `services/decisions.py`).

| # | Risk (source of the flag) | Owner decision | Switch | Effect when switched off |
|---|---|---|---|---|
| B1 | **Cold WhatsApp first touch.** WhatsApp's Business Messaging Policy (updated 23 Sep 2026) expects the person's opt-in. The WhatsApp Business app terms restrict unapproved third-party apps; Unipile connects as a linked device. (Copywriter C6; Channel Operators K1/K2) | Cold WhatsApp stays a full first-touch channel via Unipile (Day 3), with account pools, rotation and adaptive volumes | `whatsapp_cold_first_touch` | First touch only to numbers the company publicly lists (`compliance:whatsapp_not_public_number`) |
| B2 | **LinkedIn automation.** The LinkedIn User Agreement (§8.2) bans automated invitations and messages. (Channel Operators K3) | Automated invitations and messages via Unipile stay as planned (Day 3) | `linkedin_automation` | Every LinkedIn send is blocked (`campaign_options:linkedin_automation_off`) |
| B3 | **Google review scraping.** Google's terms forbid scraping Maps; the Places API returns only 5 reviews per place. (Market Mapper, Qualifier research) | The Proxy Researcher uses the official Places API first, and review scraping (Apify/Outscraper) where 5 reviews aren't enough | `review_scraping` | The adapter registry refuses the scraper implementations; official API only |
| B4 | **Arabic without native review.** The Arabic phrase lists haven't been reviewed by a native Gulf Arabic speaker. (Copywriter) | The Copywriter may write and send Arabic automatically | `arabic_auto_send` | Arabic messages are blocked at the gate (`campaign_options:arabic_auto_send_off`) for a human to send |

## C. Hard guardrails: unchanged and locked, whatever the switches say

- An opt-out line in every message ("Reply STOP to opt out." / Arabic equivalent).
- STOP / do-not-contact respected immediately on every channel and account.
- Channel-health throttling, and automatic resting on bans, blocks and complaints.
- A pool-wide complaint spike pauses the channel for message review instead of adding accounts.
- A banned account's threads are never continued from another account.
- Platform-enforced limits (provider quotas, LinkedIn's own invite cap) are never exceeded.
- Evidence-only claims, target verification (fails closed), and the UAE allowed hours.

Guardrail tests: `tests/guardrails/test_campaign_options.py`, plus the WhatsApp cases in `tests/guardrails/test_send_gates.py`.

---

# Owner decisions, part 2: 9 November 2026 (after the Day 2 report)

## D. Flags raised by the Day-4 research

| # | Topic | Owner decision | Status | Where it lives |
|---|---|---|---|---|
| D1 | **Reading LinkedIn profiles** (LinkedIn's terms bar automated profile reading, including by visitors not logged in) | **Risk accepted, same as B2.** Prefer **Unipile profile lookups through our own accounts at a modest pace**. Use **Apify LinkedIn scrapers only as a fallback** when Unipile can't get the data. | Risk accepted by owner | Per-campaign switch `linkedin_profile_reading` (default on; off = no LinkedIn profile reading at all, public web only). Source order `unipile` → `apify` in the Buyer Mapper / Person Profiler defaults. The adapter registry refuses LinkedIn profile readers when the switch is off. |
| D2 | **Cold WhatsApp and UAE Cabinet Resolution 56/2024** (one secondary source says it also covers social-media marketing messages) | **Keep cold WhatsApp, but apply the resolution's rules to WhatsApp as if it applies:** UAE allowed hours, an opt-out in every message, and honour any do-not-call list we can access. | **Pending legal review.** The owner will get a lawyer to confirm before scaling volume. | Allowed hours (Mon–Fri 09:00–18:00 Dubai) and the opt-out line already apply to every channel, WhatsApp included (compliance gate). Do-not-call lists are imported with `paralax import-dnc` into the suppression list, which blocks those numbers on every channel. |
| D3 | **Contact data bought from vendors, under UAE PDPL** | **Risk accepted by owner.** Prefer business contact details (work emails, company or business numbers); personal emails and mobiles are also allowed. **Store the source and date for every contact.** **Honour deletion requests across all channels immediately.** | Risk accepted by owner | `contact_points.source` + `collected_at` are required. The target gate blocks a contact with no source (fails closed). `paralax erase` / the erasure service scrubs the person everywhere and suppresses them on all channels at once. Contact Finder defaults prefer business details. |
| D4 | **What counts as a verified WhatsApp number** | Verified when **(a)** the number has a live WhatsApp account **and (b)** it comes from a source tied to that person or company (their website, Google listing, LinkedIn, or a contact vendor). **A matching WhatsApp name raises confidence; a different or missing name never blocks it.** This replaces the SOP's name-or-photo match. | Decided | `domain.contacts.whatsapp_verification` |
| D5 | **LinkedIn "active in the last 90 days"** | When it can't be checked (LinkedIn shows no last-active date), activity is **unknown, not failed**. The current-company match is still required. | Decided | `domain.contacts.linkedin_verification` |

## E. Other notes from the owner (9 Nov)

- The **DubiCars agent was stopped on 8 Nov** and won't autostart. The Unipile subscription has lapsed; the owner will renew it and connect numbers before Day 3's live tests. Chats already on the account are still recorded as foreign and never adopted.
- **Sender name and signature come from the brief** (new brief fields: sender name, sender company, signature). The demo's "Demo" was a placeholder.
  - The brief's sender wins over the job input and the campaign owner's name.
  - Emails end with the signature exactly once. The writer's short "Ali, Paralax" sign-off is replaced, not doubled.
  - The signature is plain text. A URL, domain or email address in it is refused, because message 1 carries no links.
  - The sender fields are part of the brief hash, so changing who writes needs a fresh brief approval.
  - The Day-2 demo now writes as "Ali" with a two-line signature.
- **Day 3 does not start until the owner says so.**

# Owner decisions, part 3: 9 November 2026 (before Day 3)

## F. Decisions on the points raised after the dashboard fixes

| # | Topic | Owner decision | Where it lives |
|---|---|---|---|
| F1 | **Jab 1: the company's own figure in message 1** | **Keep the no-numbers rule** (curiosity gap): message 1 shows the result exists and is about them, but not the number, rank or verdict. Once there is live data, the Analyst may propose an A/B test of "own figure in message 1" through Gate 4. | Copywriter playbook (rule unchanged; noted in its CHANGELOG). |
| F2 | **CO-057 ("sender accounts send only") vs D1** | **One LinkedIn account, on Sales Navigator, both sends and reads.** No fake or dummy accounts, ever. Treat it as a single point of failure: reads and sends share one daily activity budget; Sales Navigator search and lead data first, a full profile only when that isn't enough and only for people on the approved target list who will be messaged; InMail only for Priority 1 people where a connection request isn't suitable, tracking the monthly credit balance; connect the account to Unipile as Sales Navigator and have the adapter report the real limits; design the pool so a second real team member's account can be added later and take the reads. | Channel Operator **CO-057 replaced (v1.2)** and CO-056; Buyer Mapper, Person Profiler, Contact Finder v1.2; Channel Strategist v1.1. In code: `orchestrator/linkedin_budget.py` (one budget = the account's `current_daily_volume`, counted by the health gate and the pool), InMail rules in the health gate (`health:inmail:*`), `config.roles` for a future read-only account. |
| F3 | **Profile-read cap** | **50 a day for this account**, shared by the Buyer Mapper, Contact Finder and Person Profiler, counted inside the account's daily budget, **enforced in code with a guardrail test before Day 3**. At the cap, wait for the next day. If a campaign is blocked more than 24 hours, raise a Gate 4 proposal to use the Apify fallback. | `orchestrator/linkedin_budget.py` (`reserve_profile_read`; refused reads are logged in `account_actions` as `deferred`); the adapter registry wraps every account-based profile reader so no read skips the cap, and refuses Apify readers until a `linkedin_profile.apify_fallback` decision is approved; the scheduler checks every tick and raises one proposal per campaign. Guardrail tests: `tests/guardrails/test_linkedin_budget.py`. |
| F4 | **Business-named WhatsApp** (Contact Finder CF-025) | **Agreed:** a WhatsApp account named after the company stays with the person unless the number is the company's listed number. | Contact Finder CF-025 (CHANGELOG v1.2). |

**Left for Day 3** (needs the live Unipile account): connecting the account as Sales Navigator, and the adapter reading its real limits (invitations, messages, InMail credit balance and renewal date) into `platform_limit`. Until the adapter reports a credit balance, InMail is blocked (unknown balance = no InMail).

# Owner decisions, part 4: 9 November 2026 (answers on the status page questions)

## G. LinkedIn account and research questions

| # | Topic | Owner decision | Where it lives |
|---|---|---|---|
| G1 | **Profile reads through the one Sales Navigator account** | It is our only LinkedIn account, so profile reads through it are **allowed within the 50-a-day cap and the shared daily budget**, even if it is the founder's own account. The rule "never the founder's personal account" is removed. (The owner's message left whose account it is as a placeholder; the rule no longer depends on it.) | Buyer Mapper, Person Profiler, Contact Finder v1.3; Channel Operator CO-057 v1.3; `founder_account_allowed: true` in their defaults; test cases updated. Cap and budget unchanged (`orchestrator/linkedin_budget.py`). |
| G2 | **A search engine's preview of a LinkedIn profile** | **Not a profile read**: it uses no account of ours and does not count toward the cap. It is a **valid public source** when it shows the current company and that matches. | Contact Finder CF-029/CF-030, Buyer Mapper BM-016, Person Profiler PP-002, CO-057; `domain.contacts.LINKEDIN_SEARCH_PREVIEW`. |
| G3 | **"Activity older than 90 days"** | A profile is **stale only if its most recent visible activity (a post or a job change) is more than 90 days old**. If nothing is visible, activity is **unknown, not stale**. | Contact Finder CF-029; `domain.contacts.days_since_visible_activity` + `linkedin_verification`; guardrail test in `tests/guardrails/test_contact_verification.py`. |
| G4 | **Booking link, Google Sheet, server** | The owner will provide them before Days 5, 6 and 7. **Remind the owner the day before each is needed**: the booking link at the end of Day 4, the Sheet at the end of Day 5, the server and domain at the end of Day 6. | Status page ("Waiting on you"); end-of-day reports. |

# Owner decisions, part 5: 10 November 2026 (WhatsApp day)

| # | Topic | Owner decision | Where it lives |
|---|---|---|---|
| H1 | **Plan** | WhatsApp first: the complete WhatsApp system is built on Day 4. Nothing from the original plan is dropped. | `docs/BUILD_PLAN_REVISED_2026-11-10.md`, status page |
| H2 | **WhatsApp transport** | **WAHA**, self-hosted in Docker (GOWS engine by default; NOWEB, or WEBJS as fallback, through config). It sits behind the existing WhatsApp adapter; Unipile stays as an alternative; the test adapter stays for tests. LinkedIn stays on Unipile. | `adapters/impl/waha.py`, `deploy/waha/`, runbook "Run WAHA locally" |
| H3 | **Numbers** | Dedicated Paralax numbers only. The DubiCars number is never used for Paralax (`PARALAX_NEVER_SEND_FROM`); the DubiCars chat protection stays. | `domain/never_send.py`, health gate, connect flow |
| H4 | **Number-check pacing** | The "is this on WhatsApp" check has its own daily cap (50 per checker) and random 20–60 s gaps. It runs from a separate check-only number where possible. Results are cached for 90 days, so no number is checked twice. | `orchestrator/whatsapp_checks.py`, Contact Finder defaults v1.4 |
| H5 | **New-number warm-up** | 10 new chats/day on days 1–3, 15 on days 4–7, no new chats in the first 24 h after a (re)connect. Raises toward 20–50 only through a Gate 4 proposal. Each number's age and stage are shown on the Accounts page. | `orchestrator/warmup.py`, send planner, Accounts page |
| H6 | **Explee** | A paid data connector, data only. Built after the WhatsApp system, with a budget and a monthly cap. | revised plan |
| G5 | **Stale LinkedIn activity** | Stale (most recent visible post or job change older than 90 days) only **lowers confidence**; it never removes the contact. Test data is never changed to make a case pass: cf-tc-016 is restored with its 2019 job start and now expects "stale". | `domain.contacts.linkedin_verification`, Contact Finder CF-029 + CHANGELOG v1.5 |
| G6 | **Weekends and Friday** | Planned sends never go out on Saturday or Sunday, and on Friday only before 11:30 (recipient's local time). The law (Cabinet Resolution 56/2024) allows 09:00–18:00 on any day and covers marketing text and social-media messages. TDRA's SMS policy (2022) bars 21:00–07:00. Neither sets a day limit, so this rule is etiquette, deliberately stricter. The provisional compliance hours (A2: Mon–Fri 09:00–18:00) still apply to every message. | `orchestrator/send_planner.py`, Channel Operator `windows.whatsapp` |
| G7 | **First-touch channel until the Channel Strategist (Day 5)** | Ticking WhatsApp on the brief is enough. Each lead gets one first message: on WhatsApp if ticked and the lead has a verified WhatsApp number, otherwise email if ticked. One batch and one sample per channel. | `orchestrator/pipeline.py` `draft_first_touches` |

# Owner decisions, part 6: 10 November 2026 (after the WhatsApp dry run)

| # | Topic | Owner decision | Where it lives |
|---|---|---|---|
| G8 | **Reply hours** | No first messages on Saturday or Sunday (as before). Replies to people who messaged us first may go out **every day 09:00–21:00 Dubai time**. STOP is processed immediately at any hour. | UAE pack `reply_hours`; send path reschedule; Conversation Manager timing |
| G9 | **No time promises** | Automated drafts never promise "today", "tonight", a time or a weekday unless a human has actually committed to it; they say "shortly" or "during working hours". | Conversation Manager CM-049 (v1.2), draft-text check, test |
| G10 | **PARALAX_NEVER_SEND_FROM** | Intentionally empty: only dedicated Paralax SIMs are ever connected. An empty value blocks nothing and is not a blocker. | `domain/never_send.py`, test |

**What the law says about G8.** TDRA's 2022 SMS policy bars marketing text messages between 21:00 and 07:00, so a 21:00 close sits inside it. Cabinet Resolution 56/2024, a Cabinet rule rather than TDRA guidance, limits *marketing* calls and messages to 09:00–18:00. Its text has no carve-out for replies in a conversation the person started. A reply to someone who wrote first is arguably service rather than marketing, but that reading is ours, not stated. **Lawyer review item.**

# Owner decisions, part 7: 10 November 2026 (Day 5 points and the 7 lawyer questions)

| # | Topic | Owner decision | Where it lives |
|---|---|---|---|
| J1 | **Data clean-up scope** | Never-contacted leads are counted from creation. Company-level contacts are business data and are **not** erased by the 6-month rule: main office line, info@/sales@ and similar role mailboxes, and the number on the company's Google, listing page or website. Only personal data is erased: a named person's own mobile and email, their person card, anything tied to an individual. Exception: a sole owner's personal mobile used as the "company number" counts as personal. | `services/retention.py`, tests |
| J2 | **Most senior person when no manager exists (Buyer Mapper)** | A senior individual contributor (e.g. senior accountant) is not wave 2 by default (no manager term; BM-009 stands). Exception, for **every function**: if no manager, supervisor or head is found for that function at the company, the most senior person in the function may be mapped as W2 with role_confidence "uncertain". | Buyer Mapper CHANGELOG, tests |
| L1 (Q1) | **Scope of Resolution 56/2024** | Owner's reading: it applies to consumers, not B2B outreach. The 09:00–18:00 window for first messages and follow-ups is kept anyway, as our own standard. | UAE pack |
| L2 (Q2) | **Reply hours** | Kept: 09:00–21:00 for replies to people who wrote to us first (G8). | UAE pack `reply_hours` |
| L3 (Q3) | **Weekends** | **No messages of any kind on Saturday or Sunday**: not first messages, not follow-ups, not replies. Weekend replies wait and go out Monday from 09:00, oldest first, still paced (no burst). STOP/opt-out is processed immediately at any hour (it is not a send). The Friday rule is unchanged (first messages before 11:30). | UAE pack, send planner, Conversation Manager timing, dry run |
| L4 (Q4) | **Lawful basis** | No change: a B2B legitimate-interest record per lead. | `compliance/lawful_basis.py` |
| L5 (Q5) | **Who we message** | Both published business numbers **and** personal mobiles of the right people; not restricted to business numbers. Imported DNC lists (`paralax import-dnc`) and STOP on every channel are always honoured. The contact source and date stay on every number. | owner switch B1 (on), target gate (source + date required), DNC import |
| L6 (Q6) | **Retention** | 6-month erasure for people who never replied; the hashed suppression entry is kept forever. Business contacts are kept, as in J1. | `services/retention.py` |
| L7 (Q7) | **Reading the official texts** | Left as is. | UAE pack |
| L8 | **WhatsApp frequency cap per recipient** | At most 1 message a day and 2 a week to the same number, counting first messages and follow-ups. Replies to someone who wrote to us don't count. A Gate 8 (compliance) rule with tests. | compliance gate, tests |

All seven legal questions stay on the status page under "Waiting on you: lawyer review before scaling volume", with these answers next to each.

| # | Topic | Owner decision | Where it lives |
|---|---|---|---|
| M1 | **How research is chosen** (10 Nov) | The Proxy Researcher plans the research for each campaign itself, for any industry. The industry table is worked examples and a fallback, not the decision. The owner's "How should we research?" brief field wins; an instruction that breaks a locked rule is explained (rule, reason, closest allowed alternative), never silently ignored. The plan needs approval on the Approvals page. A re-plan that only uses methods already approved for that campaign is auto-approved. New methods go through Gate 4 (PR-045: what, why, evidence format, conduct check, cost, risk, pilot on 3–5 companies). The WhatsApp mystery-shop is the planner's `whatsapp_enquiry` method, run from a dedicated mystery-shop number only. Built on Day 6; the Sheets export and Explee move to Day 7 morning. | `docs/BUILD_PLAN_REVISED_2026-11-10.md` Day 6 |
