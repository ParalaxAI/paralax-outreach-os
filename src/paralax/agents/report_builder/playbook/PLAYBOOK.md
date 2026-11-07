# Report Builder · Playbook v1.0

**Job ([S1]).** Turn the research into the campaign report: one **industry view** of the measured moment, and **one page per company** showing where it ranks. That page is "jab 2", sent only because the prospect asked. Acceptance for Agent 9: every P1/P2 company has a **rank** and **one headline fact in a single sentence** before its first message.

**How to read this file.**
- Each rule has an id (`RB-nnn`).
- **locked** rules come from guardrails or the SOP's standards and can never be changed by an agent.
- **default** rules change only through a Gate 4 decision ([S2] §3a).
- `Check`: `deterministic` is a code check; `judge` is an LLM judge; `ab_test` is proven by reply and meeting rates.
- Numeric defaults live in `../defaults.yaml`.

**Inputs.** Findings from Agent 4 (schema: `../proxy_researcher/README.md`), scores and priority from Agent 2, and the brief's offer allow-list.

---

## A. Data integrity

### RB-001 · Build only from stored findings
- Rule: Use only these inputs:
  - Agent 4 findings with `kind`, evidence and `captured_at_utc`
  - Agent 2 scores
  - the brief's offer allow-list
  Never browse, guess or pull a number from memory or the web for a company page.
- Why: "No figure appears that the research did not measure" ([S1]). Every prospect claim must trace to a stored finding ([S2] guardrail 4; [S3] Gate 3).
- Source: [S1] Standards; [S2] §3 guardrail 4; [S3] §4 Gate 3
- Check: deterministic
- Example: The page needs "cars listed" → use the stored finding `listings_count: 395`, never a figure read off the website today.
- Default or locked: locked

### RB-002 · Every number on the page is traceable or labelled
- Rule: Each number in the page JSON carries exactly one origin:
  - `finding_id`: measured
  - `derived_from: [finding_ids]`: median, rank, count
  - `allow_list_id`: our own offer numbers
  - `estimate_id`: a labelled estimate (RB-018)
  - `context_source`: a cited study, shown as context only (RB-019)
  Unlabelled numbers fail the build.
- Why: This is the Gate 3 contract downstream: the Copywriter can only quote what traces ([S3] §4). It enforces the SOP's no-unmeasured-figure rule ([S1]).
- Source: [S1]; [S2] guardrail 4; [S3] §4 Gate 3
- Check: deterministic
- Example: "126 minutes" → `derived_from: [f_d001 … f_d115]`; "under 2 minutes" → `allow_list_id: offer_reply_seconds`.
- Default or locked: locked

### RB-003 · Rank only within a comparable set
- Rule: A company's rank set contains only findings with:
  - the same `metric`, `script_id` and version, primary `archetype_id`, `channel` and time band
  - `comparable: true`
  - for review metrics, `rankable: true`
  State n as the size of that set, not of the campaign list.
- Why: Rankings are fair only under the same stimulus and timing ([S4] PR-006/007). Small or mismatched units produce spurious league-table positions ([S5], [S6]).
- Source: [S4] PR-006, PR-007, PR-035; [S5]; [S6]
- Check: deterministic
- Example: 115 dealers enquired, 3 re-run later with script v2 → rank set n = 112 until the re-runs are on v1.
- Default or locked: locked

### RB-004 · No measured result, no page
- Rule:
  - If a P1/P2 company has no comparable measured finding on the primary metric, do not build its page and do not fill in a value from the industry median.
  - Return it to Agent 4 with the reason, and mark the report KPI as unmet.
- Why: The acceptance rule needs a rank and a measured fact ([S1]). A placeholder would be an unmeasured figure.
- Source: [S1] Acceptance rule · Agent 9; KPI
- Check: deterministic
- Example: Dealer d044's finding is `comparable: false` (wrong time band) → `report_status: blocked, returned_to: agent_4`.
- Default or locked: locked

## B. The industry view

### RB-005 · Industry view: median, spread, shares, n, date
- Rule: The industry view states:
  - n measured, and n replied
  - the **median**
  - the interquartile range (25th–75th percentile)
  - the fastest and slowest values
  - the share over each threshold in `defaults.yaml › industry_view.thresholds` (e.g. ≥ 1 hour, ≥ 8 hours)
  - the count of non-replies
  - secondary-archetype findings (e.g. "3 of 115 could not handle an Arabic-speaking buyer")
  - the data date
  Use the median, never the mean.
- Why: The SOP asks for how the market performs and the spread from best to worst, and gives the format: median 126 minutes; 58% ≥ 1 hour; 30% ≥ 8 hours; 3 couldn't handle Arabic ([S1]). Latencies are skewed and include censored non-replies, so a mean is undefined or misleading ([S4] PR-022).
- Source: [S1] Hands over, DubiCars example; [S4] PR-022
- Check: deterministic
- Example: "Across 115 UAE dealers (data 2–6 Nov 2026), the median first human reply took 126 working minutes; 58% took an hour or more."
- Default or locked: locked

### RB-006 · Never name other companies; peers are anonymous
- Rule:
  - On a company page, other companies appear only as anonymous positions ("the fastest dealer", "the top 3", "peer 1–12" on the chart).
  - The industry view shown to prospects names no company.
  - A named league table exists only internally.
- Why: Gate 6 forbids naming any other campaign company in a message ([S3] §4). The report is sent as jab 2, and naming peers would expose them and turn the page into a gotcha.
- Source: [S3] §4 Gate 6; [S1] "never as a gotcha"; [S18]
- Check: deterministic
- Example: Bad: "Unlike Al Noor Motors, who replied in 4 minutes…". Good: "The fastest dealer replied in 4 minutes."
- Default or locked: locked

### RB-007 · Handle non-replies honestly in medians and ranks
- Rule:
  - Treat censored values (`censored: true`) as slower than every replied value.
  - They tie with each other, and the median is computed with them included.
  - If the median position falls on a censored value, write the median as "more than <window>" (e.g. "> 60 working hours").
  - Never drop non-repliers to improve the industry figure.
- Why: Dropping non-repliers biases the market toward looking fast ([S4] PR-022). The median stays defined under right-censoring when fewer than half are censored.
- Source: [S4] PR-022; [S1]
- Check: deterministic
- Example: 10 brokers, 6 with no reply in 5 working days → "median: more than 50 working hours".
- Default or locked: locked

### RB-008 · "What the top performers do differently" uses only observed behaviours
- Rule:
  - Define the top group:
    - n ≥ 30: the top 10%, rounded up
    - 10 ≤ n < 30: the top 3
    - n < 10: no group; skip the section
  - Compare the group against the rest only on behaviours recorded in findings (e.g. `price_in_first_reply`, `reply_handler`, `whatsapp_click_to_chat`, `arabic_language_handled`), as "x of y top vs x of y rest".
  - Report a behaviour only if it differs by at least the default margin (20 points).
  - Never infer a cause or add unobserved practices.
- Why: The SOP asks what the top 10% do differently ([S1]). Positive deviance starts from what top performers demonstrably do ([S10]). Counts out of a total are understood best ([S11]).
- Source: [S1]; [S10]; [S11]
- Check: deterministic
- Example: "All 12 of the fastest 10% sent the price in their first reply; 41 of the other 103 did."
- Default or locked: default

## C. Rank and precision

### RB-009 · Competition ranking with a declared direction
- Rule:
  - Rank with standard competition ranking (1, 2, 2, 4), using the metric's direction from `defaults.yaml › metric_direction` (lower is better for latency and days to the first slot; higher is better for response rates).
  - Censored values share the last rank.
  - Ties are written "joint".
- Why: A deterministic, explainable rank that the prospect can check against the chart.
- Source: [S1] "their result, rank"; RB-007
- Check: deterministic
- Example: Values 4, 9, 9, 15 → ranks 1, joint 2, joint 2, 4.
- Default or locked: locked

### RB-010 · Rank display depends on n
- Rule:
  - **n ≥ 10**: show "rank r of n" plus a quartile band ("slowest quarter").
  - **5 ≤ n ≤ 9**: show no ordinal; show "x of the other (n − 1) peers replied faster".
  - **n < 5**: show no rank at all; return the company to Agent 4 for more peers.
  Always show n.
- Why: Ranks from single measurements carry wide uncertainty, and exact ordinals overstate precision ([S5], [S6]). The SOP still requires a rank ([S1]), so a band or count is the honest form for small sets.
- Source: [S5]; [S6]; [S1] Acceptance rule
- Check: deterministic
- Example: n = 7 → "4 of the other 6 dealers replied faster."
- Default or locked: default

### RB-011 · Percentiles only from n ≥ 20, as whole numbers
- Rule:
  - Show a percentile only when n ≥ 20, as "faster than X% of peers".
  - X = floor(100 × peers strictly worse ÷ (n − 1)), with no decimals.
  - Below n = 20, show no percentile.
- Why: Decimals or percentiles from tiny sets imply precision the data lack ([S5]). Integers keep the claim checkable.
- Source: [S5]; [S11]
- Check: deterministic
- Example: Rank 5 of 20, 15 peers strictly slower → "faster than 78% of peers" (15 ÷ 19 = 78.9 → 78).
- Default or locked: default

### RB-012 · Round to the precision measured
- Rule:
  - **Latency**:
    - under 1 minute → "within a minute"
    - 1–179 minutes → whole minutes
    - 180 minutes or more → hours with one decimal, dropping ".0"
  - **Percentages**: whole numbers.
  - **Days**: whole numbers.
  - Never show more precision than the finding's `precision`.
  - Always name the clock ("working hours, 09:00–21:00 Dubai time").
- Why: WhatsApp Web timestamps are minute-level and review replies day-level ([S4] PR-024). The SOP itself writes "126 minutes" and "12.5 hours" ([S1]).
- Source: [S1] DubiCars example; [S4] PR-023, PR-024
- Check: deterministic
- Example: 750 → "12.5 working hours"; 126 → "126 working minutes"; 0.3 → "within a minute".
- Default or locked: default

### RB-013 · Review-metric comparisons respect sample size
- Rule:
  - Rank companies on review metrics (response rate, theme share) only if each has n ≥ 20 reviews in the window.
  - Show n next to every rate.
  - Where peers' n differ by more than 3×, mark the comparison "indicative" and prefer a funnel-style view (rate vs n) over a league table.
- Why: Raw percentages from different sample sizes produce spurious league tables. Funnel plots show precision instead ([S6]). This mirrors the source rule [S4] PR-035. Never promise that answering more reviews raises their rating: the evidence is mixed and comes from hotels ([S17]).
- Source: [S6]; [S4] PR-035; [S17]
- Check: deterministic
- Example: A clinic with 8 reviews → "3 of 8 reviews answered", not ranked.
- Default or locked: default

## D. The one-page company report

### RB-014 · Data date and n on every page and chart
- Rule: Every page shows:
  - "Data as of <date>"
  - the enquiry date and time in Dubai time
  - "n = <peers>"
  - the page version
  Every chart subtitle names the data, the place and the period.
- Why: The report is a living document with the data date on every page ([S1]). Charts need a subtitle giving the data, geography and period ([S14]).
- Source: [S1] Standards; [S14]
- Check: deterministic
- Example: Footer: "Data as of 6 Nov 2026 · enquiry sent Mon 2 Nov, 14:00 Dubai time · 115 UAE dealers · v3".
- Default or locked: locked

### RB-015 · Fixed page structure, in this order
- Rule: Each company page has these sections, in order:
  1. Headline (RB-016)
  2. Your result (the measured value, the clock, what happened, with evidence thumbnails)
  3. Where you rank (RB-009 to RB-011, plus the chart in RB-024)
  4. Evidence (timestamps, redacted screenshot, source)
  5. What the gap costs, in your terms (RB-018 to RB-020, labelled **Estimate**)
  6. How the best peers compare (RB-008, anonymous)
  7. How we measured (RB-023)
  It fits one printed A4 page or one phone screen-scroll of no more than 3 screens.
- Why: The SOP lists exactly these elements ([S1]). Putting the answer first and the method last follows "start with the message" ([S14]).
- Source: [S1] Hands over; [S14]
- Check: deterministic
- Example: A page missing section 6 → build fails, `missing_sections: [best_peers]`.
- Default or locked: default

### RB-016 · The headline is one factual sentence
- Rule: The headline:
  - is **one sentence** of at most 30 words
  - names the company and states its measured value with unit and clock
  - states the comparison with the peer median and n
  - uses no evaluative adjectives (`defaults.yaml › tone.banned_words`)
  - frames the value as our enquiry, not the company's habit
- Why: Agent 9 accepts only "one headline fact in a single sentence" ([S1]). Scoping it to our enquiry keeps n = 1 honest ([S4] PR-015).
- Source: [S1] Acceptance rule · Agent 9; [S4] PR-015
- Check: deterministic
- Example: "Our buyer enquiry to Falcons GT got its first human reply after 12.5 working hours; the median across 115 UAE dealers was 126 minutes."
- Default or locked: locked

### RB-017 · Choose the headline fact by gap and relevance to the offer
- Rule:
  - Pick the headline finding in this order:
    1. the primary metric of the moment the offer improves
    2. the secondary finding with the largest gap to the peer median, in the comparable set
    3. a review or website finding
  - If the company is in the top quarter on the primary metric, the headline states that strength.
- Why: The curiosity gap only converts if the fact is about the problem the offer solves ([S1] Copywriter; [S4] PR-001). Recognising strong performers avoids the boomerang effect seen with descriptive-only comparisons ([S8]).
- Source: [S1]; [S4] PR-001; [S8]
- Check: judge
- Example: A dealer ranked 3 of 115 → "Our buyer enquiry to X got a human reply in 4 minutes, faster than 98% of 115 UAE dealers."
- Default or locked: default

### RB-018 · The cost of the gap is a labelled scenario estimate
- Rule: The cost section:
  - starts with **"Estimate:"**
  - shows the formula
  - lists each input with its origin: a measured finding, the company's own published number, or an assumption with its range
  - gives a **range** (low–high), not a point
  - states what would change it ("send us your monthly enquiry count and we'll replace the assumption")
  It never presents an estimate inside the headline or in measured-style wording.
- Why: Unmeasured figures must be labelled as estimates ([S1] proposal rule; [S2] guardrail 4). Uncertainty is best given as ranges with stated assumptions ([S12]). No validated "revenue per minute of delay" model exists for these industries (SOURCES, could-not-verify).
- Source: [S1]; [S2] guardrail 4; [S12]
- Check: deterministic
- Example: "Estimate: 395 cars listed (measured) × 1–2 buyer enquiries per car per month (assumption) = about 395–790 enquiries a month going through the same reply process."
- Default or locked: locked

### RB-019 · Research multipliers are context, never their result
- Rule:
  - Studies such as the HBR 2011 audit (7×, 60×) or the MIT/InsideSales study (100×, 21×) may appear only in the cost section, as a sentence starting "Context:".
  - That sentence names the study, its country and its channel, and says it is not a measurement of this company.
  - Never write "you are 21× less likely…" or apply a multiplier to their numbers.
- Why: Those figures come from US web leads and outbound calls ([S15], [S16]). Applying them to a UAE WhatsApp enquiry would be an unmeasured figure dressed as theirs.
- Source: [S15]; [S16]; [S1] "No figure appears that the research did not measure"
- Check: deterministic
- Example: "Context: a 2011 HBR audit of 2,241 US firms found leads answered within an hour were far more likely to be qualified; that study did not measure your company."
- Default or locked: locked

### RB-020 · Express the cost in the reader's own terms, by role
- Rule: Use the role from the person card (Agent 8):
  - **owner or GM**: buyers or enquiries handled, and revenue only if their own price data were measured
  - **sales or operations manager**: the team's result against peers and the process step
  - **finance role**: hours and rework
  If no defensible input exists for the role's unit, omit the cost line and write "We haven't estimated the cost: we'd need your enquiry volume".
- Why: The SOP frames the owner's message around lost revenue and the sales manager's around the team being measured against peers ([S1]). Cost in their own terms is the SOP's wording.
- Source: [S1] Buyer Mapper example; [S1] Report Builder Hands over
- Check: judge
- Example: The same Falcons GT finding → the owner's version ends with the enquiries estimate; the sales manager's leads with "your team's first reply vs 115 dealers".
- Default or locked: default

## E. Tone, people and method

### RB-021 · Peer comparison, never a gotcha
- Rule:
  - Write in neutral, factual, task-focused language: describe what happened to the enquiry, and present the gap as a fixable process.
  - No sarcasm, shaming words, exclamation marks, red "FAIL" labels or rhetorical questions.
  - No word from `tone.banned_words`.
- Why: Feedback that moves attention from the task to the self reduces performance in more than a third of cases ([S7]). The SOP forbids gotcha ranks ([S1]).
- Source: [S1] Standards; [S7]
- Check: judge
- Example: Bad: "Shockingly slow: you left a buyer waiting all night!". Good: "The enquiry arrived at 14:00 and the first human reply came the next day at 14:30."
- Default or locked: locked

### RB-022 · Lead with a measured strength when one exists
- Rule:
  - If any measured finding puts the company in the top half (e.g. handled the Arabic-speaking buyer, has click-to-chat, answered both questions), state it in section 2, before the gap.
  - Top-quarter companies get a page that recognises the strength and shows what keeps the best ahead.
- Why: Approval for good performance prevents the boomerang effect of descriptive comparisons ([S8]). Peer comparison moves behaviour most where the gap is largest ([S9]), so for strong performers its job is to reinforce.
- Source: [S8]; [S9]
- Check: judge
- Example: "Your team answered both of our questions and replied in Arabic, which 3 of 115 dealers could not."
- Default or locked: default

### RB-023 · Company-level only; no staff identified
- Rule:
  - Never name, picture or describe an individual employee.
  - Use only redacted evidence (`redacted: [staff_names]`).
  - Attribute results to the company and the process ("the first reply"), never to a person.
- Why: Findings must not be used to disadvantage individuals, and studies of organisations not told they are being shopped must not identify employees ([S18]). Agent 4 redacts at the source ([S4] PR-032).
- Source: [S18]; [S4] PR-032
- Check: deterministic
- Example: Bad: "Sam took 12.5 hours." Good: "The first human reply came after 12.5 working hours."
- Default or locked: locked

### RB-024 · One chart: a dot strip on a common scale
- Rule:
  - Show the distribution as one horizontal dot strip (or sorted bar chart) on a common axis.
  - Each peer is a dot; the company is highlighted and labelled directly; the median is a line.
  - The title states the message, and the subtitle gives the data, place, period and n.
  - Bars start at zero and the axis is never broken.
  - No 3D, no pie, and colour is not the only cue.
  - Include alt text.
- Why: Position on a common scale is the most accurately read encoding ([S13]). Government guidance gives the title, labelling, axis and accessibility rules ([S14]).
- Source: [S13]; [S14]
- Check: deterministic
- Example: Title "Falcons GT's reply came after most dealers'"; subtitle "First human reply, working hours, 115 UAE dealers, 2–6 Nov 2026".
- Default or locked: default

### RB-025 · "How we measured" in two lines, described accurately
- Rule: Say what was done:
  - "We sent one WhatsApp enquiry as a buyer…"
  - the date and time
  - the script type
  - the clock used
  - that the same enquiry went to every peer
  Do not call it "market research" or a "research study", and do not claim it is typical of every enquiry.
- Why: ESOMAR reserves "mystery shopping research" for studies not used to approach the subjects ([S18]). One enquiry is n = 1 ([S4] PR-015). The SOP itself says "We enquired as buyers" ([S1]).
- Source: [S18]; [S4] PR-015, PR-033; [S1] jab 1 wording
- Check: judge
- Example: "We messaged as a cash buyer on the WhatsApp button of one of your DubiCars listings on Mon 2 Nov at 14:00, the same message every dealer received; times count 09:00–21:00 Dubai time."
- Default or locked: locked

## F. Living document and handover

### RB-026 · A living document with history
- Rule:
  - When a new comparable finding arrives for any peer, recompute the industry view and every rank, bump the page version, and update "data as of".
  - Keep each previous version, with a one-line change note.
  - Never overwrite or delete history.
- Why: The report is a living document ([S1]). Never delete history ([S2] §10 "Data reset").
- Source: [S1] Standards; [S2] §10
- Check: deterministic
- Example: (illustrative) A re-run of 3 dealers → all pages move to v2; dealer X's rank changes from 98 to 99 of 115, and the note says "3 re-runs added on 9 Nov".
- Default or locked: locked

### RB-027 · Minimum n for an industry view
- Rule:
  - Publish an industry view to prospects only when n ≥ 10 comparable companies.
  - With 5–9, label it "Early read (n = …)": show the median and range, but no percentiles or top-group section.
  - With fewer than 5, show no industry view.
- Why: Spread and top-group statements need enough peers to mean anything ([S5], [S10]). This aligns with RB-008 and RB-010.
- Source: [S5]; [S10]
- Check: deterministic
- Example: 6 jewellery brands enquired → "Early read (n = 6): median first reply 9 working hours."
- Default or locked: default

### RB-028 · Self-check before handover to the Copywriter
- Rule: Before handing over, check every P1/P2 page has:
  - a headline that passes RB-016
  - a rank display that passes RB-010
  - all numbers traced (RB-002)
  - a data date (RB-014)
  - no peer names (RB-006)
  - no staff names (RB-023)
  - every estimate labelled (RB-018)
  Pages that fail are listed with reasons; the campaign's report KPI is the passing share.
- Why: The KPI is the share of P1/P2 companies with a finished page before their first message ([S1]). Gate 3 will block untraceable claims later anyway ([S3]).
- Source: [S1] KPI; [S3] §4 Gate 3
- Check: deterministic
- Example: 48 P1/P2 pages, 47 pass, 1 fails RB-014 → KPI 98%, the one failure is fixed before its first message.
- Default or locked: locked
