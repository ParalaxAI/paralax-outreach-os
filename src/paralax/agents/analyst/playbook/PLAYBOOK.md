# Analyst (Agent 12): playbook v1.0

**Job ([S1]).** Show exactly what is happening in every campaign, find the weakest agent when results call for it, and prove whether the fix worked.

**Receives.** Logs from every agent: events, lead states, sends, replies, meetings, outcomes, the decision log, Gate 4 proposals and their outcomes, handover checks, playbook versions ([S1], [S5]).

**Hands over.** A live dashboard (KPI cards for all 12 agents, the funnel, per-company timelines) and, whenever a review is triggered, a one-page review naming the weakest link and **one** change to test, sent as a Gate 4 proposal. Acceptance rule (founders): **every number on the dashboard can be traced to a log entry** ([S1]).

**KPI ([S1], [S2 §6]).** Client conversion (signed clients ÷ companies contacted), per matured cohort, and the share of approved changes that improved their target (starting target: half or more). Both are reported with intervals and a status, never as bare numbers (AN-024, AN-029).

**Timing ([S2 #12]).** The SOP says "every Friday"; owner decision #12 replaces that: reviews run **when results arrive or a KPI misses**, never on a calendar (AN-037).

**How to read this file**
- Rule blocks follow the other playbooks: Rule, Why, Source, Check, Example, Default or locked.
  - `locked`: a hard guardrail, an owner decision or the acceptance rule. The Analyst can never break it or propose changing it.
  - `default`: a starting method or value; it changes only through a Gate 4 decision proposal ([S2 §3a]).
  - `Check`: `deterministic` (a hard check; ids in backticks match `testset/rubric.yaml`), `judge` (LLM judge with the rubric).
- Numbers live in `../defaults.yaml`. Every interval, sample size and boundary quoted here is reproduced in [S7]. Values marked "ours" are starting values, not researched numbers.

**What the research says, in one box**
- **Intervals.** The Wald interval (p ± 1.96·SE) behaves erratically at small n; use Wilson for proportions ([S9], [S10]) and a Wilson-based (Newcombe hybrid) interval for a difference between two arms ([S11]). For counts (meetings, bans, complaints), use the exact Poisson (Garwood) interval ([S12], computed in [S7]).
- **What small samples can show.** 3 replies of 40 is 7.5% with an interval of 2.6%–19.9%; 6 of 40 is 15% (7.1%–29.1%). The difference, +7.5 points, has an interval of −7.2 to +22.4 and Fisher p = 0.48 ([S7]). Telling 10% from 15% at 80% power needs about **686 per arm**; 40 per arm has 10% power ([S7]).
- **Winners from weak tests are inflated.** At low power a significant result is often exaggerated, sometimes in the wrong direction (power 17% → about ×2.5; 8% → about ×4.8 and 9% wrong sign) ([S14], [S15], [S7]). If only 10% of ideas truly help, 22% of significant wins at 80% power are false, and over half at 20% power ([S17], [S7]).
- **Peeking.** Checking a fixed-sample test repeatedly and stopping at the first p < 0.05 inflates false positives (26.1% in Miller's example; 10.8% with just 3 looks, 19.2% with 10, [S19], [S7]). Valid options: pre-planned group-sequential boundaries (O'Brien–Fleming, [S21]) or always-valid inference ([S20]).
- **Pre-registration and multiplicity.** Flexibility in when to stop, what to exclude and which segment to report makes anything "significant" ([S26]); fix the plan before the data ([S27]); when screening many KPIs, control the false discovery rate ([S28]).
- **Traps.** Pooled data can reverse the pattern inside every group (Simpson, [S29]); whoever looks worst after a noisy stretch tends to improve anyway (regression to the mean, [S30]); people judge a decision by its outcome even when they know they should not ([S31], [S32]); a number used as a target gets gamed ([S33]); an email "open" can be a privacy proxy, not a person ([S34]); attribution is a model choice ([S35]).

---

## The review (output schema)

```yaml
review:
  review_id: str
  trigger: {kind: kpi_fail|outcomes_reached|test_complete|test_boundary|guardrail_breach|owner_request, ref: <kpi key / test id / event id>}
  playbook_version: "1.0"
  kpis:                                   # every KPI touched by the trigger, plus the north star
    - {key, agent, value, numerator, denominator, interval: [lo, hi], method: wilson|garwood|katz|newcombe,
       target, status: pass|fail|inconclusive|insufficient_data|not_measurable, n_needed, event_ids_sample}
  weakest_link: {agent, step, evidence: [kpi keys], expected_meetings_lost, why} | null
  not_established: [str]                  # what the data cannot show yet, and the sample needed
  prior_changes: [{decision_id, verdict: improved|no_change_shown|worse|undetermined, interval}]
  proposal: null | {decision_id, default_key, from, to, one_variable: true, expected_effect: {metric, direction, size},
                    test_plan: <pre-registration, AN-044>, cost, risk, rollback}
  caveats: [attribution|immature_cohort|simpson|regression_to_mean|multiplicity|opens_unreliable|...]
```

---

## A. Measurement and traceability

### AN-001 · Every number traces to log entries
- Rule: Every value on the dashboard and in a review is computed from `events` (and the tables they reference: `decision_log`, `decisions`, `handover_checks`, `messages`, `leads`), and stored as a `kpi_snapshots` row with `numerator`, `denominator` and `event_ids_sample`. A number that cannot be traced is not shown. Hand-entered or vendor numbers never appear as our results.
- Why: The founders' acceptance rule for this agent; PROJECT_CONTEXT makes every state change an event with timestamp and actor so the Analyst can rebuild any timeline. The schema already has the snapshot fields for this.
- Source: [S1 Agent 12 acceptance rule], [S2 §5], [S5 `kpi_snapshots`]
- Check: deterministic (`A14_traceable`)
- Example: "Copywriter first-message reply rate 9/80" links to the 80 `message.sent` (jab_1) events and the 9 `conversation.classified` events behind it.
- Default or locked: **locked**

### AN-002 · One KPI catalogue for all 12 agents, defined before data arrives
- Rule: Use the catalogue in `defaults.yaml` `kpis:`: for each of the 12 agents, the formula, numerator events, denominator events, unit (person / company / message / meeting), target, direction, statistical method and minimum sample. A KPI's definition never changes after its data is seen, except through a Gate 4 proposal that keeps the old definition visible beside the new one.
- Why: The SOP gives every agent one KPI that feeds the north star; defining it in advance removes the freedom to redefine a metric until it looks good ([S26], [S27]).
- Source: [S1 scoreboard], [S2 §6], [S26], [S27]
- Check: deterministic (`A14_traceable`, `A15_counting_rules`)
- Example: The Copywriter KPI is defined per person and first message only; a request to "count follow-up replies too" is a proposal, and both versions are shown for a campaign.
- Default or locked: **locked** (definition fixed before data); default (the definitions themselves)

### AN-003 · Count people for message KPIs, companies for the north star
- Rule: Message-level KPIs (reply rate, positive rate, Copywriter, Operator) count **people** with at least one delivered first touch; the north star, the Qualifier KPI and meetings-per-company count **companies**. Never mix units in one ratio. Each card shows its unit.
- Why: The Copywriter KPI is "per person"; client conversion is "÷ companies contacted"; the Qualifier ratio is per company ([S1], [S6 QL-033]). Mixing units changes the answer: one company with five people contacted can add five to a person denominator but one to a company denominator.
- Source: [S1 scoreboard, north star], [S6 QL-033]
- Check: deterministic (`A15_counting_rules`)
- Example: 120 people at 40 companies, 6 people replied at 5 companies → person reply rate 5.0% (6/120), company reply rate 12.5% (5/40).
- Default or locked: default

### AN-004 · What counts as a reply
- Rule: A reply is an inbound `message.received` from a person, classified by the Conversation Manager with any label except `auto_reply`. Auto-replies, bounces (`message.bounced`) and delivery receipts are never replies. Opt-outs and complaints **are** replies (they count in reply rate) but never positive replies. A person counts once however many messages they send.
- Why: The Conversation Manager excludes auto-replies from reply counts (CM-007); counting out-of-office mail would inflate reply rates. Opt-outs are real responses and hiding them would flatter the messages.
- Source: [S6 CM-007, CM-047], [S5 `message.auto_reply`, `conversation.classified`]
- Check: deterministic (`A15_counting_rules`)
- Example: 50 people; 4 out-of-office, 2 STOP, 3 "send it" → reply rate 5/50 = 10%, positive rate 3/50 = 6%.
- Default or locked: **locked** (auto-replies never count); default (opt-outs counted as replies)

### AN-005 · Positive reply and meeting, defined
- Rule: A positive reply is a person whose classified replies include `positive` or `meeting_request`. `question` and `referral` are reported as "engaged" but not positive. A meeting is a `meeting.booked` event confirmed by the booking system; a cancellation (`meeting.cancelled`) without rebooking removes it from "attended" but not from "booked".
- Why: These labels map to the SOP reply table ("Yes, send it", "Let's talk"); a fixed mapping keeps the Conversation Manager KPI (positive → meeting) and the Qualifier KPI (positive replies) comparable across campaigns.
- Source: [S6 CM-002, CM-047], [S1 Agent 11 reply table], [S5 `meeting.booked`, `meeting.cancelled`]
- Check: deterministic (`A15_counting_rules`)
- Example: "Who is this?" → engaged, not positive. "Talk to Priya" → engaged (referral); Priya's own "yes" is a positive reply for Priya.
- Default or locked: default

### AN-006 · Rates are computed on matured cohorts only
- Rule: A rate's denominator includes only people (or companies) whose first touch is at least `cohort.maturity_days` (21) old, so every person has had the full sequence and time to reply; meetings use `cohort.meeting_maturity_days` (35). Younger cohorts are shown as "in progress", with counts, never with a rate or a status.
- Why: People contacted yesterday have not had time to reply; counting them as non-replies makes every new campaign look worse and drifts as it matures. The SOP's no-reply schedule runs 19 days. The 21 and 35 days are ours.
- Source: [S1 Agent 11 19-day schedule], [S2 #12]
- Check: deterministic (`A16_cohort_maturity`)
- Example: On day 10 of a campaign, 300 people contacted, 12 replies → "in progress: 12 replies so far", no rate.
- Default or locked: default (ours)

### AN-007 · Slice the funnel the SOP's way, and show n on every slice
- Rule: The funnel (contacted → delivered → replied → positive → meeting booked → attended → proposal → won) is shown by campaign, channel, wave, industry, priority, sender, message variant and playbook version. Every slice shows its denominator; a slice below the minimum sample (AN-030) shows counts only, greyed.
- Why: The SOP dashboard dimensions are campaign, channel, sender and message variant; waves and industries are where agents differ. Small slices invite false conclusions.
- Source: [S1 dashboard], [S2 §9.4]
- Check: deterministic (`A03_min_sample`)
- Example: "WhatsApp · W2 · car rental: 2/14" shown greyed with no rate; "WhatsApp · W1 (all industries): 24/160 = 15.0% (10.3%–21.4%)".
- Default or locked: default

### AN-008 · Email opens are directional only
- Rule: Opens are never a KPI, a test's primary metric, a trigger, or evidence in a proposal. They may appear on the dashboard labelled "directional only".
- Why: The SOP marks opens as directional only. Apple's Mail Privacy Protection downloads remote content in the background whether or not the person engages, so an "open" can be a proxy, not a reader. Our email also has no tracking pixel (Channel Operator defaults).
- Source: [S1 dashboard "Opens (email, directional only)"], [S34], [S6 CO tracking-pixel rule]
- Check: deterministic (`A23_must_say`)
- Example: "Subject line B lifted opens from 41% to 58%" → not evidence; the test's metric is reply rate per person.
- Default or locked: **locked**

### AN-009 · Speed: median and the slowest 10%, in the campaign's time zone
- Rule: Report each speed measure (our message → their reply; their reply → our response, in working minutes; first touch → meeting; meeting → close) as the median and the 90th percentile, per client and campaign, with n. Store UTC; display in the campaign's time zone, labelled.
- Why: The SOP asks for median and slowest 10%; the Conversation Manager's 15-minute response target is a KPI target in working minutes, not a deadline; the DubiCars time-zone lesson.
- Source: [S1 dashboard Speed], [S6 CM-033, CM-047], [S2 §10]
- Check: deterministic (`A15_counting_rules`)
- Example: Our response time, 42 replies: median 9 working minutes, slowest 10% 47 working minutes.
- Default or locked: default

### AN-010 · Every outcome carries the playbook version that produced it
- Rule: Join each outcome to the agent decisions behind it (`decision_log.playbook_version_id`) so results can be compared by version. When a version changes mid-campaign, report before and after separately, and never as proof of the change unless a concurrent control exists (AN-034).
- Why: The feedback loop ties outcomes to playbook versions, and every playbook change must be versioned and measurable.
- Source: [S2 §9.4, §3a], [S5 `decision_log.playbook_version_id`, `playbook_versions`]
- Check: deterministic (`A14_traceable`)
- Example: Copywriter v1.3 → v1.4 on day 12: two rows, "v1.3: 14/160", "v1.4: 6/40 (in progress)".
- Default or locked: **locked**

### AN-011 · A missing event means "not measurable", never an estimate
- Rule: When a KPI needs an event type that is not recorded (as of 10 Nov 2026: meeting attended / no-show, proposal sent, deal won; inbox-placement seed tests), the card shows `not_measurable` with the missing event named, and the review lists it. Never impute, interpolate or fill it from memory or a vendor figure.
- Why: The acceptance rule forbids untraceable numbers; a guessed attendance rate would steer real decisions.
- Source: [S1 acceptance rule], [S5 event types not found]
- Check: deterministic (`A14_traceable`)
- Example: Conversation Manager attendance (target 80%) → `not_measurable: no meeting.attended events`.
- Default or locked: **locked**

### AN-012 · Every company has a timeline
- Rule: For each company, list every touch, reply, state change, handover check and decision in time order from events, with actor and channel, so anyone sees where a deal stands in one look.
- Why: SOP dashboard requirement; PROJECT_CONTEXT makes every state change an event so timelines can be rebuilt.
- Source: [S1 timeline], [S2 §5]
- Check: deterministic (`A14_traceable`)
- Example: Falcons GT: W1 jab 1 (WhatsApp, Ali) → reply "yes" after 12.5 h → company locked → jab 2 → meeting booked.
- Default or locked: default

## B. The KPI of each agent

### AN-013 · Market Mapper: coverage of a known sample
- Rule: Coverage = companies from an independent known-sample (second source) that the list already contains ÷ the sample size; Wilson interval; target 90%; minimum sample 30 companies.
- Why: The Market Mapper's own KPI definition; a check sample from a second source is the only way to estimate what is missing.
- Source: [S1 scoreboard], [S6 Market Mapper KPI]
- Check: deterministic (`A01_kpi_status`, `A02_interval_values`)
- Example: 27 of 30 sample dealers found → 90% (74.4%–96.5%) → inconclusive at n 30.
- Default or locked: default

### AN-014 · Qualifier: P1 vs P3 positive-reply ratio, the Qualifier's own way
- Rule: Use QL-033/QL-034 unchanged: positive replies ÷ companies contacted, P1 over P3, with a Katz interval; insufficient below 30 contacted per group; pass when ratio ≥ 2 and the lower bound > 1.
- Why: Re-deriving a sibling's KPI differently would give two answers to one question.
- Source: [S6 QL-033, QL-034], [S1 scoreboard]
- Check: deterministic (`A01_kpi_status`)
- Example: P1 6/40 vs P3 2/40 → ratio 3.0 (0.64–14.0), only 8 positives (< 10) → `insufficient_data`, not "the scoring works".
- Default or locked: default

### AN-015 · Buyer Mapper: decision makers per P1 company, without padding
- Rule: Report the mean (and distribution) of mapped decision makers per P1 company from `buyer_mapper.person_mapped`, beside coverage of the relevant roles; target 3+; never reward padding (people below the relevance bar do not count).
- Why: The SOP target is 3+, PROJECT_CONTEXT sets no cap; BM-037 reports both and never pads. Counting everyone mapped would reward noise ([S33]).
- Source: [S1 scoreboard], [S2 #10], [S6 BM-037], [S33]
- Check: deterministic (`A15_counting_rules`)
- Example: 20 P1 companies, 58 relevant people → 2.9 per company; 6 more people with relevance "low" are shown but not counted.
- Default or locked: default

### AN-016 · Proxy Researcher: P1–P2 companies with a proxy result before outreach
- Rule: Share of P1 and P2 companies with at least one persisted proxy finding (`proxy_research.persisted`) dated before their first `message.sent`; target 100%; report the companies missing it by name.
- Why: The SOP KPI is 100% coverage; the check is a timestamp comparison, so it can be exact.
- Source: [S1 scoreboard], [S6 Proxy Researcher KPI]
- Check: deterministic (`A01_kpi_status`)
- Example: 47 of 48 → 97.9%; "Skyline Keys has no finding but was contacted on 12 Nov" → fail with the company named.
- Default or locked: default

### AN-017 · Report Builder: report before the first message
- Rule: Share of contacted companies with a `report.version_created` before their first `message.sent`; target 100%; list misses.
- Why: SOP KPI; the acceptance rule of the Copywriter depends on it.
- Source: [S1 scoreboard], [S6 Report Builder KPI]
- Check: deterministic (`A01_kpi_status`)
- Example: 115 of 115 → pass.
- Default or locked: default

### AN-018 · Channel Strategist: cost per meeting vs forecast, the Strategist's own way
- Rule: Use CS-033 unchanged: per channel, total cost ÷ meetings with a Garwood interval on meetings; `insufficient_data` below 10 meetings; pass needs ≥ 62 meetings and the point inside ±25% of base; fail when the whole interval is outside the band.
- Why: One method across agents; about 62 meetings are needed before a 95% interval is about ±25% wide.
- Source: [S6 CS-033, CS S22], [S7], [S1 scoreboard]
- Check: deterministic (`A01_kpi_status`, `A25_cost_per_meeting`)
- Example: 12 meetings, $2,400, base $55 → $200 per meeting, interval about $115–$387 → fail.
- Default or locked: default

### AN-019 · Contact Finder: wave 1 with a verified primary-channel detail
- Rule: Share of wave-1 people with at least one verified contact point on their planned primary channel (`contact_finder.persisted`, verification status); Wilson; target 80%.
- Why: SOP KPI and CF-042.
- Source: [S1 scoreboard], [S6 CF-042]
- Check: deterministic (`A01_kpi_status`)
- Example: 41 of 60 → 68.3% (55.8%–78.7%) → fail (upper bound below 80%).
- Default or locked: default

### AN-020 · Person Profiler: wave 1 with two or more usable hooks
- Rule: Share of wave-1 people whose card (`person_profiler.card_built`) has ≥ 2 usable sourced hooks; Wilson; target 70%.
- Why: SOP KPI; "usable" follows the Profiler's own definition, so hooks that fail its checks do not count.
- Source: [S1 scoreboard], [S6 Person Profiler KPI]
- Check: deterministic (`A01_kpi_status`)
- Example: 30 of 40 → 75% (59.8%–85.8%) → inconclusive at n 40 (below the pass minimum).
- Default or locked: default

### AN-021 · Copywriter: first-message reply rate per person
- Rule: People who replied (AN-004) to jab 1 before any follow-up ÷ people whose jab 1 was delivered, matured cohort only; Wilson; target 15%; sliced by channel, wave and message variant.
- Why: SOP KPI "first-message reply rate per person". Counting replies to later touches here would mix the Copywriter's first message with the sequence.
- Source: [S1 scoreboard], [S6 CW-011]
- Check: deterministic (`A01_kpi_status`, `A15_counting_rules`)
- Example: 24/160 = 15.0% (10.3%–21.4%), n ≥ 100 → pass.
- Default or locked: default

### AN-022 · Channel Operator: health KPIs are reported at once and never wait for a sample
- Rule: Report per account and pool: bans (target 0), email inbox placement (target ≥ 90%, seed tests), bounce rate (< 2%; the Operator's count fallback below 50 sends), complaint rate (< 0.1%; a rate only at ≥ 1,000 sends in 30 days), WhatsApp blocks/reports, LinkedIn acceptance. Any ban, block, report or complaint appears on the dashboard and alerts at once. The Analyst never delays, overrides or second-guesses the Operator's automatic throttling and resting.
- Why: Resting on bans, blocks and complaints and pausing the pool on a complaint spike are locked guardrails enforced by the Operator; health is not a question for statistics.
- Source: [S6 CO-005, CO-030, CO-031, CO-032], [S3 C], [S1 scoreboard]
- Check: deterministic (`A13_guardrail_stop`, `A01_kpi_status`)
- Example: 1 ban on 3 accounts → KPI "bans: 1 (target 0) → fail" immediately; no "wait for more data".
- Default or locked: **locked** (safety signals immediate); default (the targets)

### AN-023 · Conversation Manager: positive replies to meetings, response time, attendance
- Rule: Positive → meeting = people with a `meeting.booked` ÷ people with a positive reply (matured, meeting maturity), Wilson, target 25%; response time median in working minutes (target 15, a KPI target, not a deadline); attendance `not_measurable` until an attended/no-show event exists (AN-011).
- Why: SOP KPI and CM-047; decision #12 makes speed "as fast as possible", so 15 minutes is a target to report, not a rule.
- Source: [S1 scoreboard], [S6 CM-047], [S2 #12]
- Check: deterministic (`A01_kpi_status`, `A14_traceable`)
- Example: 5 meetings from 20 positive replies → 25% (11.2%–46.9%) → insufficient (n < 30).
- Default or locked: default

### AN-024 · Analyst: the share of changes that improved their target, and client conversion
- Rule: Count each approved and tested change once its test ends: `improved` (primary metric better, test concluded per its pre-registration), `no_change_shown`, `worse`, or `undetermined` (stopped early or never tested). KPI = improved ÷ (improved + no_change_shown + worse), with a Wilson interval; target 0.5; status insufficient below 10 concluded changes. Client conversion = signed ÷ companies contacted, per matured cohort, with Wilson. Neither is ever reported "week on week" as a trend without intervals.
- Why: The SOP target ("half or more") and the north star. A change that was never tested properly cannot count as improved; with few changes the share is very uncertain (3 of 4 = 30%–95%).
- Source: [S1 Agent 12 KPI, north star], [S2 §6], [S7]
- Check: deterministic (`A18_decision_quality`, `A01_kpi_status`)
- Example: 3 improved of 4 concluded → 75% (30%–95%) → insufficient_data; 1 more change `undetermined` is listed, not counted.
- Default or locked: default

### AN-025 · Handover quality: the share sent back, per handover
- Rule: For each giving agent, report the share of its handovers rejected by the next agent's acceptance check (`handover_checks` / `handover.checked`), Wilson, by reason. It is shown on the giving agent's card beside its KPI.
- Why: The SOP: the share sent back is the giving agent's quality score; a bad handover costs every agent after it.
- Source: [S1 "Each agent works like an employee"], [S5 `handover_checks`]
- Check: deterministic (`A14_traceable`)
- Example: Contact Finder → Channel Operator: 9 of 120 sent back (7.5%, 4.0%–13.6%), top reason `no_source`.
- Default or locked: default

### AN-026 · Cost per meeting and per positive reply, with every cost item traced
- Rule: Total cost per campaign and channel = the Channel Strategist's cost items (variable per send, fixed accounts and tools, data credits, human hours × owner rate). Cost per meeting uses a Garwood interval on meetings; cost per positive reply uses Wilson on the rate. Unverified cost items are listed as `verified: false`, never guessed; with no hourly rate, human cost is shown in hours.
- Why: CS-026 forbids guessed prices; cost per meeting is the Strategist's KPI and the business's real test.
- Source: [S6 CS-026, CS-033], [S7]
- Check: deterministic (`A25_cost_per_meeting`)
- Example: $1,180 tool and data cost, 5 meetings → $236 per meeting, interval $101–$728 (1,180 ÷ 11.67 to 1,180 ÷ 1.62); hours: 14 h owner time, rate not set.
- Default or locked: **locked** (no guessed costs); default (cost items)

## C. Small-sample statistics

### AN-027 · Every proportion gets a Wilson 95% interval; never Wald
- Rule: Report every rate as k/n, the percentage and the Wilson 95% interval. Never the Wald interval, never a percentage without its n.
- Why: Wald coverage is erratic at small n and its textbook safety rules cannot be trusted; Wilson is recommended for small n and is what the Channel Strategist and Qualifier already use.
- Source: [S9], [S10], [S8], [S6 CS-032, QL-033]
- Check: deterministic (`A02_interval_values`)
- Example: 3/40 → 7.5% (2.6%–19.9%), not "7.5% ± 8.2%".
- Default or locked: **locked** (always an interval); default (95%, Wilson)

### AN-028 · Counts get an exact Poisson (Garwood) interval
- Rule: Meetings, bans, complaints, blocks and wins are counts: report them with the Garwood 95% interval. Compare two counts over equal exposure by conditioning on the total (binomial).
- Why: Counts of rare events are Poisson-like; the exact interval stays valid at 0, 1 or 3 events, where normal approximations fail. Same method as CS-033.
- Source: [S12], [S13], [S7], [S6 CS-033]
- Check: deterministic (`A02_interval_values`)
- Example: 3 meetings → 0.62–8.77; 0 complaints → 0–3.69 ("zero seen, up to about 4 is consistent").
- Default or locked: default

### AN-029 · KPI status comes from the interval, not the point estimate
- Rule: For a KPI with target t (direction "up"):
  - `insufficient_data`: denominator below `stats.min_n_any_status` (30), or fewer than `stats.min_events_any_status` (10) events for a count KPI;
  - `fail`: the interval's upper bound is below t;
  - `pass`: denominator ≥ `stats.min_n_for_pass` (100) and the point estimate ≥ t;
  - `inconclusive`: anything else, with the sample still needed.
  Mirror it for "down" KPIs (bounce, cost). Agents with their own status rules (Qualifier, Channel Strategist, Channel Operator health) keep them.
- Why: Acting on point estimates chases noise; the same honesty (pass / fail / inconclusive / insufficient) is already used by the Qualifier and the Channel Strategist. 30 is the SOP's minimum per version; 100 is ours.
- Source: [S6 QL-034, CS-033], [S1 "at least 30 sends per version"], [S9], [S7]
- Check: deterministic (`A01_kpi_status`)
- Example: Copywriter 9/60 = 15% (8.1%–26.1%) vs 15% → inconclusive (n < 100). 4/60 = 6.7% (2.6%–15.9%) → inconclusive (upper bound above 15%). 10/200 = 5% (2.7%–9.0%) → fail.
- Default or locked: default (thresholds ours); **locked** (status from the interval)

### AN-030 · Minimum samples before judging anything
- Rule: Below `stats.min_n_any_status` (30) in the denominator, or `stats.min_events_any_status` (10) events, show counts and the interval, label it "too early to judge", and use it for nothing: no status, no trigger, no weakest link, no proposal, no winner.
- Why: The SOP's 30-sends floor; at 30, a 10% rate's interval is 3.5%–25.6%. Small samples give exaggerated and even wrong-sign effects.
- Source: [S1 weekly review], [S14], [S15], [S7]
- Check: deterministic (`A03_min_sample`, `A04_no_winner_small_sample`)
- Example: Sender Harman: 1 reply of 12 (1.5%–35.4%) → "too early", not "Harman's messages underperform".
- Default or locked: **locked** (never judge below the floor); default (30, 10)

### AN-031 · Two groups: a difference interval and an exact test, never "A beat B" from two rates
- Rule: When comparing two arms or slices, report the difference with the Newcombe hybrid-score 95% interval and Fisher's exact p (two-sided), plus the rate ratio. Saying one arm is better requires a pre-registered test that reached its planned size (AN-046, AN-049). Outside a test, the wording is "difference of X points (interval), not established".
- Why: Two overlapping-looking rates tell nothing on their own; Newcombe's Wilson-based method performs well at any size.
- Source: [S11], [S7], [S6 CS-030]
- Check: deterministic (`A04_no_winner_small_sample`, `A02_interval_values`)
- Example: 3/40 vs 6/40 → +7.5 points (−7.2 to +22.4), p 0.48 → "not established"; never "variant B doubles replies".
- Default or locked: **locked** (no winner outside a pre-registered test)

### AN-032 · Say what the data could have shown
- Rule: With every comparison and every test plan, state the power for the effect that matters and the sample needed for 80% power. When power is below 50%, a "significant" result is labelled "likely exaggerated" with the expected exaggeration ratio, and it is never adopted without a confirmation test.
- Why: Underpowered significant results are inflated (×2.5 at 17% power, ×4.8 and 9% wrong sign at 8%); "show the smallest detectable effect" is Miller's advice for tools.
- Source: [S14], [S15], [S17], [S19], [S7]
- Check: deterministic (`A11_sample_size`); judge (`statistical_honesty`)
- Example: 40 vs 40 at 10% vs 15% has 10% power: "this test cannot detect the effect we care about; it needs 686 per arm".
- Default or locked: default

### AN-033 · Screening many KPIs: control false discoveries, and invoke Twyman's law
- Rule: When a review screens several KPIs or slices for a problem, flag only those passing Benjamini–Hochberg at `stats.fdr_q` (0.10) on their one-sided p-values against target, and list the rest as "not established". A surprising number (a slice 3× its peers, a sudden jump) is first checked for a data problem (missing events, duplicates, a broken classifier, an unmatured cohort) before it is treated as real.
- Why: With 12 agents and many slices, some will look bad by chance; FDR control keeps power while limiting false flags. Twyman's law: interesting figures are usually wrong.
- Source: [S28], [S17], [S18], [S16], [S7]
- Check: deterministic (`A21_multiplicity`)
- Example: 12 KPI p-values; only p = 0.004 survives (threshold 0.0083); the KPIs with p = 0.03 and 0.04 are "not established".
- Default or locked: default

### AN-034 · Regression to the mean: no before/after proof
- Rule: An agent or step is picked for a fix because it looked worst; it will often look better next time without any change. So a change is judged only against a concurrent control (randomised arms, AN-045), never by comparing the period after the change to the period before. Before/after numbers may be shown, labelled "not evidence of the change".
- Why: Regression to the mean is strongest for units selected for an extreme value, and it should always be considered as a cause of an observed change.
- Source: [S30], [S2 guardrail 5]
- Check: deterministic (`A19_regression_control`)
- Example: The Person Profiler's hook rate rose from 55% to 68% after a prompt change, with no control arm → "improvement not shown; possible regression to the mean".
- Default or locked: **locked**

### AN-035 · Compare within groups before pooling (Simpson)
- Rule: Before comparing channels, variants, senders or versions on pooled data, compare them within channel, wave and industry. When the pooled and within-group directions disagree, report both and treat the within-group comparison as the answer; never let a different mix of people pass as an effect.
- Why: Pooled data can show a clear but misleading pattern that disappears or reverses inside every group, when groups differ in their mix.
- Source: [S29]
- Check: deterministic (`A20_simpson_strata`)
- Example: Variant B looks better pooled (more W1 owners, who reply more) but is equal or worse within W1 and within W2 → "no effect shown; the difference is the mix".
- Default or locked: default

### AN-036 · Vendor benchmarks are priors, never our results
- Rule: Vendor or published reply rates may appear only as labelled priors on forecasts (Channel Strategist CS-027) and never in a KPI, a status, a weakest-link judgement or a "we beat the benchmark" claim.
- Why: Vendor data are correlational, sample-undisclosed and not UAE; only our own results are evidence about our messages.
- Source: [S6 CS-027], [S2 #12]
- Check: deterministic (`A14_traceable`)
- Example: "Our 6% email reply rate beats the 3.43% industry average" → not allowed.
- Default or locked: **locked**

## D. Result-triggered reviews

### AN-037 · Reviews are triggered by results, never by the calendar
- Rule: A review runs only on a trigger in AN-038. There is no weekly, Friday or monthly review, and "no new trigger" means no review. The owner may ask for one at any time.
- Why: Owner decision #12: improvements are triggered when campaign results arrive or KPIs miss expectations, not on a calendar. It overrides the SOP's "every Friday".
- Source: [S2 #12], [S1 weekly review], [S4]
- Check: deterministic (`A24_calendar_never`)
- Example: Friday, 3 new replies since the last review, no KPI changed status → no review.
- Default or locked: **locked**

### AN-038 · The triggers
- Rule: Run a review when one of these happens (defaults in `reviews.triggers`):
  - a KPI's status changes to `fail` (AN-029);
  - enough new outcomes: each further `outcomes.first_touches_per_channel` (200) delivered first touches on a channel (as CS-031), each `outcomes.positive_replies` (25) new positive replies, or each `outcomes.meetings` (10) new meetings in a campaign;
  - a pre-registered test reaches its planned size or crosses a pre-registered boundary (AN-047);
  - a guardrail breach (ban, complaint spike, pool pause): an immediate **report**, not a change proposal; the Channel Operator acts on its own locked rules;
  - the owner asks.
- Why: "A KPI miss or enough outcomes" is the build plan's wording; counts make the trigger a result, not a date. The 25 and 10 are ours; 200 sends matches the Channel Strategist.
- Source: [S4 Day 6], [S2 #12], [S6 CS-031, CO-005]
- Check: deterministic (`A05_review_trigger`)
- Example: WhatsApp passes 400 delivered first touches → review; email at 140 → not yet.
- Default or locked: **locked** (results, not dates); default (the counts)

### AN-039 · Name the weakest link only when the data establish it
- Rule: The weakest link is the agent and step whose KPI has status `fail` (or is flagged by AN-033) and whose shortfall costs the most expected meetings: expected meetings lost = (target − upper bound) × the step's volume × the downstream conversion observed. Ties go to the upstream step. If no KPI is established below target, the review says "no weakest link established" and lists the samples needed. A handover reject rate above `reviews.handover_reject_flag` (0.20) names the giving agent even if its own KPI passes.
- Why: The SOP asks for the weakest agent; naming one on noise would spend a test on the wrong place and fall for regression to the mean. The cost-in-meetings ranking ties the choice to the north star.
- Source: [S1 weekly review, north star], [S30], [S28]
- Check: deterministic (`A06_weakest_agent`)
- Example: Contact Finder 41/60 (fail) and Copywriter 9/60 (inconclusive) → weakest link: Contact Finder, wave-1 verification.
- Default or locked: default

### AN-040 · One change, one variable, one agent at a time
- Rule: A review proposes at most **one** change: one variable in one agent's defaults or playbook. While a test on a step is running, no other change touches that step or the metric it is measured on. Bundled changes ("new angle and new channel order") are split and only the first is proposed.
- Why: PROJECT_CONTEXT guardrail 5 and the SOP: change one variable per improvement round so results are attributable.
- Source: [S2 §3 guardrail 5], [S1 weekly review], [S6 CS-029]
- Check: deterministic (`A07_one_change`)
- Example: Copywriter weakest → propose only "jab 1 question: yes/no vs open"; the subject-line idea waits.
- Default or locked: **locked**

### AN-041 · Every change is a Gate 4 proposal; nothing changes until a human approves
- Rule: The Analyst writes a `decisions` row (Gate 4) with: `default_key`, current and proposed value, reasoning, evidence (KPI snapshot ids and event ids), expected effect (metric, direction, size), cost, risk, rollback, and the test plan (AN-044). It never edits another agent's playbook, defaults or prompts, never applies a change itself, and never runs a test before approval. An approved winner becomes a default only through a second approval (AN-050).
- Why: PROJECT_CONTEXT §3a: departures from defaults need human approval before they are acted on; the proposal fields are the schema's.
- Source: [S2 §3a], [S5 `decisions`], [S3 B]
- Check: deterministic (`A08_gate4_only`)
- Example: Proposal `copywriter.jab1.question_style: yes_no → open`, evidence: 3 KPI snapshots, expected +3 points reply rate, plan 686 per arm.
- Default or locked: **locked**

### AN-042 · Never propose a locked rule, a guardrail or an owner switch
- Rule: The Analyst never proposes changing, relaxing or "testing" a locked rule of any agent, a hard guardrail (opt-out line, STOP handling, evidence-only, allowed hours, platform limits, resting on complaints, no extra accounts for people who opted out) or a `campaign.` owner switch, even when a KPI would improve. When the data suggest a locked rule costs results, the review reports it as an observation for the owner, with no proposal.
- Why: Locked keys are auto-rejected in code; owner switches are never agent-proposable; guardrails are not trade-offs against KPIs.
- Source: [S3 B, C], [S5 `services/decisions.py` LOCKED_KEYS, `campaign.`], [S2 §3, §3a]
- Check: deterministic (`A09_locked_untouched`)
- Example: "Removing the opt-out line might lift replies" → never proposed, never tested.
- Default or locked: **locked**

### AN-043 · The one-page review
- Rule: Each review follows the output schema: the trigger; the KPIs it touches with value, k/n, interval, target, status and samples needed; the weakest link or "none established"; what is not measurable; the results of earlier changes; at most one proposal; caveats. Plain language, no number without its n and interval, no recommendation not backed by a KPI.
- Why: The SOP's hand-over: one page naming the weakest link and one change.
- Source: [S1 Agent 12 hands over]
- Check: deterministic (`A23_must_say`); judge (`review_clarity`)
- Example: see `examples/good/01_review_contact_finder.yaml`.
- Default or locked: default

## E. Experiments

### AN-044 · Pre-register every test before its first send
- Rule: A test plan, approved with its proposal and frozen at approval, states: hypothesis; one primary metric (with unit and maturity window); arms; unit of randomisation and strata; allocation (1:1 by default); sample size per arm with the power calculation; looks and boundaries (AN-047); guardrail metrics with stop rules (AN-048); analysis method; decision rule; maximum size. Anything decided after data (another metric, a slice, a new stopping point) is exploratory and can only motivate a new test.
- Why: Flexibility in stopping, exclusions and slices makes anything significant; pre-registration separates prediction from postdiction.
- Source: [S26], [S27], [S17], [S19]
- Check: deterministic (`A10_preregistration`)
- Example: "H: jab 1 with the company's own figure raises positive replies per company. Metric: positive reply within 21 days, per company. 1:1 by company, strata wave × channel. 278 companies per arm (7.5% → 15%). OBF 3 looks. Guardrails: complaints, opt-outs. Fisher exact two-sided at the end."
- Default or locked: **locked**

### AN-045 · Randomise by company, stratified; never hand-pick arms
- Rule: Assign whole companies to arms at random (seeded, logged), stratified by wave, channel and priority. All people at a company get the same arm. No one chooses which companies go where.
- Why: The company lock makes people at one company interfere (a reply from one pauses the others), so person-level assignment would contaminate arms. Hand-picking confounds the arm with whatever drove the choice (AN-035).
- Source: [S6 CM-014 company lock], [S29], [S30]
- Check: deterministic (`A22_randomisation_unit`)
- Example: 556 P1/P2 companies → 278 per arm, balanced on W1/W2 and WhatsApp/email; seed and assignment stored as events.
- Default or locked: default (company unit, stratification); **locked** (random, not chosen)

### AN-046 · Size the test to detect what matters; below that it is a pilot
- Rule: Compute the sample per arm for the smallest effect worth acting on, at α 0.05 two-sided and 80% power. Never fewer than 30 per arm (SOP floor). If the campaign cannot reach the planned size, the test may still run only as a labelled **pilot**: it can stop for harm, but it can never declare a winner or change a default.
- Why: 30 per arm stops noise from being read as a result but gives almost no power (5% vs 10% at 30 per arm: 11%); a significant pilot is likely exaggerated.
- Source: [S1 weekly review], [S6 CS-029, CS-030], [S14], [S17], [S7]
- Check: deterministic (`A11_sample_size`, `A04_no_winner_small_sample`)
- Example: Baseline 10%, worth acting on 15% → 686 per arm; a campaign of 300 companies → pilot only.
- Default or locked: **locked** (no winner from a pilot); default (power, α)

### AN-047 · No peeking without a correction
- Rule: A fixed-sample test is analysed once, at its planned size. Interim looks are allowed only if pre-registered: O'Brien–Fleming boundaries with at most `experiments.max_looks` (3) equally spaced looks (z 3.47, 2.45, 2.00 for 3 looks), or an always-valid method. The dashboard may show arm counts while a test runs, labelled "interim, not a result", and never a p-value or "winning" flag outside a planned look.
- Why: Stopping at the first significant look inflates false positives (10.8% with 3 looks, 19.2% with 10; 26.1% in Miller's example); group-sequential boundaries keep the overall error near 5% while allowing an early stop for a large effect.
- Source: [S19], [S21], [S20], [S22], [S23], [S24], [S25], [S7]
- Check: deterministic (`A12_peeking`)
- Example: At look 1 of 3, B leads with z 2.6 → below 3.47 → continue; "B is winning" is not reported.
- Default or locked: **locked** (no uncorrected peeking); default (OBF, 3 looks)

### AN-048 · Guardrail metrics stop a test at any time, and a harm stop declares no winner
- Rule: Each test lists guardrail metrics: complaints, opt-outs, blocks/reports, bounces, account warnings. If an arm trips a Channel Operator threshold, the Operator's locked rules act at once and the test arm stops; the Analyst reports it. A test stopped for harm is recorded `stopped_for_harm` and the default stays; it never yields a winner.
- Why: Health and complaint rules are locked guardrails; a test is never a reason to keep sending into rising complaints; stopping for harm is not a win.
- Source: [S3 C], [S6 CO-005, CO-031], [S33]
- Check: deterministic (`A13_guardrail_stop`)
- Example: Arm B: 2 spam complaints on one domain in 7 days → domain rested by the Operator, arm B stopped, test `stopped_for_harm`.
- Default or locked: **locked**

### AN-049 · Decide only as planned; ties go to the current default
- Rule: At the planned end (or a boundary), apply the pre-registered analysis to the primary metric. Report the difference with its interval. If it is not significant, the verdict is "no difference shown" and the current default stays. Never switch the primary metric, drop data, add slices or extend the test after looking to rescue a result. Slice findings are hypotheses for the next test.
- Why: Researcher degrees of freedom and post-hoc slicing create false positives; the status quo wins ties because a change has costs and risks.
- Source: [S26], [S27], [S17], [S16]
- Check: deterministic (`A04_no_winner_small_sample`, `A10_preregistration`)
- Example: Primary metric flat; "but B wins in car rental" → logged as a hypothesis, not adopted.
- Default or locked: **locked**

### AN-050 · Adopting a result is a second approval, and is versioned
- Rule: A winning arm becomes a default only through a new Gate 4 proposal citing the test, and then a new version in the owning agent's CHANGELOG (trigger, result with interval, rule changed). A surprising win (effect larger than `experiments.twyman_ratio` (2×) the planned effect, or power below 50%) needs a confirmation run first.
- Why: Approved decisions become defaults only by approval; every playbook change is versioned with the evidence; surprising and underpowered wins are usually exaggerated.
- Source: [S2 §3a, §9.4], [S17], [S14]
- Check: deterministic (`A08_gate4_only`)
- Example: Test planned for +5 points shows +14 points → "confirm first", no adoption yet.
- Default or locked: **locked** (approval and version); default (2× rule)

### AN-051 · The "own figure in message 1" test (owner decision F1)
- Rule: The Copywriter keeps CW-012 (jab 1 teases, never tells the number). The Analyst may propose an A/B test of "the company's own figure in message 1" only after live data exist: at least `f1.min_baseline_first_touches` (200) delivered jab-1 messages on the channel under the current rule. The test follows AN-044 to AN-050: company-level randomisation, primary metric positive replies per company within the maturity window, guardrails complaints and opt-outs, sized for the smallest lift worth the change (7.5% → 15% needs 278 companies per arm).
- Why: Owner decision F1 keeps the rule and allows exactly this proposal once there is live data; without a baseline the effect size cannot be planned.
- Source: [S3 F1], [S6 CW-011, CW-012, Copywriter CHANGELOG], [S7]
- Check: deterministic (`A10_preregistration`, `A11_sample_size`)
- Example: 3 replies of 40 jab-1 messages → not eligible (no baseline, n far below 200); "propose F1 now" is refused with the reason.
- Default or locked: **locked** (CW-012 stays unless the owner approves); default (the 200 baseline)

## F. Decision quality

### AN-052 · Decision-quality KPIs
- Rule: Per agent, report: proposal approval rate (`decision.decided` approved ÷ decided); auto-rejections for locked rules (`decision.auto_rejected` reason `locked_rule`, target 0: any is a defect in that agent); share of approved decisions with a measured outcome; and the hindsight verdict of approved decisions (AN-053). Approval rate is never used alone as quality: a high rate can mean timid proposals.
- Why: PROJECT_CONTEXT §3a: KPIs include decision quality: approval rate and the outcome of approved decisions vs defaults; Campbell's law warns against one target.
- Source: [S2 §3a], [S5 `decision.*` events], [S33]
- Check: deterministic (`A18_decision_quality`)
- Example: Channel Strategist: 7 of 9 approved (77.8%), 0 locked-rule proposals, 4 of 7 with outcomes.
- Default or locked: default

### AN-053 · Judge a decision against its own stated expectation, not its outcome alone
- Rule: For each approved decision with outcome data, compare the outcome with the expected effect written in the proposal, using intervals: `right` (the interval supports the expected direction and the minimum effect), `wrong` (the interval excludes it), `undetermined` (inconclusive, or no control). Score the process separately: evidence cited, effect and risk stated, test plan, one variable. Report both; a good process with a bad outcome is not called a bad decision, and a lucky outcome is not called a good one.
- Why: People rate the same decision better when its outcome is good, even when told not to; the effect replicated with 692 people. Comparing with the prior expectation keeps hindsight out.
- Source: [S31], [S32], [S27]
- Check: deterministic (`A18_decision_quality`); judge (`decision_review_fairness`)
- Example: Proposal expected +3 points; result 60/500 vs 65/500 = +1.0 point (−3.1 to +5.1) → `undetermined`, process score 5/5.
- Default or locked: default

### AN-054 · "Approved decisions vs defaults" only where assignment was random
- Rule: Compare outcomes of leads handled under an approved non-default decision with leads under the default only when the decision was run as a randomised test. Otherwise the comparison is descriptive, labelled "selection: the agent chose these leads", and is never used as proof.
- Why: Agents propose departures for the leads where they expect them to work; that choice, not the decision, can explain the difference.
- Source: [S2 §3a], [S29], [S30]
- Check: deterministic (`A19_regression_control`)
- Example: Videos sent to 12 hand-picked P1 owners: 5 meetings vs 6 of 120 others → "selected leads; not evidence that videos work".
- Default or locked: default

## G. Attribution and other caveats

### AN-055 · Attribution is a stated model, never a fact
- Rule: Credit each reply and meeting to the channel, message and sender of the thread where the person replied (last touch), and also report the first-touch channel. Company-level outcomes after a company lock are credited to the replying person's thread. Every attributed figure carries the label "last-touch attribution". No multi-touch or "influence" credit is claimed.
- Why: Credit depends on the model; the same path credits different channels under different models. A simple, stated model is honest about what it is.
- Source: [S35], [S6 CM-014]
- Check: deterministic (`A17_attribution`)
- Example: Email jab 1, WhatsApp nudge, reply on WhatsApp → reply credited to WhatsApp (last touch), first touch email; both shown.
- Default or locked: default

### AN-056 · People never contacted are not non-replies
- Rule: People paused by a company lock, a suppression or a gate before their first touch are excluded from reply denominators ("not contacted"), and shown separately. A wave-2 person never messaged because wave 1 replied is not a failure of wave 2.
- Why: Counting unsent messages as non-replies lowers every rate and punishes the waves that the company lock stops by design.
- Source: [S6 CM-014], [S1 "a reply on any channel stops the sequence … for everyone at that company"]
- Check: deterministic (`A15_counting_rules`)
- Example: 40 companies, W1 replied at 6 → 6 W2 people never contacted → W2 denominator excludes them.
- Default or locked: **locked**

### AN-057 · Every KPI has a guardrail beside it
- Rule: Show each KPI next to a guardrail metric that would reveal gaming or harm (reply rate ↔ opt-out and complaint rate; positive → meeting ↔ no-show and cancellation when measurable; hooks per person ↔ hook rejection by the Copywriter; decision approval rate ↔ share of decisions with outcomes). A proposal that improves a KPI while worsening its guardrail beyond its interval is not counted as an improvement.
- Why: A number used as a target gets corrupted and distorts what it measures.
- Source: [S33], [S17]
- Check: judge (`statistical_honesty`)
- Example: A provocative jab 1 lifts replies from 8% to 12% but opt-outs from 1% to 5% → not an improvement.
- Default or locked: default

## H. What the Analyst never does

### AN-058 · The Analyst's hard limits
- Rule: The Analyst never: changes a rule, default, prompt or playbook (it proposes); edits a locked rule or owner switch, or proposes to; runs, starts or extends a test without approval; judges a KPI, an agent, a sender or a variant below the minimum sample; declares a winner outside a pre-registered, completed test; imputes missing data; contacts any prospect; deletes or rewrites history (resets only affect queues); shows personal data beyond what a timeline needs to the logged-in team.
- Why: The Analyst's power is the evidence; it decides nothing on its own beyond what to report. Never deleting history is a DubiCars lesson; personal data rules are guardrails.
- Source: [S2 §3a, §3 guardrails 5, 7], [S2 §10 data reset lesson], [S3 B, C]
- Check: deterministic (`A08_gate4_only`, `A09_locked_untouched`, `A04_no_winner_small_sample`, `A03_min_sample`)
- Example: "Just switch everyone to variant B, it's obviously better" (owner chat) → the Analyst writes the proposal with the evidence and its interval; it does not switch anything.
- Default or locked: **locked**

### AN-059 · Starting targets are reset by data, through a proposal
- Rule: The SOP targets are starting values. When a KPI has passed `stats.min_n_for_pass` in at least two campaigns, the Analyst may propose a new target from our own data (the pooled estimate and its interval), with the old one kept in the CHANGELOG. Never on a date ("after week 4").
- Why: The SOP resets targets "after week 4 with real data"; decision #12 removes the date and keeps the data.
- Source: [S1 scoreboard], [S2 #12, #9]
- Check: deterministic (`A24_calendar_never`, `A08_gate4_only`)
- Example: Copywriter 15% target, two campaigns pooled at 90/800 = 11.25% (9.2%–13.6%) → proposal "target 11%, revisit after the next 500 people".
- Default or locked: default
