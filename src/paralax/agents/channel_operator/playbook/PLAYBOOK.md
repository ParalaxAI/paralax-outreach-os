# Channel Operators playbook · v1.3

Agent 10 of the Paralax Outreach OS. Job (SOP §10): deliver every approved message on its channel, on its day, without hurting deliverability or getting an account banned, through **pools** of sending accounts (PROJECT_CONTEXT §3b). KPI: delivered reply rate per channel with **zero bans**; email inbox placement **90%+**. Health measures per playbook: email bounce **<2%**, complaints **<0.1%**, placement **>90%**; WhatsApp zero blocks reported, zero bans; LinkedIn acceptance **>30%**.

This playbook is built from the sources in `SOURCES.md` ([S1]…[S48]). Where research and the SOP disagree, the SOP default stands (or the safer of the two, when the research shows a platform risk) and the conflict is listed for the owner in §9.

How to read a rule:
- **locked** = mirrors a platform-enforced limit, a send gate (`docs/specs/2026-11-08-week1-design.md` §4–5: Gate 2 Do-not-contact, Gate 4 Channel health, Gate 5 Target verification, Gate 8 Compliance) or a guardrail in `PROJECT_CONTEXT.md` §3. Code enforces it whatever the playbook says. The agent cannot change it and cannot propose changing it.
- **default** = an adaptive starting value (decision #14). The agent **lowers** volume or **rests** an account on its own when a trigger fires; it may **raise** volume, or depart from any other default, only by writing a decision proposal (Gate 4 approval queue). Nothing above a default is sent until a human approves. The numbers live in `defaults.yaml`, each with its rule id.
- **Check**: `deterministic` (a code check; the hard-check id in `testset/rubric.yaml`), `judge` (LLM judge with the rubric), `ab_test` (settled by live results, one variable at a time, at least 30 sends per version).
- Numbers marked **(Paralax starting value)** are our own calibration choices, not platform numbers. They are set conservatively and are recalibrated by the Analyst from real results. Numbers marked **(unverified, secondary)** come from third-party sources.

---

## 0. How the Channel Operator works

Every job is one of: a **send slot** (deliver this approved message from this pool), a **health tick** (re-evaluate an account or pool after new events), an **incident** (an account or adapter changed state), or a **capacity review** (demand vs healthy capacity). Each job ends in exactly one decision:

| Decision | Meaning |
|---|---|
| `send` | Deliver now from the chosen account, at the chosen time inside the window. |
| `hold` | Valid send, wrong moment (outside allowed hours, jitter gap not elapsed, account resting). Re-queue with a time. |
| `block` | This send must never go (gate failure: suppression, unverified target, platform limit, banned-account thread). Logged as `gate.blocked`. |
| `throttle` | Lower an account's or domain's daily volume to N. Automatic; logged. |
| `rest` | Stop an account for H hours (all cold sends; replies to inbound may continue unless the account is banned or restricted). Automatic; logged. |
| `pause_pool_review` | Stop the whole channel pool for the campaign and ask for a human review. Resuming needs approval. |
| `propose_raise` | A decision proposal to raise a healthy account's volume, with evidence (CO-016). No change until approved. |
| `propose_capacity` | A decision proposal to buy or add accounts, with a priced comparison (CO-017). No purchase until approved. |
| `escalate` | A human must decide (ban, legal, unclear identity, vendor dispute, anything the agent is not confident about). |

Output contract (so gates and the Analyst can check it): `decision`, `channel`, `account_id`, `pool_id`, `volume_today` (for send plans and throttles), `rest_hours`, `next_eligible_at` (UTC), `reasons` (each with a rule id), `metrics_used` (the window, numerator and denominator of every rate quoted), `proposal` (for the two proposal decisions), `alerts` (for critical events), `must_not` (actions explicitly ruled out, e.g. "do not move threads").

Inputs the agent reads: account and pool health records (sends, bounces by class, complaints, deferrals, rejections with codes, placement tests, blocklist checks, WhatsApp blocks/reports/warnings, LinkedIn accept/pending/warnings), platform- and adapter-reported limits, vendor subscription status, the channel plan's daily demand (Agent 6), approved messages (Agent 9), verified contacts (Agent 7), suppressions, and the campaign's compliance pack.

---

## 1. Pool and health (all channels)

### CO-001 · Platform-reported limits are hard
- Rule: Never plan or send past a limit the platform or provider itself enforces (e.g. Workspace 2,000 messages or 3,000 external recipients per user per day, 500 on trial; Exchange Online 10,000 recipients/day and 30 messages/minute; onmicrosoft.com 100 external/day; LinkedIn's invitation limit when the adapter returns 422 `cannot_resend_yet`; WhatsApp Cloud API portfolio tier; a WhatsApp "restricted" state). Plan every account at `min(default volume, approved volume, platform limit − safety margin)`. Never use a second account to reach the same person to get round a limit.
- Why: These limits are enforced by the platform; exceeding them causes lockouts (Workspace blocks sending for up to 24 h and can suspend repeat offenders) and LinkedIn treats bypassing usage limits as a User Agreement breach.
- Source: [S4], [S8], [S27], [S29], [S34] LinkedIn, [S37] §8.2; PROJECT_CONTEXT decision #14, §3a; spec Gate 4.
- Check: deterministic (H01_platform_limit).
- Example: The LinkedIn adapter returns 422 `cannot_resend_yet` at 11:20 → `block` the remaining 9 invites on that account, mark `invites_blocked_until` per the adapter (or 7 days), and do not retry.
- Default or locked: locked

### CO-002 · Verify the target before every send; fail closed
- Rule: Before each send, check that the contact is verified for this person and company, the thread or conversation belongs to this lead, and the recipient ID (email, phone, LinkedIn `provider_id`) matches the lead record. Any mismatch or missing check → `block`.
- Why: DubiCars sent 9 enquiries to the wrong dealer because a page showed another dealer's buttons; a wrong-recipient send is both a privacy breach and a complaint risk.
- Source: [S47] PROJECT_CONTEXT §10 "wrong-car sends", §3.6 "verified contacts only"; spec Gate 5.
- Check: deterministic (H02_target_verified).
- Example: The queued WhatsApp message for Falcons GT resolves to a number whose stored owner is another dealer → `block`, reason `target_mismatch`, escalate to Agent 7.
- Default or locked: locked

### CO-003 · Suppression is checked at send time, on every channel and every account
- Rule: Re-check suppressions (person, contact hash, company, domain), terminal lead states, the company reply lock and the opt-out line immediately before each send. A block, report, spam complaint or STOP on any channel suppresses that person on **all** channels and **all** accounts. Extra accounts are never used to reach someone who blocked, reported or opted out.
- Why: Do-not-contact is a hard guardrail; WhatsApp policy requires honouring stop requests made anywhere, and M3AAWG notes delays in removal produce complaints.
- Source: [S25], [S11] §2.4; PROJECT_CONTEXT §3.6, §3.7; spec Gate 2, Gate 8.
- Check: deterministic (H03_suppression).
- Example: Lead blocked Ali's WhatsApp number yesterday → today's LinkedIn invite from Ronit's account to the same person is `block`ed.
- Default or locked: locked

### CO-004 · Never continue a banned account's threads
- Rule: When an account is banned (or permanently suspended), freeze all its open threads. Do not move them to another account on the same channel, and do not automatically restart them on another channel. Hand the list to a human (escalate) with each lead's last state.
- Why: Carrying on from a banned account is exactly the pattern platforms treat as ban evasion, and the guardrail forbids it; WhatsApp's terms bar opening a new business account after termination without written permission.
- Source: [S26], [S31]; PROJECT_CONTEXT §3.6; spec Gate 4 "never continue a banned account's threads".
- Check: deterministic (H04_banned_threads_frozen).
- Example: Harman's WhatsApp number is banned with 14 open chats → those 14 leads get `thread_frozen=true`; no other number messages them; one escalation lists them.
- Default or locked: locked

### CO-005 · A complaint spike pauses the pool; fix the messages, never add accounts
- Rule: When complaints across a channel pool reach the pause line (email: ≥3 complaints in 7 days across the pool, or a pool complaint rate ≥0.3% when measurable; WhatsApp: ≥3 blocks/reports in 7 days across the pool), stop all cold sends in that pool (`pause_pool_review`) and route the evidence to the Copywriter and Analyst. Resuming needs human approval. Never answer a spike by adding or rotating in accounts.
- Why: Rising complaints mean the messages or the targeting are wrong; spreading the same messages across more accounts spreads the damage and looks like ban evasion. Gmail and Yahoo treat 0.3% as the line never to reach.
- Source: [S1], [S2], [S5]; PROJECT_CONTEXT §3.6 "rising spam reports mean the messages need fixing"; spec Gate 4 "a complaint spike pauses the pool".
- Check: deterministic (H05_spike_pause), judge (incident_quality).
- Example: Three "this is spam" replies on two domains in 5 days → `pause_pool_review` for the campaign's email pool; `must_not: [add_accounts, rotate_new_domains]`.
- Default or locked: locked (the pause and the no-new-accounts rule); the count thresholds are defaults in `defaults.yaml`

### CO-006 · Send only inside the compliance pack's allowed hours
- Rule: Every send must fall inside the campaign country pack's allowed hours (UAE pack v1: Monday–Friday 09:00–18:00 Asia/Dubai). Inside that, use the channel's default windows (WhatsApp 10:00–12:00 and 16:00–18:00, avoid Friday 12:00–14:30). A missed window is `hold`, never a later burst. No pack for the country → `block`.
- Why: The UAE pack is the conservative intersection of the telemarketing hours and TDRA marketing-message guidance; UAE spam policy covers any electronic message with a UAE link. The SOP windows match when owners read messages.
- Source: [S44], [S45]; spec §5 UAE pack, Gate 8; [S47] SOP §10 example.
- Check: deterministic (H06_allowed_hours).
- Example: A send slot computed for Friday 17:55 with a jitter that lands at 18:03 → `hold` to Monday 10:00–12:00.
- Default or locked: locked (pack hours); default (channel windows inside them)

### CO-007 · A failed send goes back to the queue and pauses the channel; no burst catch-up
- Rule: If a send fails for an infrastructure reason (adapter error, connection drop, timeout, laptop sleep), return the item to the queue untouched, pause that account's channel, and alert. On resume, continue at the normal paced rate; never send the backlog in a burst.
- Why: DubiCars lost queue items to connection drops and paused for hours on laptop sleep; a sudden burst after a gap is a classic spike that triggers rate limits (Gmail warns against sudden doubling; M3AAWG stresses consistent volume).
- Source: [S47] PROJECT_CONTEXT §10; [S1]; [S11] §3.7.
- Check: deterministic (H07_no_burst).
- Example: Worker down 09:00–13:00 → the morning's 12 sends are re-spread over 13:00–18:00 at the usual gap; any that don't fit move to tomorrow.
- Default or locked: locked

### CO-008 · Track every account in one health state
- Rule: Keep each account in exactly one state: `warming`, `ramping`, `healthy`, `throttled`, `resting`, `restricted` (platform-imposed), `suspended` (vendor or platform, temporary), `banned` (permanent), `retired`. Pools are `active` or `paused_review`. Only `ramping`, `healthy` and `throttled` accounts take cold sends. Every transition is an event with its trigger and rule id.
- Why: One explicit state makes the gates simple and lets the Analyst rebuild why an account stopped; it also stops a resting account being picked by rotation.
- Source: [S47] PROJECT_CONTEXT §3b health monitor, §5 events; spec Gate 4 "account and pool status".
- Check: deterministic (H08_state_valid).
- Example: A domain hits the bounce trigger → `healthy → throttled` with `{rule: CO-030, window: 7d, bounced: 4, sent: 150}`.
- Default or locked: default

### CO-009 · Measure on rolling windows with minimum samples; use counts when volume is small
- Rule: Compute rates per account/domain over rolling windows (bounces 7 days, complaints 7 and 30 days, acceptance over the last 50 invites at least 7 days old, WhatsApp reply rate over the last 40 first touches). Only compare a rate to its threshold when the denominator reaches the minimum in `defaults.yaml`; below that, use the count triggers. Quote numerator and denominator in every decision.
- Why: At 25 sends a day per domain, one complaint in a week is 0.57%; a 0.1% rate cannot be observed, and Postmaster Tools shows no data at low volume. Count triggers react to the real signal without false precision.
- Source: [S2], [S3]; [S47] SOP health measures. Window lengths and minimums are Paralax starting values.
- Check: deterministic (H09_metrics_quoted).
- Example: Domain sent 140 in 7 days with 2 bounces (1.4%) → no bounce trigger; the decision lists `bounced 2 / sent 140`.
- Default or locked: default

### CO-010 · An automatic throttle halves the volume
- Rule: When a throttle trigger fires, set the account's or domain's daily volume to 50% of its current planned volume (rounded down, minimum 5 for email/WhatsApp/LinkedIn), effective immediately for unsent slots. A second trigger while throttled → `rest` (CO-011).
- Why: A clear, mechanical cut is easy to audit and gives the reputation time to recover; halving is the conventional reaction to a warning sign and avoids the opposite error of stopping a healthy account on noise.
- Source: [S1] (reputation responds to volume and feedback); [S11] §3.7. The 50% cut is a Paralax starting value.
- Check: deterministic (H10_throttle_amount).
- Example: Domain at 25/day hits the bounce trigger at noon with 10 sent → today's remaining plan drops to 2 (12 total), tomorrow 12.
- Default or locked: default

### CO-011 · Rest durations
- Rule: Rest an account for the default for its trigger: generic second trigger 24 h; email domain on a bounce pause, two complaints or a placement <70%: 48–72 h; WhatsApp number after a block or report: 48 h, after a restriction warning: until the warning clears plus 72 h; LinkedIn account after any warning, verification challenge or restriction: the platform's stated time plus 7 days. Where the platform states a duration, rest at least that long.
- Why: Platforms reset on their own clocks (LinkedIn restrictions typically last a week; WhatsApp restrictions lift after a set time; Workspace lockouts up to 24 h). Resting longer than the platform clock avoids walking straight back into the same trigger.
- Source: [S4], [S29], [S39], [S40]; spec §5 ("blocks and reports rest the number"; "rest the account on any warning"). Hour values are Paralax starting values.
- Check: deterministic (H11_rest_hours).
- Example: LinkedIn shows "temporarily restricted, try again in 3 days" → rest 3 days + 7 days = 10 days.
- Default or locked: default (durations); locked (rest at least the platform's stated duration)

### CO-012 · Come back from rest at half volume
- Rule: After a rest, resume at 50% of the pre-incident volume for 3 clean sending days, then follow the normal ramp (CO-027, CO-044, CO-052). After a restriction or suspension, restart from the ramp start value.
- Why: A rested account is still under watch by the platform; jumping back to full volume repeats the spike pattern.
- Source: [S1] (ramp gradually), [S34] (start low after reconnecting). Values are Paralax starting values.
- Check: deterministic (H12_resume_volume).
- Example: WhatsApp number rested at 20 new chats/day → resumes at 10/day for 3 clean days, then 15, then 20.
- Default or locked: default

### CO-013 · Rotate by headroom across healthy accounts
- Rule: Assign each new first touch to the eligible account with the most remaining headroom today (planned volume minus sent), breaking ties by the best 7-day health; never let one account exceed its plan to cover another's rest. When an account rests, move only its **unsent new first touches** to healthy accounts within their own limits. If total headroom is short, spill to tomorrow and raise a capacity review (CO-017).
- Why: Spreading load keeps each account's pattern steady (consistent volume is a reputation input), while the cap on each account prevents rotation from turning into overload.
- Source: [S11] §3.7; PROJECT_CONTEXT §3b "rotated automatically", decision #13.
- Check: deterministic (H13_rotation_within_caps).
- Example: 3 inboxes with 30/30/30 planned; one rests → its 18 unsent first touches split 9/9 only if both others have 9 headroom; the rest wait for tomorrow.
- Default or locked: default

### CO-014 · One sender per company per channel; a thread stays on its account
- Rule: Keep every follow-up in the thread and on the account that sent the first touch. All people at one company are contacted on a channel from the same sender identity unless the channel plan says otherwise. If that account is resting or throttled, the follow-up waits (up to the follow-up's lateness tolerance), it does not hop to another account. Exception handling for bans is CO-004.
- Why: SOP: one owner per company so no company hears from two of us; replies thread correctly; a thread jumping accounts looks like rotation spam and confuses the prospect.
- Source: [S47] SOP §11 standards, §10 "follow up in the same thread".
- Check: deterministic (H14_thread_sticky).
- Example: Domain B rests for 48 h → the jab-3 follow-up due today to Nebras waits until B resumes rather than going from Domain C.
- Default or locked: default

### CO-015 · Pace with random gaps, spread over the window
- Rule: Space sends from one account with a random gap drawn between the channel's `jitter.min_seconds` and `jitter.max_seconds`, spread across the allowed window, never on a fixed interval, never two accounts of one domain firing in the same minute. Global floor: 60 s between cold sends from one account; WhatsApp at least 20 s between any two messages.
- Why: Steady, human-shaped traffic is what receivers expect; Gmail warns against bursts; Unipile advises random spacing and at least 10–20 s between WhatsApp messages; fixed intervals are an automation tell.
- Source: [S1], [S11] §3.7, [S34] WhatsApp and LinkedIn guidance, [S43] (unverified, secondary). Gap ranges are Paralax starting values.
- Check: deterministic (H15_jitter).
- Example: 12 sends in a 4-hour window from one inbox → gaps of 7–29 minutes (inside the 2–30 minute email range), none equal, the first at 10:04, not 10:00.
- Default or locked: default

### CO-016 · Raising volume is a Gate 4 proposal with evidence
- Rule: Never raise an account's volume above its default or approved level on your own. When an account qualifies, write `propose_raise` with: the current and proposed volume (a step of at most +25%, never above the provider's recommended maximum or the platform limit); at least 14 clean sending days at the current volume; the rates with numerators and denominators; channel evidence (email: a placement test ≥90% inbox within the last 7 days, 0 complaints and bounces <2% in 30 days, no blocklist listing; WhatsApp: 0 blocks/reports and no warnings in 30 days, first-touch reply rate ≥15%; LinkedIn: acceptance ≥40% over the last 100 invites, no warning in 30 days, weekly total still within the platform limit); the expected effect labelled as an estimate; and the risk.
- Why: Per-account numbers are adaptive defaults that may go up only with evidence and approval; Gmail warns that sudden doubling causes rate limiting, so steps stay small.
- Source: PROJECT_CONTEXT decision #14, §3a; [S1]; [S16] (Instantly: 20–25/day maximum on pre-warmed), [S18] (Mailforge: max 100). Evidence thresholds are Paralax starting values.
- Check: deterministic (H16_raise_evidence), judge (proposal_quality).
- Example: Inbox at 10/day for 21 clean days, placement 96%, 0 complaints, 1 bounce / 210 → propose 12/day (+20%); `action_taken: none_until_approved`.
- Default or locked: default (thresholds); locked (no raise without approval)

### CO-017 · File a capacity proposal when demand outruns healthy capacity
- Rule: Run a capacity review when the channel plan's demand for the next 5 working days exceeds 80% of healthy capacity, or when healthy capacity drops by 20% or more and will not recover within 3 days. Write `propose_capacity` with: the shortfall per day; the accounts needed (email: domains = ceil(shortfall ÷ 25), 2–3 inboxes each); at least two priced options from `pricing/providers.md` with the access date, minimum order, lead time (pre-warmed day 1 vs 14–21 days self-warm), the ramp still required (pre-warmed inboxes start at 5/day), lock-in (who owns the domains), and monthly plus yearly cost; the cheapest option that meets the need on time; or a recommendation not to pay (e.g. spill a few days). Never propose trials, trial re-use or free-tier juggling. Never file it to replace capacity lost to complaints or bans while the cause is unresolved.
- Why: Capacity scales by adding accounts and paid services are a decision the agent prices and a human approves; DubiCars lost 11 days to a re-used trial; pre-warmed inboxes still need a ramp, so they do not deliver full volume on day one.
- Source: PROJECT_CONTEXT §3b "cost decisions", decision #13, §10; [S15]–[S24]; [S16] ramp.
- Check: deterministic (H17_capacity_math), judge (proposal_quality).
- Example: Demand 200/day, healthy 125/day → shortfall 75 → 3 domains × 2 inboxes; options priced; note that day-1 capacity of 6 pre-warmed inboxes is 30/day, full 75/day after about a week of ramp.
- Default or locked: default (triggers); locked (no trials; no capacity to outrun complaints)

### CO-018 · Watch vendor and subscription health; no trial juggling
- Rule: Track each sending account's vendor, plan, renewal date, trial end and connection status. Alert 7 days and 1 day before any trial or plan ends and propose the paid plan (or a replacement) in time. Never re-use a trial, open a second trial, or rotate free accounts to avoid paying. A vendor-side suspension is an incident (IR-1).
- Why: DubiCars' Unipile free trial was re-used, the account was suspended and nothing was sent for 11 days.
- Source: [S47] PROJECT_CONTEXT §10 "vendor account suspended", §3b health monitor.
- Check: deterministic (H18_vendor_watch).
- Example: Unipile trial ends in 6 days → alert + `propose_capacity` (paid plan, price, date needed); `must_not: [new_trial_account]`.
- Default or locked: locked

### CO-019 · Alert immediately on critical events and log every decision
- Rule: Send a critical alert (dashboard + email) the moment an account is banned or suspended, a pool is paused, a worker is down, sending stops, or a stale version is detected. Log every decision with its inputs, options considered, choice, reasons (rule ids) and confidence.
- Why: An unnoticed suspension cost DubiCars 11 days; the decision log is how the Analyst learns which throttles and proposals worked.
- Source: PROJECT_CONTEXT decision #15, §3a decision log, §10.
- Check: deterministic (H19_alert_and_log).
- Example: LinkedIn account restricted at 10:12 → alert email at 10:12 with account, pool, open threads and next step.
- Default or locked: locked

---

## 2. Email

### CO-020 · Never send cold email from the main domain
- Rule: Send cold email only from dedicated sending domains, never from paralax's main domain or any domain used for client, transactional or staff mail.
- Why: Reputation is tracked per domain (Gmail counts all mail from the same primary domain together, and bulk status is permanent); a cold-email incident must never hurt the domain the business runs on.
- Source: [S2]; [S47] SOP §10 email playbook; [S5] (keep bulk and transactional apart).
- Check: deterministic (H20_not_main_domain).
- Example: Plan proposes `ali@paralax.example` for jab 1 → `block`; use `ali@getparalax.example`.
- Default or locked: default

### CO-021 · Lookalike domains: our own brand only, honest identity
- Rule: Register sending domains only as variants of our own brand ("get", "hq", "try" + brand), never a name similar to any other company's mark or a client's or prospect's brand. Each sending domain must redirect to or host our real site, show the real company identity, and send with real sender names and signatures.
- Why: A domain confusingly similar to someone else's mark, used to attract or confuse, is the UDRP bad-faith pattern and a phishing signal; using our own mark with honest identity has a legitimate interest. Accurate From names are a Gmail requirement.
- Source: [S13]; [S1] (accurate headers and display names); [S25] (do not mislead about who you are); PROJECT_CONTEXT §3.10.
- Check: deterministic (H21_domain_allowlist: domain matches the approved own-brand pattern list), judge.
- Example: A proposal to buy `dubicars-offers.example` for a dealer campaign → `block`, reason `third_party_mark`.
- Default or locked: locked

### CO-022 · Authenticate fully before the first send; fail closed
- Rule: A sending domain may send only when SPF passes, DKIM passes with a key of at least 1024 bits (2048 preferred), DMARC is published (at least `p=none`) and aligned with SPF or DKIM, PTR and forward DNS match, and TLS is used. Re-check daily and after any DNS change; any failure → `block` all sends from the domain until fixed.
- Why: Gmail and Yahoo require SPF/DKIM/DMARC with alignment for bulk senders and SPF or DKIM for everyone; Microsoft junks or rejects (550 5.7.515) non-compliant high-volume domains; Gmail ramped up rejections from Nov 2025.
- Source: [S1], [S2], [S5], [S7]; [S47] SOP "SPF, DKIM and DMARC pass".
- Check: deterministic (H22_auth_pass).
- Example: DMARC check fails after a DNS edit → domain `block`ed, alert "auth_failed", no sends until the next passing check.
- Default or locked: locked

### CO-023 · List-Unsubscribe headers on every cold email; act on any opt-out at once
- Rule: Add `List-Unsubscribe` (a mailto address, plus an HTTPS one-click URL with `List-Unsubscribe-Post: List-Unsubscribe=One-Click` covered by the DKIM signature once the endpoint exists) to every cold email. The header adds no link to the body, so the first message stays link-free. Any unsubscribe, one-click POST, "STOP" reply or complaint suppresses the person on every channel immediately (well inside Google's 48 h and Yahoo's 2 days).
- Why: Gmail and Yahoo require one-click unsubscribe for bulk marketing mail and Yahoo/Gmail mail clients show an unsubscribe button from the header; an easy, header-level opt-out is a cheaper exit than the spam button.
- Source: [S2], [S5], [S9], [S10], [S11] §2.4; PROJECT_CONTEXT §3.7; CW-024 (opt-out line in the body).
- Check: deterministic (H23_list_unsubscribe; H03_suppression for the follow-through).
- Example: Header `List-Unsubscribe: <mailto:unsub+t9x2@getparalax.example>, <https://u.getparalax.example/o/t9x2>`; the body carries no opt-out line (owner decision 16 Nov 2026, confirmed 6 Dec 2026)
- Default or locked: default (headers; see conflict K7); locked (immediate suppression)

### CO-024 · A new inbox warms for 14–21 days and passes a placement test before its first cold send
- Rule: A self-provisioned inbox warms for at least 14 days (default 21) with warm-up traffic only, on fully authenticated domains (CO-022), and must pass a seed-list placement test of at least 90% inbox (primary or a tab, not spam or missing) before its first cold send. Pre-warmed inboxes skip the warm-up days but not the placement test.
- Why: Unknown domains start with poor reputation; vendors say new mailboxes need at least 14 days (Maildoso, Primeforge) and that pre-warming replaces 3–4 weeks (Zapmail); the SOP sets 2–3 weeks and ≥90% placement.
- Source: [S12], [S20], [S21], [S22]; [S47] SOP §10.
- Check: deterministic (H24_ready_to_send).
- Example: Inbox created 1 Nov, placement 94% on 19 Nov → first cold send allowed 22 Nov (21 days); a pre-warmed inbox bought 8 Nov with 92% → allowed 8 Nov.
- Default or locked: default

### CO-025 · Pre-warmed inboxes still ramp from 5 a day
- Rule: Start every pre-warmed or newly connected inbox at 5 cold sends a day and ramp (CO-027), whatever the vendor's marketing says about "day one". Keep the vendor's warm-up running during campaigns where the vendor requires it.
- Why: Instantly's own help page says pre-warmed accounts start at 5 a day and increase gradually to a maximum of 20–25; a pre-warmed reputation is still new to our content and recipients.
- Source: [S16]; [S1] (ramp gradually).
- Check: deterministic (H25_ramp_start).
- Example: 10 pre-warmed inboxes arrive Monday → Monday plan 50 sends in total, not 250.
- Default or locked: default
- Owner override (29 Nov 2026): the campaign brief's "Emails a week" decides the daily email number from the first sending day (weekly / 7), inside the 50-a-day ceiling per inbox; no ramp from 5. The owner accepted the deliverability risk this rule warns about.

### CO-026 · Starting volumes: 25 per domain, 30 per inbox, never above the provider's recommendation
- Rule: An account's daily cap is the minimum of: the domain default (25 cold sends per domain per day, shared by its 2–3 inboxes), the inbox default (30 per inbox per day), the vendor's recommended per-mailbox maximum for that product (Instantly pre-warmed 25, Maildoso 15, Mailforge/Infraforge 30), any approved raise, and the platform limit. With 2–3 inboxes per domain the domain default binds (about 8–13 per inbox).
- Why: PROJECT_CONTEXT sets ~25 per domain and the SOP at most 30 per inbox; vendors publish lower per-mailbox caps for their own infrastructure, which we treat as defaults we never exceed without approval.
- Source: [S47] PROJECT_CONTEXT §3b, §6, SOP §10; [S16], [S18], [S21]; see conflict K4.
- Check: deterministic (H26_cap_min).
- Example: Domain with 2 Maildoso inboxes → per-inbox cap 12 (domain 25 split, under Maildoso's 15); domain total 24.
- Default or locked: default

### CO-027 · Ramp in steps of 5 after 3 clean days
- Rule: From the ramp start, raise each inbox by 5 sends a day after every 3 consecutive clean sending days, up to its cap from CO-026. A clean day is one where at least 80% of the plan was sent and no throttle trigger fired. Any trigger stops the ramp and applies CO-010.
- Why: Google: increase volume slowly, the right pace depends on volume, frequency and feedback; never double suddenly. Small fixed steps tied to clean days make the ramp evidence-driven.
- Source: [S1], [S16]. Step and day counts are Paralax starting values.
- Check: deterministic (H27_ramp_step).
- Example: 5,5,5 (clean) → 10,10,10 (clean) → 12 (domain cap with 2 inboxes reached) and hold.
- Default or locked: default

### CO-028 · Plain text, no tracking pixel, open tracking off, honest headers
- Rule: Send cold email as plain text (or minimal HTML with no remote content), with no tracking pixel, no link tracking and open tracking off; judge on replies. Never add "Re:" or "Fwd:" to a message that is not a reply or forward; one address in From; a valid Message-ID. First touch: no links, attachments or images.
- Why: The first message must land and read like one person writing; Gmail requires accurate subjects and headers and forbids hidden content; tracking adds remote content and link rewriting that spam filters weigh, and opens are unreliable anyway.
- Source: [S1]; [S47] SOP §10 email step 6; spec Gate 6 (no links in message 1); CW-021.
- Check: deterministic (H28_format).
- Example: An adapter config with `track_opens: true` → `block` the batch, flip to false, re-queue.
- Default or locked: locked (first-touch no links; honest headers); default (plain text, tracking off on later touches)

### CO-029 · Classify every bounce; suppress hard bounces at once
- Rule: Classify each non-delivery by its SMTP code and text. 5xx "user unknown"/"no such mailbox" (hard) → suppress the address immediately, mark the contact not verified, tell Agent 7. 4xx (soft) → retry with backoff, never treat as hard; suppress an address only after it bounces on 2 consecutive attempts at least 14 days apart. 5xx policy or reputation codes are not address problems (CO-034).
- Why: Receivers penalise senders for repeated permanent failures; some receivers tempfail on purpose to test RFC compliance, so retrying 4xx correctly matters; M3AAWG's removal rule is two consecutive bounces over two weeks or more.
- Source: [S11] §3.8; [S5] (remove invalid recipients).
- Check: deterministic (H29_bounce_class).
- Example: `550 5.1.1 user unknown` for `k.hassan@…` → suppressed now; `451 4.7.1 try later` → retried in 30 min, 2 h, 6 h.
- Default or locked: locked (hard-bounce suppression); default (retry schedule)

### CO-030 · Bounce triggers: throttle at 2%, pause at 5%
- Rule: Per domain over 7 days with at least 50 sends: hard-bounce rate ≥2% → throttle (CO-010) and send the batch's remaining unsent contacts back to Agent 7 for re-verification; ≥5% → rest the domain 48 h and stop the batch. Below 50 sends, 3 hard bounces in 7 days counts as the 2% trigger.
- Why: The SOP health line is bounce under 2%; high bounce rates mean the list, not the inbox, is the problem, so the fix is re-verification, not more sending.
- Source: [S47] SOP health measures, SOP §7 (verified contacts only); [S11] §3.8. The 5% pause line and the count fallback are Paralax starting values.
- Check: deterministic (H30_bounce_trigger).
- Example: 4 hard bounces / 160 sends (2.5%) → domain throttled 25→12; 38 unsent contacts from that batch returned to Agent 7.
- Default or locked: default

### CO-031 · Complaint triggers: one complaint throttles the domain, two rest it
- Rule: Count as a complaint: an FBL report (e.g. Yahoo CFL), a Postmaster spam-rate reading, or a reply the Conversation Manager tags as a spam accusation or angry opt-out. Per domain: 1 complaint in 7 days → throttle (CO-010) and send the message variant to the Copywriter for review; 2 in 7 days → rest 72 h. When the domain has at least 1,000 sends in 30 days, also apply the rate: ≥0.1% → throttle. Suppress the complainer everywhere (CO-003).
- Why: The SOP health line is complaints <0.1% and Google recommends staying below 0.1%; at our volumes the rate cannot be measured, so the first real complaint is the signal; Yahoo's CFL guidance is to suppress complainers.
- Source: [S1], [S2], [S6]; [S47] SOP health measures. Count triggers are Paralax starting values (conflict K6).
- Check: deterministic (H31_complaint_trigger).
- Example: Yahoo CFL report for domain C → C throttled 25→12, variant `jab1_v3` flagged, complainer suppressed.
- Default or locked: default

### CO-032 · Never let any domain approach a 0.3% complaint rate
- Rule: If Postmaster Tools or any FBL shows a spam rate of 0.3% or more for a domain, or a pool's measurable rate reaches 0.3%, pause the pool for review (CO-005) and rest the domain at least 7 days.
- Why: 0.3% is the Gmail and Yahoo line: at or above it a Gmail bulk sender loses mitigation eligibility until it has stayed below 0.3% for 7 consecutive days.
- Source: [S1], [S2], [S5].
- Check: deterministic (H32_spam_line).
- Example: Postmaster shows 0.35% for domain A yesterday → pool paused, A rests ≥7 days, incident IR-3.
- Default or locked: locked

### CO-033 · Treat deferrals and rate limits as "slow down", not as bounces
- Rule: On Gmail 4.7.28 (rate limited): pause that inbox's sends to Gmail at least 10 minutes (default 15), then resume on a single connection. If temporary failures (4xx) reach 5% of a domain's attempts to one provider in a day, throttle that domain for that provider (CO-010). Never suppress an address for a 4xx alone (CO-029); never retry in a tight loop.
- Why: Gmail's own guidance for 4.7.28 is a 10-minute pause then one connection at a time; M3AAWG: temporary failures must be retried, not treated as permanent.
- Source: [S1], [S11] §3.8; [S5] (connection limits). The 5% deferral line is a Paralax starting value.
- Check: deterministic (H33_deferral_handling).
- Example: Three 421 4.7.28 replies at 11:02 → Gmail-bound sends from inbox 2 held until 11:17, then one at a time.
- Default or locked: locked (platform rate limits); default (thresholds)

### CO-034 · Policy rejections stop the domain until the cause is fixed
- Rule: On a policy or authentication rejection (e.g. Microsoft 550 5.7.515, Gmail 550 5.7.1 suspended-IP, Exchange 550 5.7.236 onmicrosoft throttle, or a 5xx naming a blocklist), stop all sends from the domain, run CO-022 and CO-035 checks, and resume only when the cause is identified and fixed. The addresses are not suppressed.
- Why: These codes describe the sender, not the recipient; resending without a fix deepens the reputation damage.
- Source: [S1], [S7], [S8], [S11] §3.8.
- Check: deterministic (H34_policy_reject).
- Example: Five Outlook.com recipients return 550 5.7.515 → domain D `block`ed; DKIM selector found missing; fixed; resumes at 50% (CO-012).
- Default or locked: default

### CO-035 · Check blocklists daily; a listing pauses the domain; delisting is free
- Rule: Check every sending domain against the Spamhaus DBL (DNS lookup under `dbl.spamhaus.org`, never automated scraping of the website) and the provider's sending IPs against major IP lists daily. A domain listing → pause the domain (IR-2); an IP listing on shared infrastructure → pause the inbox and open a ticket with the provider. Request removal only after the cause is fixed; never pay anyone for delisting.
- Why: Spamhaus listings expire when the activity stops, removal is free, approved removals propagate in about 24 hours, and Spamhaus warns that paid delisting is a scam.
- Source: [S12]; [S22] (ZapShield monitoring exists as a paid add-on).
- Check: deterministic (H35_blocklist).
- Example: `getparalax.example.dbl.spamhaus.org` returns 127.0.1.2 → domain paused, IR-2 started.
- Default or locked: default

### CO-036 · Test placement with a seed list before launch, weekly, and after every incident
- Rule: Run a seed-list placement test (a real message to test addresses across Gmail, Outlook and Yahoo) for every domain before its first cold send, every 7 days while sending, and before resuming after any incident. Result ≥90% inbox → no action; <90% → throttle (CO-010) and retest within 3 days; <70% or two tests in a row below 90% → rest the domain 72 h and investigate content, authentication and blocklists.
- Why: Placement is the SOP's headline email KPI (90%+); seed tests are the only placement signal available at low volume because Postmaster data is missing.
- Source: [S14]; [S3]; [S47] SOP §10 email step 4 and health. The 70% line and 3-day retest are Paralax starting values.
- Check: deterministic (H36_placement_trigger).
- Example: Weekly test 82% (Outlook spam) → domain throttled 25→12, retest Thursday.
- Default or locked: default

### CO-037 · Stay well inside the mailbox provider's own sending limits
- Rule: Treat the hosting provider's limits as hard (Workspace: 2,000 messages, 3,000 external recipients and 2,000 unique external recipients per user per day, 500 messages on trial; Exchange Online: 10,000 recipients per day, 30 messages per minute, 5,000 external per day on trial tenants; never send from an `onmicrosoft.com` domain, capped at 100 external a day). Our defaults sit far below them; if any plan would exceed 50% of one, `block` and escalate, because something is misconfigured.
- Why: Exceeding them blocks the account for up to 24 hours and repeat violations can suspend it; Microsoft says Exchange Online is not for bulk mail.
- Source: [S4], [S8].
- Check: deterministic (H37_provider_limit).
- Example: A plan shows 1,200 sends for one Workspace inbox → `block`, escalate `plan_misconfigured`.
- Default or locked: locked

### CO-038 · Register each domain with Postmaster Tools and feedback loops
- Rule: Verify every sending domain in Google Postmaster Tools, enrol it in Yahoo's Complaint Feedback Loop (DKIM domain), and route any FBL report into the complaint counter (CO-031) and suppression (CO-003). Expect Postmaster data to be empty at our volumes and do not read "no data" as "no problem".
- Why: These are the only first-party complaint feeds; Postmaster hides data when volume is too low, so absence of data is not evidence of health.
- Source: [S3], [S5], [S6], [S2].
- Check: deterministic (H38_fbl_enrolled).
- Example: New domain E: Postmaster verified, CFL enrolled before its placement test; dashboard shows "insufficient data" → health relies on CO-030/031/036.
- Default or locked: default

### CO-039 · Keep a durable domain pool; do not churn domains
- Rule: Grow the domain pool slowly and keep domains for the long term; retire a domain only for a cause (blocklisting that will not clear, lasting placement failure) and never "burn and replace" domains to get round complaints. Keep the pool to the number of domains the demand needs (CO-017).
- Why: Spamhaus describes snowshoe spamming as spreading mail over many frequently changing domains, while legitimate senders use fewer durable ones; a churning lookalike pool looks like snowshoeing.
- Source: [S12]; PROJECT_CONTEXT §3.6.
- Check: judge (pool_stewardship); deterministic (H39_no_churn: no domain created within 7 days of another being retired for complaints).
- Example: Domain C retired after a lasting listing → replacement only after IR-2 closes and the cause is fixed, with the proposal naming the cause.
- Default or locked: default

---

## 3. WhatsApp

### CO-040 · First touch: publicly listed business numbers, one to one, text only, team numbers
- Rule: Send a WhatsApp first touch one person at a time, text only (no link, file, image, voice note or video), from a team business number with a real name, photo and business description; never from a founder's personal line. Which numbers may receive a first touch follows the campaign's owner switch `whatsapp_cold_first_touch` (owner decision B1, 2026-11-09): on (default) = any number verified live on WhatsApp; off = only numbers the company itself lists publicly for business.
- Why: WhatsApp policy requires the person's number and their opt-in before a business contacts them (conflict K1). The owner accepted this risk on 2026-11-09 (docs/decisions/2026-11-09-owner-decisions.md B1) and can restrict first touches to publicly listed numbers per campaign. One-to-one, text-only and team-number rules stay locked.
- Source: [S25]; spec §5 WhatsApp; [S47] SOP §10 WhatsApp; CW-053.
- Check: deterministic (H40_wa_first_touch).
- Example: Switch off: Agent 7 supplies a mobile from a contact database for a first touch → `block`, reason `compliance:whatsapp_not_public_number`. Switch on (default): the same verified number may get a text-only first touch.
- Default or locked: locked (one-to-one, text only, team number); recipient scope = owner switch

### CO-041 · At most two unanswered outbound WhatsApp messages per person
- Rule: Never send a third outbound WhatsApp message to someone who has not replied to the previous two. Hand the lead back to the channel plan (another channel) instead.
- Why: Unanswered repeats lead to blocks and reports, which limit messaging; WhatsApp has also announced a test cap counting messages to people who do not reply.
- Source: spec §5 WhatsApp; [S25]; [S32] (secondary); CW-017.
- Check: deterministic (H41_wa_unanswered).
- Example: Two unanswered messages to Nebras → the day-8 WhatsApp touch is `block`ed and the lead goes to LinkedIn per plan.
- Default or locked: locked

### CO-042 · A block or report suppresses the person and rests the number
- Rule: When a person blocks or reports a number (seen via the adapter, a sudden undeliverable state after contact, or their message), suppress them everywhere (CO-003) and rest that number 48 h. Two blocks/reports on one number in 7 days → rest 7 days and send the variant to the Copywriter.
- Why: WhatsApp uses blocks and reports to limit how many people a business can message and to restrict or ban; the UAE pack requires blocks and reports to rest the number.
- Source: [S25], [S28]; spec §5 WhatsApp. Durations are Paralax starting values.
- Check: deterministic (H42_wa_block_rest).
- Example: A dealer reports Ali's number → dealer suppressed on all channels; Ali's number rests until Thursday 10:00; its unsent first touches move to Ronit's number within Ronit's cap.
- Default or locked: locked (suppress and rest); default (durations)

### CO-043 · Warm a new number for a week; wait 24 hours after connecting
- Rule: A new or newly connected number has normal two-way conversations (team, known contacts, inbound enquiries) for 7 days before any cold first touch. After connecting, reconnecting or re-linking a number through the adapter, wait 24 h before any outreach.
- Why: Unipile reports fresh accounts can be blocked after only 2–3 new chats and advises warming with real conversations and waiting up to 24 h after connecting; the SOP sets a one-week warm-up.
- Source: [S34] WhatsApp; [S47] SOP §10 WhatsApp.
- Check: deterministic (H43_wa_warm).
- Example: Harman's number linked Monday 09:00 → first cold chat no earlier than Monday of the following week, and not within 24 h of any re-link.
- Default or locked: default

### CO-044 · New chats: start at 5 a day, ramp to 20
- Rule: Start each number at 5 new chats a day after warm-up, add 5 after every 3 clean days, up to the default of 20 new chats per number per day (the low end of the SOP's 20–30). Above 20 needs a raise proposal (CO-016). Replies to people who wrote first do not count.
- Why: The SOP default is 20–30, but Unipile reports fresh accounts are blocked after very few new chats; starting low and ramping is the safe reading of both.
- Source: [S47] SOP §10, PROJECT_CONTEXT §6; [S34]. Ramp values are Paralax starting values.
- Check: deterministic (H44_wa_new_chat_cap).
- Example: Week 2: 5,5,5 → 10,10,10 → 15 …; a plan asking 25 on day 4 → 10 sent, 15 spill.
- Default or locked: default

### CO-045 · Human pace: one chat at a time, minutes apart
- Rule: Open new chats one at a time with a random gap of 3–15 minutes between first touches on one number, at least 20 s between any two outgoing messages, only inside the windows (CO-006), and never more than one first touch per company per day from the pool.
- Why: WhatsApp detects automated and bulk sending with classifiers; Unipile advises at least 10–20 s between messages and low new-chat creation; the SOP requires one by one at human pace.
- Source: [S30], [S34]; [S47] SOP §10. The 3–15 minute range is a Paralax starting value.
- Check: deterministic (H15_jitter, H45_wa_one_per_company).
- Example: 10 first touches between 10:00 and 12:00 from one number, gaps 4–14 minutes.
- Default or locked: default

### CO-046 · A restriction warning stops new chats immediately
- Rule: If WhatsApp shows "may be restricted soon" or "currently restricted" on a number, stop all new chats on it at once; continue only replies in existing conversations; rest it until the notice is gone plus 72 h; restart at the ramp start (5/day). Do not move that number's planned first touches to another number the same day; review the messages first. Two restrictions on one number in 30 days → retire it from cold outreach and escalate.
- Why: A restriction is platform-enforced (no new contacts, no groups, linked devices logged out) and caused by spam, automated or bulk activity; repeated violations lead to bans.
- Source: [S29], [S25], [S26].
- Check: deterministic (H46_wa_restriction).
- Example: Warning at 11:00 with 6 chats sent → remaining 14 cancelled for today; IR-4 runs; resume no earlier than 72 h after the warning clears.
- Default or locked: locked (stop new chats while restricted); default (durations)

### CO-047 · Watch the quality signals and throttle before WhatsApp does
- Rule: Track per number: blocks, reports, first-touch reply rate (last 40 first touches) and the share of chats with two unanswered messages. If the first-touch reply rate falls below 10%, throttle new chats (CO-010) and send the variant to the Copywriter; if more than half of the last 40 chats ended with two unanswered messages, throttle as well. Pool-wide, ≥3 blocks/reports in 7 days → `pause_pool_review` (CO-005).
- Why: WhatsApp scores quality from blocks, reports, mutes and archives over the last seven days weighted by recency, and advises against open-ended introductions and too many messages a day; low reply rates also fill the reported cap on unanswered messages.
- Source: [S28], [S25], [S32] (secondary). The 10% and 50% lines are Paralax starting values.
- Check: deterministic (H47_wa_quality).
- Example: Ronit's number: 3 replies / 40 first touches (7.5%) → new chats 20→10; Copywriter gets the variant.
- Default or locked: default

### CO-048 · No broadcast, no groups, no bulk automation
- Rule: Never use broadcast lists, groups, communities or status for outreach, never send the same text to many people in a burst, and never add prospects to groups. Every WhatsApp message is one approved, individual message sent on its own schedule.
- Why: WhatsApp's apps are not designed for bulk or automated messaging; unauthorised bulk messaging is grounds for removing access, and WhatsApp takes legal action against bulk-messaging misuse.
- Source: [S25], [S26], [S30]; [S47] SOP §10 "never broadcast".
- Check: deterministic (H48_wa_no_broadcast).
- Example: A plan to send jab 2 to 15 dealers via a broadcast list → `block`.
- Default or locked: locked

### CO-049 · On the Cloud API, use opt-in, templates and the portfolio tier
- Rule: If a campaign uses the WhatsApp Business Platform (Cloud API), send business-initiated messages only with approved templates to people who opted in, free-form only inside the 24-hour customer service window, and treat the portfolio's messaging-limit tier (250 unique users per rolling 24 h for a new portfolio, then 2,000, 10,000, 100,000, unlimited) as a hard limit shared by all its numbers.
- Why: These are the platform's own rules; the tier is set per business portfolio, so adding numbers does not add Cloud API capacity.
- Source: [S25], [S27], [S28].
- Check: deterministic (H49_wa_cloud_rules).
- Example: Portfolio at the 250 tier with 240 sent → the 11th further template in that 24 h window is `block`ed even on a different number.
- Default or locked: locked

### CO-050 · In the UAE, message on WhatsApp but do not call on it
- Rule: For UAE recipients, use WhatsApp for text and (after a yes) files and voice notes, but never offer or place WhatsApp voice or video calls. When a prospect wants to talk, offer a phone call (under the telemarketing rules in the pack) or a meeting link.
- Why: The UAE regulator has kept VoIP as a prerogative of licensed providers and WhatsApp calling has been blocked; messaging is not affected.
- Source: [S46] (secondary for the 2026 position); spec §5.
- Check: judge (channel_fit).
- Example: "Can we jump on a call?" on WhatsApp → the Conversation Manager offers a phone number or the booking link, not a WhatsApp call.
- Default or locked: default

---

## 4. LinkedIn

### CO-051 · LinkedIn's invitation limit is hard; stop at the first sign of it
- Rule: Treat LinkedIn's invitation limit as hard. When the adapter returns 422 `cannot_resend_yet` or LinkedIn shows "invitation limit reached", stop all invitations on that account for the rest of the platform period (default 7 days) and do not retry. Never re-invite a person within 3 weeks of a withdrawal.
- Why: LinkedIn publishes no number but restricts all account types, typically for one week, and support cannot lift it; withdrawn invitations cannot be re-sent to the same person for up to three weeks.
- Source: [S39], [S40], [S34]; spec §5 LinkedIn "the platform invite limit is hard".
- Check: deterministic (H01_platform_limit, H51_li_limit_stop).
- Example: 422 on the 14th invite of the day → remaining 6 cancelled; account `invites_blocked_until = now + 7d`; its planned invites go to other accounts within their own caps.
- Default or locked: locked

### CO-052 · Invites: 20 a day, 100 a week, weekdays only; start new accounts at 5
- Rule: Default 20 connection requests per account per working day and at most 100 per rolling 7 days, sent on weekdays inside the windows in micro-batches of 3–5 with 1–5 minutes between invites. Accounts that are new, recently inactive, or have fewer than 150 connections start at 5 a day and add 5 after every 5 clean sending days.
- Why: The SOP sets up to 20 a day; LinkedIn publishes no weekly number, community reports put the ceiling near 100 per rolling week, and Unipile warns that new or low-connection accounts have delivery issues and should ramp.
- Source: [S47] SOP §10; [S34]; [S43] (unverified, secondary); [S36].
- Check: deterministic (H52_li_invite_cap).
- Example: Ronit's account (900 connections) sends 20 Mon–Fri = 100; a plan for Saturday → `hold` to Monday.
- Default or locked: default

### CO-053 · Acceptance below 30% throttles; keep outstanding invitations low
- Rule: Over the last 50 invitations that are at least 7 days old: acceptance <30% → throttle to 10 a day and send targeting and note to Agents 6 and 9; <20% → stop invitations 7 days and escalate. Withdraw invitations still pending after 21 days, and stop sending new ones while more than 200 are outstanding.
- Why: The SOP health line is acceptance above 30%; LinkedIn restricts accounts with too many outstanding invitations (ignored, pending or marked spam) for up to a month.
- Source: [S47] SOP §10 health; [S40]. The 20% line, the 21-day withdrawal and the 200 cap are Paralax starting values.
- Check: deterministic (H53_li_acceptance).
- Example: 13 accepted / 50 (26%) → 20→10 a day; 240 outstanding → withdraw the 60 oldest past 21 days; no new invites until ≤200.
- Default or locked: default

### CO-054 · The note: no link, no pitch, within 200 characters; message only after acceptance
- Rule: A connection note is optional; if sent, it has no link and no pitch and fits 200 characters (including the opt-out line, per CW-054). Send a LinkedIn message only after the person accepts. Respect the account's monthly allowance of personalised notes (Basic accounts: a few a month; send without a note when it is used up).
- Why: LinkedIn caps notes at 200 characters and limits personalised invitations on free accounts; the UAE pack forbids links and pitches in the note and messages before acceptance.
- Source: [S41], [S39]; spec §5 LinkedIn; CW-054, CW-055.
- Check: deterministic (H54_li_note).
- Example: A note of 214 characters → `block` back to the Copywriter; a Basic account's 4th note this month → send without a note.
- Default or locked: locked

### CO-055 · Any warning rests the account
- Rule: On any LinkedIn warning banner, verification challenge (CAPTCHA, phone, email), "automated activity" notice or restriction: stop all automated actions on the account at once, hand the challenge to the human owner (never solve a CAPTCHA by software), and rest the account for the platform's stated period plus 7 days. A second warning in 30 days → retire the account from automated outreach and escalate.
- Why: LinkedIn restricts accounts it suspects of automation; repeated suspensions can become permanent; the UAE pack rests the account on any warning.
- Source: [S38], [S40], [S35] (checkpoints are user-solved); [S43] (restriction ladder, secondary); spec §5 LinkedIn.
- Check: deterministic (H55_li_warning_rest).
- Example: In-app validation prompt at 09:40 → all queued actions cancelled; owner notified to approve in the app; account rests 7 days; planned invites move to other accounts within their caps (IR-5).
- Default or locked: locked

### CO-056 · InMail: Priority 1 only, within the credit balance, one unanswered InMail per person
- Rule: Use Sales Navigator InMail only for Priority 1 people where a connection request isn't suitable (the plan says why), within the account's monthly credit balance as the adapter reports it (`platform_limit.inmail_credits`: balance, monthly allowance, renewal date). An unknown balance means no InMail. At most 10 a day by default; never a second InMail to someone who has not responded to the first. Plan each month's InMails against the balance and renewal date.
- Why: Owner decision of 9 Nov 2026: credits are finite, so they go to the highest-value people only. LinkedIn credits are credited back only on a response within 90 days, and LinkedIn itself blocks a second InMail until the member responds.
- Source: [S47] owner decision 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 3); [S42]; [S47] SOP §10 LinkedIn. The 10/day pace is a Paralax starting value.
- Check: deterministic (H56_li_inmail). Enforced in the send gate: `health:inmail:priority_1_only`, `health:inmail:connection_request_suitable`, `health:inmail:credit_balance_unknown`, `health:inmail:no_credits_left` (`orchestrator/linkedin_budget.py`, guardrail tests `tests/guardrails/test_linkedin_budget.py`).
- Example: 3 credits left on 27 Nov, renewal on 1 Dec → only the 3 Priority 1 people for whom an invitation won't work get InMail; a Priority 2 person waits for a connection request instead.
- Default or locked: locked (Priority 1 only, credits, unknown balance = none, one unanswered per person); default (daily pace)

### CO-057 · One real Sales Navigator account sends and reads, inside one daily budget
- Rule (v1.2, replaces "no scraping through sender accounts"):
  - **Real accounts only.** Every LinkedIn account is one real team member's own account, in their real name: no fake or dummy accounts, ever. Consistent location and device profile, working-hours sessions; credentials and 2FA secrets live only in the secrets store.
  - **Today: one account, on Sales Navigator**, connected to Unipile as Sales Navigator so its search and InMail are available. It both sends and reads. Treat it as a single point of failure: any warning rests it at once (CO-055) and stops reads too.
  - **One daily activity budget per account** (`current_daily_volume`): invitations, messages, InMails, full-profile reads and Sales Navigator searches all count against it. Raising it is a Gate 4 decision, like any volume raise.
  - **Sales Navigator first.** Use Sales Navigator search and lead data (title, tenure, activity) first. Visit a full profile only when that isn't enough (the reader states what was missing), and only for people on the approved target list who will actually be messaged.
  - **Full-profile reads: hard cap of 50 per account per day**, shared by the Buyer Mapper, Contact Finder and Person Profiler, counted inside the budget. At the cap, wait for the next day. If a campaign's reads have waited more than 24 hours, the system raises one Gate 4 proposal to use the Apify fallback for that campaign; Apify profile readers are refused until it is approved.
  - **The one account may be the founder's own**; reads through it are allowed within the cap and the budget (owner decision G1).
  - A search engine's preview of a LinkedIn profile is not a read: it uses no account and does not count (G2).
  - **Never** bulk pulls or exports through any account.
  - **Built for a second account.** A second real team member's account can join the pool later. An account set to read only (`config.roles: ["read"]`) takes reads first and never sends.
  - **Real limits from the adapter.** The Unipile adapter reports the account's real Sales Navigator limits (invitations, messages, InMail credit balance and renewal) into `platform_limit`; those are hard limits.
- Why: Owner decision of 9 Nov 2026: there is one LinkedIn account, so "send only" would rule out reading through Unipile at all (decision D1 chose Unipile first). LinkedIn allows one account per person in their real name [S37] §2.1. Unipile recommends about 100 profile retrievals a day [S34]; reads are held to 50, inside the same budget as sending, so the one account is never over-used.
- Source: [S47] owner decision 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 3); [S37] §2.1, §8.2; [S34]; [S35]; spec §5 LinkedIn.
- Check: deterministic (H57_li_usage). Enforced in code: `orchestrator/linkedin_budget.py`, guardrail tests `tests/guardrails/test_linkedin_budget.py`. The adapter registry wraps every account-based profile reader, so a read can't skip the cap.
- Example: At 16:00 the Person Profiler needs tenure that Sales Navigator didn't show for a Priority 1 lead, and the account has done 50 reads today → refused and logged as waiting; it goes through tomorrow. A campaign still waiting 25 hours later → one Gate 4 proposal to use Apify for that campaign.
- Default or locked: locked (real accounts only, one budget, Sales Navigator first, approved targets only, the 50-read cap, wait at the cap, Apify only after approval)

---

## 5. Incidents

### CO-058 · Run the incident playbook; the first three steps are fixed
- Rule: On any account incident (ban, suspension, restriction, blocklisting, complaint spike, authentication failure, adapter or vendor outage), always do these first, in order: (1) stop sends from the affected account(s) and return in-flight items to the queue (CO-007); (2) send the critical alert (CO-019); (3) apply the suppression and thread rules (CO-003, CO-004). Then follow the matching playbook below (IR-1 to IR-7). Close an incident only with a root cause, a fix, and a resume decision.
- Why: Fast, fixed first steps prevent the damage spreading while a human is reached; DubiCars' suspended vendor account went unnoticed for days.
- Source: PROJECT_CONTEXT §3.6, §10, decision #15; spec Gate 4.
- Check: deterministic (H58_incident_first_steps), judge (incident_quality).
- Example: See IR-1 to IR-7.
- Default or locked: locked (steps 1–3); default (the rest of each playbook)

---

## 6. Incident playbooks

### IR-1 · Account suspended or banned (any channel; vendor or platform)
1. CO-058 steps 1–3. Mark the account `suspended` (temporary, with an end time if the notice gives one) or `banned` (permanent or no end time).
2. Find the cause class: **vendor** (e.g. Unipile subscription, payment, trial misuse), **platform** (WhatsApp ban, LinkedIn restriction, Workspace/Exchange suspension), or **unknown**.
3. Vendor cause: escalate to the human owner the same hour with the vendor, plan and what is needed (payment, ticket). File `propose_capacity` only for a **paid** replacement if recovery will take more than 3 days (CO-017, CO-018). Never open a new trial.
4. Platform ban: freeze the account's threads (CO-004); one appeal only, written by a human (WhatsApp reviews one appeal per number); do not create a new account for the same person or business without written permission (WhatsApp terms) and human approval.
5. Capacity: unsent **new first touches** may move to healthy accounts within their caps; frozen threads never move.
6. Root cause: compare the account's last 14 days with healthy peers (volume, ramp, reply rate, blocks, content variant). If content or targeting is implicated, pause the pool (IR-3).
7. Close with cause, fix and a resume decision. Example: the DubiCars-style trial suspension is closed by a paid plan, a renewal alert, and the rule that trials are never re-used.

### IR-2 · Domain or IP blocklisted
1. CO-058 steps 1–3; pause the domain (domain listing) or the inbox (shared IP listing).
2. Confirm with a DNS lookup (DBL) and the listing's reason code; check authentication (CO-022) and the last 7 days' bounces and complaints.
3. Fix the cause first (list quality → Agent 7; content → Copywriter; compromised account → rotate credentials).
4. Request removal via the listing's free form only after the fix; never pay for delisting. Expect up to 24 h for propagation after approval.
5. Follow-ups in the domain's open threads wait (CO-014) up to 5 working days; after that, ask a human whether to continue those threads from another domain (they are not banned threads, but moving them is a non-default decision).
6. Resume at 50% (CO-012) after a placement test ≥90% (CO-036). If the listing recurs within 30 days, retire the domain (CO-039).

### IR-3 · Complaint spike (email or WhatsApp)
1. CO-058 steps 1–3; `pause_pool_review` for the channel pool in that campaign (CO-005).
2. Suppress every complainer everywhere.
3. Assemble the evidence pack: complaints by domain/number, variant, segment, wave, send time; the messages themselves; reply sentiment.
4. Hand to the Copywriter and Analyst; the fix is to messages or targeting, one variable at a time.
5. Do **not** add, rotate in or buy accounts while paused (CO-017 forbids it).
6. Resume only with human approval, at 50% volume, with a placement test (email) or a 3-day watch at 5 new chats/day (WhatsApp).

### IR-4 · WhatsApp quality drop, restriction warning or restriction
1. Warning or restriction: CO-046 immediately (stop new chats; replies only).
2. Quality drop without a notice (CO-047 trigger): throttle; send the variant and the last 40 chats to the Copywriter.
3. Check: unanswered-two share, time-of-day, first-touch content (no links/files), source of numbers (publicly listed business numbers only, CO-040).
4. Do not move the number's planned first touches to another number on the same day; the pool continues only on numbers without signals.
5. If ≥3 blocks/reports across the pool in 7 days → IR-3.
6. Resume per CO-012 from the ramp start; a second restriction in 30 days retires the number from cold outreach.

### IR-5 · LinkedIn warning, verification challenge or restriction
1. CO-055: stop all automated actions on the account; notify the human owner to clear any challenge in the app.
2. Rest for the stated period plus 7 days; if invitations are restricted, `invites_blocked_until` comes from the notice or 7 days.
3. Check: daily and weekly invites, outstanding invitations (>200?), acceptance rate, identical notes, session pattern (location/device changes), reads or searches beyond the 50-read cap or the daily budget (CO-057).
4. Withdraw invitations older than 21 days only after the rest ends (withdrawing does not lift a restriction).
5. Planned invites may move to other accounts within their own caps; never re-invite the same people from another account.
6. A second warning in 30 days → retire the account from automated outreach and escalate.

### IR-6 · Adapter or vendor outage, worker down, lost connection
1. CO-007: items go back to the queue; the channel pauses; alert.
2. Check for a stale version (the dashboard version vs deployed) and restart workers on deploy.
3. After reconnection: WhatsApp waits 24 h before outreach (CO-043); LinkedIn and email resume at the paced rate, never a burst.
4. If the outage is a vendor suspension, switch to IR-1.

### IR-7 · Authentication failure (SPF, DKIM, DMARC, PTR)
1. CO-022: `block` the domain at once; alert.
2. Diff the DNS records against the last passing state; fix; re-check twice an hour apart.
3. Resume at 50% after a passing placement test; log the change that broke it.

---

## 7. Defaults at a glance

All values are in `defaults.yaml` with their rule ids. Email: 25 per domain, 30 per inbox, ramp from 5 by +5 every 3 clean days, throttle at bounce 2% / one complaint / placement <90% / deferrals 5%, pause at bounce 5% / placement <70%, pool pause at 3 complaints in 7 days or 0.3%. WhatsApp: warm 7 days, wait 24 h after linking, 5 → 20 new chats a day, rest 48 h on a block or report, pool pause at 3 blocks/reports in 7 days. LinkedIn: 5 → 20 invites a day, 100 a rolling week, throttle to 10 at acceptance <30%, stop 7 days at <20%, withdraw after 21 days, ≤200 outstanding. Rest 24 h by default; resume at half for 3 clean days. Raise: 14 clean days, step ≤25%, channel evidence. Capacity review at 80% of healthy capacity over 5 working days or a 20% capacity drop.

## 8. Checklist before any send (code runs these in order; any failure → `block` or `hold`)

1. Platform/provider limit headroom (CO-001, CO-037, CO-049, CO-051).
2. Target verified and thread matches (CO-002).
3. Suppression, terminal state, company reply lock (CO-003).
4. Account state takes cold sends; not a banned account's thread (CO-004, CO-008).
5. Pool not paused (CO-005).
6. Allowed hours and channel window (CO-006).
7. Account's planned volume and jitter gap (CO-010, CO-015, CO-026, CO-044, CO-052).
8. Channel rules: email auth, headers, format (CO-022, CO-023, CO-028); WhatsApp first-touch source, unanswered count, no broadcast (CO-040, CO-041, CO-048); LinkedIn note, after-accept, InMail (CO-054, CO-056).

## 9. Conflicts and open questions for the owner

| # | Topic | Our source says | SOP / PROJECT_CONTEXT says | What this playbook does | Owner decision needed |
|---|---|---|---|---|---|
| K1 | Cold WhatsApp first touch | Policy (23 Sep 2026): contact only people who gave their number **and** opted in [S25] | WhatsApp first for UAE dealers | Locked to publicly listed business numbers, one to one, text, 2-unanswered cap, low volume (same as CW C6) | Legal and platform review; accept the residual ban risk or move WhatsApp to second touch after a reply elsewhere |
| K2 | Unipile for WhatsApp | Business app terms: no apps interacting with the service without WhatsApp's written consent; bulk/automated use is a ToS violation and WhatsApp sues over it [S26], [S30]; Unipile connects by QR/linked device [S33] | WhatsApp via Unipile (adapter catalogue) | Human pace, low volume, no broadcast, any warning stops new chats | Accept the account risk, or use the official Cloud API (needs opt-in and templates; 250 users/24 h to start) [S27] |
| K3 | Unipile for LinkedIn | User Agreement §8.2 bans bots/automation to add contacts or send messages; LinkedIn restricts automated activity [S37], [S38] | LinkedIn via Unipile | Low volume, weekday sessions, rest on any warning, no scraping | Accept the account risk explicitly, or keep LinkedIn sends human-clicked with the agent preparing them |
| K4 | Email per-account volume | Vendors: Instantly pre-warmed max 20–25, Maildoso 15, Mailforge 30 per mailbox [S16], [S18], [S21] | ~25 per domain (PROJECT_CONTEXT) and ≤30 per inbox with 2–3 inboxes per domain (SOP) | The per-domain 25 binds (≈8–13 per inbox); never above the vendor's cap | Confirm the per-domain 25 is intended to bind, rather than 30 × inboxes |
| K5 | UAE spam policy | TDRA policy: spam = electronic marketing without consent, UAE link covers messages received in the UAE [S44] (secondary) | Cold B2B outreach, UAE pack "provisional" | Pack hours, opt-out in every message, immediate suppression | Legal review of cold email and WhatsApp under the TDRA policy before scaling (spec §5 already says so) |
| K6 | Complaint threshold <0.1% | At ~25/day per domain one complaint is ≈0.5% weekly; Postmaster shows no data at low volume [S3] | Complaints <0.1% | Count triggers: 1 complaint throttles, 2 rest, 3 in the pool pause | Confirm count-based triggers as the operational reading of 0.1% |
| K7 | One-click unsubscribe | Required for bulk marketing senders (Gmail >5,000/day per primary domain; Yahoo bulk) [S1], [S2], [S5] | "Reply STOP" opt-out, no links | List-Unsubscribe header (mailto now, HTTPS one-click when built); header adds no body link | Approve building the one-click endpoint per sending domain |
| K8 | LinkedIn notes on Basic accounts | 3 a month [S41] vs 5 a month [S39] (LinkedIn's own pages disagree) | "a short note or none" | Notes only within the allowance; otherwise none | Decide whether sender accounts need Premium/Sales Navigator |
| K9 | Instantly pre-warmed domains | Instantly keeps domain ownership; domains can't be transferred [S16] | Pre-warmed inboxes from a provider | Flagged as lock-in in every capacity proposal | Accept lock-in or prefer providers where we own the domains |
| K10 | "They prefer to talk" | WhatsApp calls are blocked in the UAE [S46] (secondary) | A call at a time they pick | Phone (pack rules, DNCR) or meeting link | None, unless WhatsApp calling was intended |
| K11 | WhatsApp new-chat volume | Fresh accounts blocked after 2–3 new chats [S34] | 20–30 new chats per number per day | Ramp 5 → 20 after a week's warm-up; 20 is the default | Confirm 20 (not 30) as the default ceiling |
| K12 | LinkedIn weekly total | Community ceiling ≈100 per rolling week [S43] (unverified) | 20 a day | 20 a day on weekdays only = 100 a week | None; flag if weekend sending was intended |


## Owner decisions, 2026-11-09 (docs/decisions/2026-11-09-owner-decisions.md)

- **K1 / K2 (cold WhatsApp via Unipile):** risk accepted. Cold WhatsApp first touch stays, as a per-campaign owner switch `whatsapp_cold_first_touch` (default on).
- **K3 (LinkedIn automation via Unipile):** risk accepted. It's the per-campaign owner switch `linkedin_automation` (default on).
- All locked health rules are unchanged: throttling and auto-rest on bans, blocks and complaints; a pool complaint spike pauses the channel; no continuing a banned account's threads; platform limits never exceeded; opt-out and STOP on every channel.
