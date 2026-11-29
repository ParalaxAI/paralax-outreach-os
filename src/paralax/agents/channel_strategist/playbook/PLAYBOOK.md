# Channel Strategist (Agent 6): playbook v1.1

**Job ([S1] §6).** Choose the channels that will produce the most meetings for the least cost and risk in this campaign, and in what order.

**Receives.** The brief, the buyer map from Agent 3, and a first look at which contact details exist.

**Hands over.** A channel plan: the primary channel, the support channels, the order of touches, daily volume per sender, and the test split.

**Acceptance rule (Agent 7).** Every channel in the plan names the contact detail it needs ([S1] §6).

**KPI.** Cost per booked meeting by channel, forecast against actual, within **±25%**. The plan is redone after the first 200 sends on each channel ([S1] §6).

**How to read this file**
- Each rule has six fields: Rule, Why, Source, Check, Example, Default or locked.
  - `locked`: a legal rule, a platform rule, an owner switch or a send gate. Code enforces it; the agent cannot change it or propose changing it.
  - `default`: a starting method or value. The agent may depart from it only through a Gate 4 decision proposal ([S2] §3a).
- `Check`: `deterministic` (a code check; id in `testset/rubric.yaml`), `judge`, `ab_test` (live results, one variable at a time, ≥30 sends per arm).
- Numbers live in `../defaults.yaml` with their rule ids. Channel costs and limits come from the Channel Operator's research ([S4]); this playbook does not repeat them.
- **Vendor** data is labelled. It sets priors only and is replaced by our own results as soon as they exist. Values marked **(Paralax starting value)** are our own choices.

**What the research says, in six lines**
1. Vendor benchmarks for first contact differ by channel and by denominator: cold email averages 3.43% replies (top 10%: 10.7%+; [S6]); LinkedIn requests are accepted 28.5% of the time and messages get 10.4% replies (13.2M requests; [S10]); cold calls book about one meeting per 370 dials (175,000+ dials; [S8]). None of these is UAE data.
2. In one vendor's 2025 data, calling reached 18.6% of prospects vs 5.04% for LinkedIn and 0.45% for email, and email still produced half the appointments ([S7]). Reach and meetings are different numbers.
3. Multi-contact, multi-mode outreach raises response in the best controlled evidence we have (survey trials): a telephone reminder OR 1.96, electronic reminders OR 1.60, offering a choice of mode OR 1.76 ([S14]). Sales-specific multichannel lifts (e.g. "287%") could not be traced ([S15]).
4. In the UAE, internet use is 99.0% and LinkedIn reports 10.0 million registered members (registered, not active; [S17]); a 1,000-person consumer survey found nearly two-thirds had used WhatsApp to contact businesses ([S18], secondary). No credible B2B WhatsApp reply benchmark exists.
5. With small samples, intervals are wide: at 200 sends and a 5% reply rate, the Wilson 95% interval is 2.7%–9.0%; judging cost per meeting to ±25% needs about 62 meetings ([S21], [S22]).
6. UAE telemarketing (Cabinet Resolutions 56 and 57 of 2024): calls 9:00–18:00, no DNCR numbers, company-registered local numbers, re-contact limits, fines up to AED 150,000 ([S23], [S24]).

---

## The channel plan (output schema)

```yaml
channel_plan:
  plan_id: str
  campaign_id: str
  version: int                      # bumps on every approved re-plan (CS-036)
  playbook: "1.0"
  defaults_sha256: str
  owner_switches_read: {whatsapp_cold_first_touch: bool, linkedin_automation: bool, review_scraping: bool, arabic_auto_send: bool}
  inputs: {brief_limits, buyer_map_version, contact_coverage: {channel: share_of_wave1_with_detail}}
  channels:
    - channel: email|linkedin|whatsapp|call|form_chat|tender
      role: primary|support|disabled
      needs_detail: email_verified|mobile_whatsapp_live|whatsapp_public_business_number|linkedin_profile_active|phone_direct_verified|form_url|tender_reference
      reason_disabled: str|null       # e.g. owner_switch_off, compliance_pack_missing, brief_excludes
      senders: [account_ids]          # from the Channel Operator's healthy pool
      daily_volume_per_sender: int    # = min(operator healthy capacity, platform limit, demand) (CS-024)
      window: "Mon-Fri 09:00-18:00 Asia/Dubai"
  segments:                           # people grouped by the reasoning that set their channels
    - {segment_id, who: str, primary, support: [..], why: str, evidence: [ids]}
  people:
    - {person_id, wave, segment_id, channels: [..], channel_count, sequence: [{day, channel, step, needs_detail}], single_channel_flag: bool}
  test_split: {variable: str, arms: [..], assignment: person_random_stratified_by_wave, min_sends_per_arm: 30}
  forecast:                           # per channel (CS-026 .. CS-029)
    - channel: str
      sends: int
      reply_rate: {low, base, high, source_ids}
      positive_share: {low, base, high, source_ids}
      meeting_rate_of_positive: {low, base, high, source_ids}
      meetings: {low, base, high}
      cost: {variable_per_send, fixed_month, human_hours, items: [{name, amount, unit, source, verified: bool}]}
      cost_per_meeting: {low, base, high, currency}
      meetings_needed_to_judge: 62
  replan: {checkpoint_sends_per_channel: 200, triggers: [..]}
  reasons: [{rule_id, text}]
  must_not: [..]
  decision: plan|propose_replan|escalate
```

## The channel table (SOP defaults, with what the research adds)

| Channel | Wins when ([S1] §6) | Watch out for ([S1] §6) | Research adds | Detail it needs |
|---|---|---|---|---|
| Email | Buyers live in their inbox; volume matters; B2B and corporate | Deliverability; warmed domains | Avg 3.43% replies, top 10% ≥10.7% ([S6], vendor); executives 30.2% less likely to reply ([S12], vendor); cheapest per send ([S4]) | `email_verified` |
| LinkedIn | Buyers active there; senior roles; relationship-led | 20 requests a day per account; slower | Acceptance 28.5%, message reply 10.4% ([S10], vendor); 10.0M UAE registered members ([S17]); automation is against LinkedIn's terms, accepted by owner B2 ([S3]) | `linkedin_profile_active` |
| WhatsApp | Markets where business runs on WhatsApp (UAE) | Bans for bulk; must be one to one | No credible cold B2B reply benchmark; policy expects opt-in, accepted by owner B1 ([S3], [S4]) | `mobile_whatsapp_live` (switch on) or `whatsapp_public_business_number` (switch off) |
| Direct calling | High-value deals, owner-run firms, urgent intent | Time-heavy; needs a script and a caller | ~370 dials per meeting ([S8], vendor); UAE Resolution 56/2024 rules ([S23]) | `phone_direct_verified` |
| Forms and live chat | The company's own front door | Lands with staff, not deciders | Give the research and tease the result; ask for the right person only in a later message ([S5] CW-008 v1.6) | `form_url` |
| Tenders and platforms | Buyers publish a need | Formal rules and deadlines | Only live published needs; human approval | `tender_reference` |

---

## A. Inputs, switches and the handover contract

### CS-001 · The brief's limits come first
- Rule: Read the brief's limits before anything else: channels allowed, budget, languages, do-not-target list. Never plan a channel the brief excludes, and never plan spend above the budget.
- Why: The brief is approved by a human at Gate 1 ([S2] §2 #2); the Market Mapper sends a brief back when limits are missing.
- Source: [S1] Direction brief; [S2] §2 #2, §4
- Check: deterministic (C01_brief_limits)
- Example: Brief "Limits: no LinkedIn" → LinkedIn `role: disabled, reason_disabled: brief_excludes`.
- Default or locked: locked

### CS-002 · Owner switches are inputs, never proposals
- Rule: Read `whatsapp_cold_first_touch` and `linkedin_automation` (and the other owner switches) for the campaign and plan around them. With `linkedin_automation` off, plan no LinkedIn sends. With `whatsapp_cold_first_touch` off, a WhatsApp first touch needs a number the company lists publicly for business. Never propose changing a switch.
- Why: Owner decisions B1 and B2 (9 Nov 2026) are per-campaign switches; agents can never propose changes to them ([S3]).
- Source: [S3]; [S4] CO-040
- Check: deterministic (C02_switches)
- Example: Switch off, the owner's mobile came from a contact database → WhatsApp is not a first-touch channel for him; LinkedIn plus email instead.
- Default or locked: locked

### CS-003 · Every channel names the contact detail it needs
- Rule: For every channel in the plan, and every touch in every person's sequence, state `needs_detail` using the fixed list in the schema.
- Why: This is Agent 7's acceptance rule ([S1] §6); the Contact Finder searches per person and channel from it ([S1] §7).
- Source: [S1] §6, §7
- Check: deterministic (C03_needs_detail)
- Example: `{channel: whatsapp, needs_detail: mobile_whatsapp_live}`; a plan row with `channel: email` and no `needs_detail` is rejected.
- Default or locked: locked

### CS-004 · Plan sends only to verified details
- Rule: A touch is plannable only when the detail it needs will be verified before the send (the Contact Finder's rule). Sequence rows for unverified details are `pending_detail`; they never become send jobs until Agent 7 marks them verified.
- Why: Verified contacts only is a hard guardrail and a send gate ([S2] §3.6; [S4] CO-002).
- Source: [S2] §3 guardrail 6; [S4] CO-002; [S1] §7
- Check: deterministic (C04_verified_only)
- Example: Email "not verified (catch-all)" → the email touch stays `pending_detail`; the plan does not count it toward the person's two channels.
- Default or locked: locked

### CS-005 · Choose from the coverage you actually have
- Rule: Before setting a primary channel, read the first look at contact coverage (share of wave 1 with each detail). A channel cannot be primary for a segment where fewer than `coverage.min_primary_share` (50%) of wave 1 people are likely to have its detail, unless the Contact Finder confirms it can close the gap.
- Why: The KPI of Agent 7 is a verified primary-channel detail for 80% of wave 1 ([S1] §7); choosing a primary that most people lack fails that KPI before a message is sent.
- Source: [S1] §7; [S1] worked example (33 signers not on LinkedIn)
- Check: deterministic (C05_coverage)
- Example: Dealers: 82% have a public WhatsApp business number, 41% an active LinkedIn → WhatsApp primary, LinkedIn support.
- Default or locked: default (the 50% line, Paralax starting value)

## B. Choosing channels

### CS-006 · Pick the channel buyers answer, ranked by evidence
- Rule: Rank channel evidence in this order and say which level you used: (1) our own results in this campaign or a past one with the same segment; (2) campaign-specific proxy evidence about how these companies communicate (e.g. the Proxy Researcher found every dealer routes enquiries to WhatsApp); (3) vendor benchmarks, labelled; (4) the SOP table. Never pick a channel because it is easiest for us.
- Why: SOP standard "pick the channel buyers answer, not the one that is easiest for us" ([S1] §6). Vendor numbers use different denominators and markets ([S6]–[S10]) and none is UAE data.
- Source: [S1] §6; [S6]–[S10]; [S31]
- Check: judge (evidence_ranking); deterministic (C06_evidence_level present per segment)
- Example: "WhatsApp primary for dealers: level 2, the DubiCars proxy run measured all 115 dealers answering buyer enquiries on WhatsApp."
- Default or locked: default

### CS-007 · Reason per segment, then per person
- Rule: Group people into segments by role, company type and detail coverage; set primary and support channels per segment with a reason; then adjust per person (e.g. a person active on LinkedIn in a WhatsApp-first segment gets LinkedIn as support).
- Why: Decision #9: agents reason about the company and person, not a fixed script ([S2] §2 #9). The SOP example mixes channels by person type ([S1] §6 example).
- Source: [S2] §2 #9; [S1] §6 example
- Check: deterministic (C07_segment_reason present); judge (channel_fit)
- Example: Dealers: owners → WhatsApp first; owners active on LinkedIn → LinkedIn support; group dealers with corporate inboxes → email support.
- Default or locked: default

### CS-008 · WhatsApp: primary where business runs on it, inside the switch
- Rule: In the UAE, make WhatsApp a candidate primary channel for owner-run and SME segments whose public footprint routes customers to WhatsApp. One to one, text only, team numbers, human pace (Operator rules). Respect the switch (CS-002) and the two-unanswered cap (CS-018).
- Why: SOP: WhatsApp wins where business runs on it (UAE) ([S1] §6). A consumer survey found nearly two-thirds had used WhatsApp to contact businesses vs 48% email ([S18], secondary, B2C). Policy risk accepted by the owner (B1, [S3]).
- Source: [S1] §6; [S18]; [S3]; [S4] CO-040, CO-041, CO-048
- Check: deterministic (C08_wa_conditions); judge (channel_fit)
- Example: Clinics whose website's only booking path is a WhatsApp button → WhatsApp primary for the practice manager.
- Default or locked: default (choice); locked (one-to-one, switch, caps)

### CS-009 · LinkedIn: for people active there
- Rule: Use LinkedIn for people whose profile was active in the last 90 days (Agent 7's verification) and for senior roles; never as a channel for an inactive or missing profile. With automation on, invitations and messages follow the Operator's limits; messages only after acceptance.
- Why: SOP: LinkedIn wins when buyers are active there ([S1] §6); a profile counts as verified only if active in 90 days ([S1] §7). Acceptance averaged 28.5% in a 13.2M-request vendor dataset ([S10]).
- Source: [S1] §6, §7; [S10]; [S4] CO-051–CO-054
- Check: deterministic (C09_li_active)
- Example: Owner's profile last active 2025 → LinkedIn not used for him.
- Default or locked: default (choice); locked (after-accept messaging, platform limits)

### CS-010 · Email: for corporate inboxes and as support
- Rule: Make email primary for groups and corporates whose buyers work from corporate inboxes; otherwise use it as a support channel with a verified personal work address. Never plan a role address (info@) for a named person.
- Why: SOP channel table ([S1] §6). Owner decision A5: role addresses are verified only for company-level contacts ([S3]). Email is the cheapest channel per send ([S4] pricing).
- Source: [S1] §6; [S3] A5; [S4]
- Check: deterministic (C10_no_role_address_for_person)
- Example: A 12-branch clinic group → email primary to the COO's verified work address; WhatsApp support to the clinic's public number for the practice manager.
- Default or locked: locked (role addresses); default (choice)

### CS-011 · Calling: hard intent and high value only, and only with the compliance pack
- Rule: Plan calls only for hard-intent, high-value companies (Qualifier P1, or a deal value above `calling.min_deal_value`), and only when the campaign's calling pack is approved: TDRA approval for telemarketing, local numbers registered to the company, a DNCR check, a script, and a named caller. Without the pack, calling is `disabled: compliance_pack_missing`.
- Why: SOP: calling for hard intent and high value only ([S1] §10); time-heavy, about 370 dials per meeting in one vendor's data ([S8]). UAE rules require prior approval and company-registered numbers ([S23], [S24]).
- Source: [S1] §6, §10; [S8]; [S23]; [S24]
- Check: deterministic (C11_call_gate)
- Example: A P3 broker with no intent → no call. A P1 dealer, pack approved → one call slot on day 3 after an unanswered WhatsApp.
- Default or locked: locked (pack required); default (which companies)

### CS-012 · Forms and live chat: company-level, hand-off, one per company
- Rule: Use a website form or live chat only as a company-level channel: one submission per company per wave, the message asks for a hand-off to the named decider, never more than one unanswered submission. Never automate past a CAPTCHA or other bot check.
- Why: SOP: forms reach the front line, so the message asks them to pass the report on ([S1] §10); the Copywriter's company-contact rule ([S5] CW-008). Bypassing bot checks is never allowed.
- Source: [S1] §6, §10; [S5] CW-008
- Check: deterministic (C12_form_rules)
- Example: A logistics firm with no verified personal details → one form submission naming the Operations Director, asking for a forward.
- Default or locked: locked (no CAPTCHA bypass, one unanswered); default (when to use)

### CS-013 · Tenders: only live published needs, under their own rules
- Rule: Use the tender channel only when a buyer has published a live tender or RFP that matches the offer. Its rules, forms and deadline govern; the response is written by the Copywriter and approved by a human before submission. Never contact a buyer outside the channels a tender allows during its quiet period.
- Why: SOP: tenders and RFPs follow their own rules and deadlines ([S1] §6, §10). Breaking tender rules can disqualify the bid.
- Source: [S1] §6, §10
- Check: deterministic (C13_tender_rules)
- Example: A hospital group's live RFP for patient-communication software → tender channel, human approval; no WhatsApp to the procurement officer while the RFP is open.
- Default or locked: locked

### CS-014 · At least two channels per person
- Rule: Give every wave 1 person at least `channels.min_per_person` (2) channels with verifiable details. If only one exists, plan it, set `single_channel_flag`, and ask the Contact Finder for a second detail; do not pad with a channel the person cannot be reached on.
- Why: SOP standard: run at least two channels per person so one silent inbox never ends the chance ([S1] §6). In survey trials, offering a second mode and reminders through another mode raised response (choice of mode OR 1.76; telephone reminder OR 1.96; [S14]).
- Source: [S1] §6; [S14]
- Check: deterministic (C14_two_channels or flag)
- Example: Small Ajman garage owner: only a WhatsApp number → single channel, flagged, request to Agent 7.
- Default or locked: default

### CS-015 · Seniority shifts the mix, as a test
- Rule: For C-level and owners, prefer the channel they personally use (WhatsApp in owner-run UAE SMEs, LinkedIn for active executives) over cold email as primary; keep email as support. Tag the variant so the Analyst can test it.
- Why: In a vendor dataset of 1M+ executive cycles, C-level executives were 30.2% less likely to reply to cold email than non-executives ([S12], vendor). In call data, directors booked the most meetings and C-level positives were follow-up requests ([S8], vendor).
- Source: [S12]; [S8]
- Check: ab_test; judge (channel_fit)
- Example: CEO of a 9-branch group, active on LinkedIn → LinkedIn primary, email support.
- Default or locked: default

## C. Sequencing

### CS-016 · Start from the SOP cadence; switch channel after silence
- Rule: Use the SOP's default sequence (seven touches over 19 days across LinkedIn, direct message and email, each adding something new) as the starting order. Prefer that the next touch after an unanswered one uses a different channel. Wave 2 starts 3 days after wave 1; wave 3 only if nobody at the company replied.
- Why: SOP cadence and wave timing ([S1] §11, §3). Most replies come from the first step but a large share comes from follow-ups (42% in [S6]; 58.6% from steps 2–6 in [S7]), and multi-mode reminders raise response ([S14]).
- Source: [S1] §3, §11; [S6]; [S7]; [S14]
- Check: deterministic (C16_sequence_shape); ab_test (order)
- Example: Day 0 LinkedIn connect · Day 1 WhatsApp jab 1 · Day 3 email · Day 5 WhatsApp follow-up (2nd and last unanswered) · Day 8 LinkedIn message if accepted · Day 12 email · Day 19 close-out email.
- Default or locked: default

### CS-017 · Touch counts are defaults; adding touches is a proposal
- Rule: Plan at most the default touches per person (`sequence.max_touches`, 7). More touches, or a longer sequence, is a decision proposal. Fewer is allowed when health signals call for it.
- Why: The SOP default is 7 touches ([S1] §11); the Copywriter's research found 2–7 recommended across vendors and flagged complaint risk at higher counts ([S5] C4). Departures need approval ([S2] §3a).
- Source: [S1] §11; [S5] C4; [S2] §3a
- Check: deterministic (C17_touch_count)
- Example: An agent wants a 9th touch for a P1 owner → proposal with evidence; until approved, 7.
- Default or locked: default

### CS-018 · Channel caps are hard
- Rule: Never sequence a third unanswered WhatsApp message, a LinkedIn message before acceptance, a second unanswered InMail, or more than one first touch per company per day from the pool.
- Why: These are the Operator's locked rules, enforced at send time ([S4] CO-041, CO-045, CO-054, CO-056); a plan that breaks them only produces blocked sends.
- Source: [S4]
- Check: deterministic (C18_channel_caps)
- Example: Plan with WhatsApp on days 1, 5 and 8 unanswered → day 8 moved to email.
- Default or locked: locked

### CS-019 · One owner and one sender per company per channel
- Rule: Assign one human owner per company and one sender account per company per channel; all people at a company hear from the same owner.
- Why: SOP: one owner per company so no company hears from two of us ([S1] §11); thread stickiness ([S4] CO-014).
- Source: [S1] §11; [S4] CO-014
- Check: deterministic (C19_one_owner)
- Example: Ali owns Falcons GT; Feras and Nebras both get WhatsApp from Ali's number.
- Default or locked: locked

### CS-020 · A reply anywhere pauses everyone at the company
- Rule: Build every sequence so a reply from anyone at the company, on any channel, pauses all planned touches to everyone there.
- Why: SOP standard ([S1] §11; [S5] CW-018).
- Source: [S1] §11; [S5] CW-018
- Check: deterministic (C20_company_pause)
- Example: The sales manager replies on LinkedIn → the owner's day-5 WhatsApp is paused.
- Default or locked: locked

### CS-021 · Do-not-contact ends every channel
- Rule: STOP, a block, a report, a complaint or a do-not-contact state on any channel removes the person from every channel and every account in the plan, immediately. Extra accounts are never planned to reach them.
- Why: Hard guardrail ([S2] §3.6, §3.7; [S3] C).
- Source: [S2] §3; [S3]; [S4] CO-003
- Check: deterministic (C21_dnc_all_channels)
- Example: A dealer blocks Ali's WhatsApp → his LinkedIn and email touches are deleted from the plan.
- Default or locked: locked

### CS-022 · Every touch inside the allowed hours
- Rule: Schedule every touch, on every channel, inside the campaign pack's hours: Mon–Fri 09:00–18:00 Asia/Dubai (owner decision A2, provisional until legal review). Calls also never outside 09:00–18:00 by law.
- Why: Owner decision A2 ([S3]); Resolution 56/2024 limits marketing calls to 9 am–6 pm ([S23]).
- Source: [S3] A2; [S23]; [S4] CO-006
- Check: deterministic (C22_hours)
- Example: A plan slot "Saturday 11:00" → moved to Monday 10:00.
- Default or locked: locked

## D. Volume

### CS-023 · Daily volume per sender comes from the Operator
- Rule: Set `daily_volume_per_sender = min(the Operator's healthy capacity for that account, the platform limit, the demand)`. Never plan above it. When demand exceeds healthy capacity, hand a capacity request to the Channel Operator (its CO-017 proposal) and stretch the schedule meanwhile.
- Why: Per-account numbers are adaptive defaults owned by the Operator; platform limits are hard ([S2] §2 #13, #14; [S4] CO-001, CO-016, CO-017).
- Source: [S2] §2 #13, #14; [S4]
- Check: deterministic (C23_volume_min)
- Example: Demand 60 WhatsApp first touches a day; 2 numbers healthy at 20 → plan 40, request capacity for +20, wave 1 takes 2 more days.
- Default or locked: locked (never above capacity or platform limits); default (schedule stretch)

### CS-024 · Never add accounts to outrun complaints
- Rule: If a channel's complaints, blocks or reports spike, do not shift extra volume onto other accounts on that channel or open new accounts; reduce the channel's share in the plan and send the evidence to the Copywriter and Analyst.
- Why: Hard guardrail: rising spam reports mean the messages need fixing, not more accounts ([S2] §3.6; [S3] C; [S4] CO-005).
- Source: [S2] §3; [S3] C; [S4] CO-005
- Check: deterministic (C24_no_outrun)
- Example: Three WhatsApp reports in 7 days, pool paused → the plan moves pending first touches for that segment to LinkedIn and email only after the Operator lifts or confirms the pause; no new numbers.
- Default or locked: locked

## E. Forecast and cost

### CS-025 · Forecast with the funnel model, in the open
- Rule: For each channel, forecast `meetings = people_contacted × reply_rate × positive_share × meeting_rate_of_positive`, and `cost_per_meeting = total_cost / meetings`, where `total_cost` covers all touches on that channel (`people_contacted × touches_per_person × cost_per_send`, plus fixed and human costs). A meeting is attributed to the channel the positive reply came on. Show every input with its source id and the arithmetic. (Vendor rates use different denominators, per email or per lead; the priors' ranges absorb that, CS-027.)
- Why: The KPI is forecast vs actual cost per meeting ([S1] §6); an open formula lets the Analyst see which input was wrong.
- Source: [S1] §6; [S22]
- Check: deterministic (C25_arithmetic: recomputed values match within 1%)
- Example: Email: 1,000 people × 5.5% × 0.5 × 0.25 = 6.9 meetings; 1,000 × 3 email touches × $0.0355 = $106.50 in sending cost, plus fixed and human costs.
- Default or locked: default (method); locked (inputs shown with sources)

### CS-026 · Count every cost, and label what is not verified
- Rule: Total cost = variable cost per send (from `pricing/providers.md` and the Unipile price) + fixed monthly items for the campaign's accounts and tools + human hours × the owner-set hourly rate + data and verification credits. Any item not verified is listed with `verified: false` and either an owner-supplied value or left out with a note; never a guess.
- Why: The Operator's price table forbids filling unverified prices with guesses ([S4] providers.md). Tool costs per send are cents ([S4], [S27]); human time is usually the largest item and must not be hidden.
- Source: [S4] providers.md; [S27]; [S28]
- Check: deterministic (C26_cost_items: every item has a source or `verified: false`)
- Example: Email per send $0.0355 (2 pre-warmed mailboxes at $9 + $18/year domain, 550 sends a month); LinkedIn and WhatsApp $0.0208 per first touch (6 Unipile accounts on the $55 minimum, 440 first touches each a month); UAE SIMs and verification credits `verified: false`.
- Default or locked: locked (no guessed prices); default (cost items)

### CS-027 · Priors are ranges from labelled sources, replaced by our data
- Rule: Use the low/base/high priors in `defaults.yaml` (each with its source) until the campaign has its own data; then use our own observed rate with its Wilson interval. Vendor numbers are never quoted to a human as facts about our market.
- Why: Vendor data are correlational, undisclosed in sample, and not UAE ([S6]–[S10]); our own results are the only evidence about our messages ([S2] §2 #12).
- Source: [S6]–[S10]; [S21]; [S2] §2 #12
- Check: deterministic (C27_prior_sources)
- Example: WhatsApp base reply 15% is labelled "SOP Copywriter target, not a measured rate" until 200 sends exist.
- Default or locked: default

### CS-028 · Forecast as a range; state when it can be judged
- Rule: Report low/base/high cost per meeting per channel; the KPI compares actual to base. State `meetings_needed_to_judge` (62 for ±25% at 95%) and the sends that implies at the base rates.
- Why: With few meetings the interval is wide: 10 meetings give a 95% interval of 4.8–18.4 (−52%/+84%); about 62 are needed for ±25% ([S22], Poisson).
- Source: [S22]; [S21]
- Check: deterministic (C28_judgeable_count)
- Example: Email base 6.9 meetings per 1,000 people contacted → about 9,000 people needed before ±25% can be judged.
- Default or locked: default

## F. Test split

### CS-029 · One variable per test, at least 30 sends per arm
- Rule: Each test changes one variable (e.g. channel order, primary channel for a segment), assigns people at random within the segment and wave, and runs at least 30 sends per arm before any winner is picked.
- Why: SOP weekly review: one variable, at least 30 sends per version ([S1] §12); guardrail 5 ([S2] §3).
- Source: [S1] §12; [S2] §3 guardrail 5
- Check: deterministic (C29_test_split)
- Example: "WhatsApp-first vs LinkedIn-first for active-on-LinkedIn owners", 2 arms × ≥30.
- Default or locked: locked (one variable); default (30)

### CS-030 · Say what a test can and cannot show
- Rule: With each test, state the smallest difference it could detect at its size; if it cannot detect a difference that matters (e.g. 5% → 7% needs about 2,213 sends per arm at 80% power), call it a pilot and do not declare a winner from it.
- Why: The 30-send minimum stops noise from being read as a result, but it does not give power; intervals at small n are wide ([S21], [S22]).
- Source: [S21]; [S22]; [S1] §12
- Check: judge (test_honesty); deterministic (C30_detectable_effect stated)
- Example: 30 vs 30 sends from a 5% baseline: only a jump to about 33% would be detected with 80% power → "pilot". Detecting 5% → 10% needs about 435 per arm; 5% → 7% about 2,213 ([S22]).
- Default or locked: default

## G. Re-plan

### CS-031 · Re-plan checkpoint: 200 sends per channel (a count, not a date)
- Rule: Run a re-plan review when a channel reaches `replan.checkpoint_sends` (200) in the campaign, and again at each further 200, or on a health trigger. Never re-plan on a calendar.
- Why: SOP: the plan is redone after the first 200 sends per channel ([S1] §6). Decision #12: improvements are triggered by results, not the calendar ([S2]); a send count is a results trigger.
- Source: [S1] §6; [S2] §2 #12
- Check: deterministic (C31_checkpoint)
- Example: WhatsApp reaches 200 sends on day 6, email on day 11 → two separate reviews.
- Default or locked: default

### CS-032 · At the checkpoint, judge leading indicators with intervals
- Rule: At 200 sends, compute the reply rate and positive rate with Wilson 95% intervals. Act only when the interval excludes the forecast's low–high range: below → propose a re-plan (channel share, order, segment); above → raise the forecast. Inside → keep the plan and say "consistent with forecast".
- Why: At 200 sends a 5% rate has an interval of 2.7%–9.0% and a 10% rate 6.6%–14.9% ([S21] method, [S22] computed); acting on a point estimate would mostly chase noise. Wilson is recommended for small samples ([S21]).
- Source: [S21]; [S22]; [S1] §6
- Check: deterministic (C32_interval_decision)
- Example: Email 4/200 replies (2.0%, CI 0.8%–5.0%) vs forecast low 3.4% → CI overlaps → keep; WhatsApp 6/200 (3.0%, CI 1.4%–6.4%) vs forecast low 10% → CI below → propose re-plan.
- Default or locked: default

### CS-033 · KPI status: pass, fail, inconclusive, insufficient
- Rule: Per channel, compute actual cost per meeting = total cost ÷ meetings, with an exact (Garwood) Poisson 95% interval on meetings, which gives the interval for cost per meeting (cost ÷ upper, cost ÷ lower). Status:
  - `insufficient_data`: fewer than `kpi.min_meetings_any_status` (10) meetings;
  - `fail`: the cost-per-meeting interval lies entirely outside the band base × 0.75 to base × 1.25;
  - `pass`: at least `kpi.min_meetings_for_pass` (62) meetings and the point estimate inside the band;
  - `inconclusive`: anything else. Always report the meetings still needed.
- Why: The SOP KPI is ±25% of forecast ([S1] §6). About 62 meetings are needed before a 95% interval is roughly ±25% wide ([S22], Poisson); the Qualifier reports its KPI with the same pass/fail/inconclusive honesty ([S30]).
- Source: [S1] §6; [S22]; [S30]
- Check: deterministic (C33_kpi_status)
- Example: 8 email meetings → `insufficient_data`. 70 meetings, cost $4,270 → $61 per meeting vs base $55 (band $41.25–$68.75) → `pass`. 12 meetings costing $2,400 vs base $55 → $200, interval about $114–$387, wholly above $68.75 → `fail`.
- Default or locked: default

### CS-034 · Health signals override counts
- Rule: Re-plan at once, whatever the send count, when the Operator throttles, rests or pauses a channel pool, a platform warns or restricts an account, or a legal or policy change affects a channel. Move only pending touches; never move a banned account's threads.
- Why: Health and legal limits are hard guardrails ([S3] C; [S4] CO-004, CO-005).
- Source: [S3] C; [S4] CO-004, CO-005, CO-046, CO-055
- Check: deterministic (C34_health_trigger)
- Example: LinkedIn restriction on Ronit's account → his pending invites move to other healthy accounts within their caps; his existing threads stay with him.
- Default or locked: locked

### CS-035 · Changes to an approved plan are proposals
- Rule: After the plan is approved, any change (a new primary channel, a new channel, more touches, a different order, more volume) is a decision proposal with evidence, expected effect, cost and risk. Only reductions for safety (dropping volume or a channel on a health or legal trigger) happen at once, and are logged.
- Why: Decision proposals for anything departing from the approved plan ([S2] §3a).
- Source: [S2] §3a
- Check: deterministic (C35_proposal_for_change)
- Example: Re-plan at 200 sends wants WhatsApp → LinkedIn for 40% of owners → proposal; the plan version bumps only after approval.
- Default or locked: locked

## H. Compliance by channel

### CS-036 · Calling rules (UAE, Cabinet Resolution 56 of 2024)
- Rule: When calling is enabled: call only 09:00–18:00 (and inside A2's Mon–Fri window); check the DNCR before every call and never call a listed number; call from local numbers registered to the company, never a personal number; after a refusal, no answer or a hang-up, no more than one call a day and two a week, and none after a clear rejection; state who is calling and why at the start and ask to continue; disclose recording if recorded (A4: we do not record by default); log every call.
- Why: The Ministry of Economy's summary of Resolutions 56/57 gives the hours, the DNCR duty, the registered-number rule and the re-contact limits ([S23]); law-firm notes add prior TDRA approval, identification and disclosure duties ([S24], [S25]). Fines run from AED 10,000 to 150,000 for companies ([S23]). Whether the rules cover business-to-business calls is not verified, so v1.0 applies them to every call (conflict K3).
- Source: [S23]; [S24]; [S25]; [S26]; [S3] A2, A4
- Check: deterministic (C36_call_rules)
- Example: A dealer owner did not answer at 10:05 Monday → the next attempt is Tuesday or later, and at most two that week; his number is on the DNCR → no calls at all.
- Default or locked: locked

### CS-037 · No WhatsApp calls in the UAE
- Rule: Never plan a WhatsApp voice or video call for a UAE recipient; when a call is wanted, plan a phone call (under CS-036) or a meeting link.
- Why: The Operator's rule, based on the UAE regulator's VoIP position ([S4] CO-050); the ITA notes voice and video calls on some apps are restricted ([S20]).
- Source: [S4] CO-050; [S20]
- Check: deterministic (C37_no_wa_call)
- Example: "Call him on WhatsApp after the report" → replaced by a booking link.
- Default or locked: default

### CS-038 · Platform terms: LinkedIn accounts within CO-057's budget
- Rule: The plan uses LinkedIn accounts only as CO-057 v1.2 allows: one real Sales Navigator account sends and reads inside one daily budget; full-profile reads only for approved targets who will be messaged, at most 50 a day; no bulk pulls or exports. InMail only for Priority 1 people where a connection request isn't suitable, within the credit balance (CO-056). LinkedIn automation runs only with the owner switch on and within the Operator's limits.
- Why: LinkedIn's terms ban scraping and automation ([S29] §8.2); the owner accepted the automation risk (B2, D1, [S3]) and on 9 Nov 2026 decided the one account both sends and reads within one budget ([S4] CO-057 v1.2).
- Source: [S29]; [S3] B2, D1; [S4] CO-056, CO-057 v1.2
- Check: deterministic (C38_sender_use)
- Example: A plan step "find more decision makers via Ali's LinkedIn search" → removed; Buyer Mapper's job, via its own approved tools.
- Default or locked: locked

### CS-039 · Explain the plan and log the decision
- Rule: Every plan carries the schema fields, a reason per segment with evidence ids, the owner switches read, the forecast arithmetic and the `must_not` list; the decision is logged with inputs, options considered, choice and confidence.
- Why: Decision log ([S2] §3a); the Analyst traces every number to a log entry ([S1] §12 acceptance rule).
- Source: [S2] §3a; [S1] §12
- Check: deterministic (C39_plan_complete)
- Example: `reasons: [{rule_id: CS-008, text: "WhatsApp primary: 82% public business numbers; proxy run: 115/115 answer on WhatsApp"}]`.
- Default or locked: locked

---

## Pre-handover checklist (code runs these in order; any failure → fix or escalate)
1. Brief limits and owner switches applied (CS-001, CS-002).
2. Every channel and touch names its detail; only verified details become sends (CS-003, CS-004).
3. Two channels per wave 1 person or a flag (CS-014).
4. Channel caps, one owner per company, company-wide pause, DNC across channels, allowed hours (CS-018 to CS-022).
5. Volumes ≤ the Operator's healthy capacity and platform limits (CS-023).
6. Calling only with the pack and its rules; forms and tenders under their rules (CS-011 to CS-013, CS-036).
7. Forecast arithmetic shown with sources; unverified costs labelled; judgeable count stated (CS-025 to CS-028).
8. One-variable test split with ≥30 per arm and its detectable effect (CS-029, CS-030).
9. Re-plan triggers set: 200 sends per channel and health events (CS-031, CS-034).

## Conflicts and open points for the owner

| # | Topic | Source says | SOP / project says | What v1.0 does | Decision needed |
|---|---|---|---|---|---|
| K1 | Re-plan after 200 sends | At 200 sends a 5% reply rate has a 95% interval of 2.7%–9.0% ([S22]); cost per meeting cannot be judged until ~62 meetings | "Redone after the first 200 sends on each channel" | Keeps 200 as the checkpoint, but re-plans only when the interval excludes the forecast range (CS-032) | Confirm the interval rule as the reading of "redone" |
| K2 | KPI ±25% on a first campaign | ~62 meetings per channel needed for a 95% statement ([S22]) | ±25% forecast vs actual | Reports `inconclusive` / `insufficient_data` instead of pass or fail until then (CS-033) | Accept that the first campaign will not settle the KPI |
| K3 | Calling and Resolution 56/2024 scope | Official summary covers calls to "consumers"; B2B scope not stated ([S23]); one law-firm note says the rules also cover marketing texts and social media messages ([S25], secondary) | Calling "later"; WhatsApp cold first touch accepted by owner (B1) | Calling disabled until a pack exists; all rules applied to B2B calls; flags the possible reach into WhatsApp messages | Legal review of Resolution 56/57 scope (B2B; messaging apps) before calling, and before scaling cold WhatsApp |
| K4 | WhatsApp forecast | No credible B2B cold WhatsApp reply data; vendor penetration claims (85–90%) not traceable ([S19]) | WhatsApp first in the UAE | Base reply = the Copywriter's 15% target, labelled as a target, low 10% (the Operator's throttle line) | Accept wide WhatsApp priors until 200 sends exist |
| K5 | Two channels per person | 33 DubiCars signers were not on LinkedIn ([S1] worked example) | At least two channels per person | Single-channel people are planned and flagged, never padded (CS-014) | Confirm |
| K6 | Human cost in cost per meeting | Tool cost per send is cents ([S4], [S27]); human time dominates | KPI "cost per booked meeting" | Includes human hours at an owner-set rate; leaves it out with a note if no rate is set | Set the hourly rate(s) to use |
| K7 | Weekly Friday review | — | SOP §12 "every Friday" vs decision #12 (results-triggered) | Follows #12 (count and health triggers) | None (noted) |
