# Qualifier (Agent 2): playbook v1.0

**Job ([S1]).** Score every company on whether it is worth reaching and likely to buy, with evidence for each score.

**Receives.** The company list from Agent 1.

**Hands over.** Each company with three scores (size, hard intent, soft intent) and a priority.

**Acceptance rule (Agents 3 and 4).** Every score has a source link or a note on how it was judged.

**KPI.** Qualification precision: the positive-reply rate of P1 against P3, with a starting target of 2× or better. "If Priority 1 doesn't convert at least twice as often, the scoring is wrong."

**How to read this file**
- The block format, `Check` values and `locked`/`default` follow the Market Mapper playbook.
  - `locked`: a guardrail. It cannot be changed or proposed.
  - `default`: it changes only through a Gate 4 decision proposal ([S2 §3a]).
- Numbers live in `../defaults.yaml`. Sources are in `SOURCES.md`.

**The scales (all three scores, 0–3)**

| Score | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| **Size** | no size evidence | evidence below the industry's "big" threshold | meets one big threshold | meets a "very big" threshold, or two independent big thresholds |
| **Hard intent** | none, or not attributable | stale or weak hard signal (does **not** count as hard) | adjacent-role post, recent hire in the function, a competitor's tool, or ≥3 recent complaints about the exact problem | a fresh job post for the exact role the offer replaces, or a live tender for the offer |
| **Soft intent** | nothing company-specific (industry-level reasoning alone scores 0) | a weak company-specific sign only (a trigger such as a new branch, QL-019, or one ambiguous mention); does **not** count as soft | one company-specific sign: the problem is visible **or** the model depends on what it hurts | both, with company-specific evidence |

**Thresholds used for priority:** big = size ≥ 2, hard = hard intent ≥ 2, soft = soft intent ≥ 2.

---

## A. ICP and inputs

### QL-001 · Write the campaign ICP before scoring anything
- Rule: From the brief and the Market Mapper's industry reasons, write a company-level ICP per industry. It covers:
  - the geography
  - which operating status counts
  - the size evidence that matters for this offer, with its thresholds
  - the role(s) the offer replaces
  - how the problem would show publicly
  - disqualifiers

  Save it as the industry's signal map (QL-027).
- Why: An ICP is a company-level filter (firmographics plus how urgent the pain is). Writing it first fixes what evidence counts before any company is seen, which prevents scoring by impression.
- Source: [S4], [S5], [S1 three-score table]
- Check: judge
- Example: Used-car dealers / speed-to-lead offer. Size = marketplace listings and branches. Replaced role = enquiry or sales coordinator. Visible problem = reviews about unanswered enquiries.
- Default or locked: default

### QL-002 · Score the company, not people
- Rule: Score company-level evidence only. Titles and people are recorded as evidence *only* when they show a hire or an opening in the function (QL-017). Mapping buyers is Agent 3's job.
- Why: The ICP is about the account and personas are about people. Mixing them double-counts the same signal and leaks personal data into scoring.
- Source: [S4], [S1 Buyer Mapper job]
- Check: deterministic
- Example: "Owner is active on LinkedIn" → not a score input.
- Default or locked: default

### QL-003 · Exclude before scoring, with a reason
- Rule: Before scoring, mark these as `excluded` (not P3), with a reason:
  - permanently closed companies
  - companies outside the brief's geography
  - companies on the do-not-target list
  - existing clients
  - companies whose only contacts failed Agent 1's rules (send these back to Agent 1)
- Why: Excluded companies must never reach outreach, and must not dilute the P3 baseline the KPI compares against.
- Source: [S1 Direction brief "Limits"], [S3 Gate 2]
- Check: deterministic
- Example: "Falcons GT" is on the do-not-target list → `excluded: do_not_target`.
- Default or locked: locked

## B. Evidence (the "score without evidence counts as zero" standard)

### QL-004 · Evidence or zero
- Rule: Every score above 0 cites at least one evidence id. Each evidence item has a `source_url`, or, for a judged score, a `how_judged` note that names the inputs and their URLs. A score with no evidence is set to **0**, whatever the agent believes.
- Why: This is the SOP standard and Agents 3 and 4's acceptance rule. Unsourced scores are guesses, and they would corrupt the P1/P3 KPI.
- Source: [S1 Qualifier standards; acceptance rule], [S2 guardrail 4], [S3 Gate 3]
- Check: deterministic
- Example: The LLM says "probably hiring soon" with no URL → hard intent 0.
- Default or locked: locked

### QL-005 · One evidence schema for every signal
- Rule: Store each signal as a Finding:
  - `id`
  - `signal_type`
  - `source_url`
  - `observed_at` (UTC, when we saw it)
  - `published_at` (when the source dated it, if known)
  - `excerpt` (15 words or fewer, or a paraphrase)
  - `language`
  - `match_key` (how it was tied to the company)
  - `kind`: `public_fact`, `measured` or `estimate`
- Why: Gate 3 checks findings for source, timestamp and staleness, and the Report Builder and Copywriter reuse the same findings.
- Source: [S3 Gate 3; Finding model]
- Check: deterministic
- Example: `{id: E1, signal_type: job_post, source_url: https://www.bayt.com/…, published_at: 2026-10-30, observed_at: 2026-11-08T07:10Z, excerpt: "sales coordinator to respond to online enquiries", match_key: "employer=Dune Line Motors; domain match"}`.
- Default or locked: locked

### QL-006 · Evidence must be about this company
- Rule: Count a signal only if it is tied to the company by an own-domain, phone, exact brand name plus location, or the employer page. A recruiter's post that does not name the client counts for nobody. A generic name ("Al Noor") needs a second signal.
- Why: Misattributed evidence puts the wrong company in P1 and puts a false fact in a first message.
- Source: [S1 Buyer Mapper "Generic company names need a second signal"], [S3 Gate 5 target verification]
- Check: deterministic
- Example: "Our client, a leading Dubai dealership, seeks a lead coordinator" (from an agency) → not attributed → hard intent unchanged.
- Default or locked: locked

### QL-007 · Hard-intent evidence must be fresh
- Rule:
  - A job post counts for hard intent 3 (exact role) or 2 (adjacent role) only if it is live, or was published within `freshness.job_post_fresh_days` (30).
  - A post from 31 to 90 days ago is **stale**: score 1, which is not hard.
  - A post older than 90 days is ignored.
  - A new hire counts within 90 days, and complaints within the last 90 days.
- Why: Hard intent asks whether they are trying to fix this **right now**. LinkedIn free posts close automatically after 30 days, so an older post means the role was probably filled or dropped.
- Source: [S1 Hard intent "right now"], [S11]
- Check: deterministic
- Example: A clinic's receptionist post from 2026-08-20 (80 days before 2026-11-08) → hard intent 1, flagged `stale_hard_signal`.
- Default or locked: default (the windows); locked (stale evidence never makes a company "hard")

### QL-008 · One posting is one piece of evidence
- Rule: Deduplicate job posts across LinkedIn, Indeed and Bayt (same employer, same normalised title, published within 14 days of each other). Keep all URLs on one evidence item and count it once.
- Why: Cross-posting is common. Counting it three times inflates intent and breaks unit-weighted scoring.
- Source: [S8 (unit weights assume distinct predictors)], [S1 Tools]
- Check: deterministic
- Example: The same "Lead Response Executive" post on LinkedIn and Bayt → one evidence item `E2` with 2 URLs.
- Default or locked: default

### QL-009 · Research is read-only, public and human-paced
- Rule: Read job boards, review sites, tender portals and company sites publicly, at `pacing` limits. Never apply to jobs, message recruiters, log in through sender accounts, or post enquiries. Only reviews obtained through approved, ToS-compatible adapters are used.
- Why: This is a guardrail: research is read-only and human-paced, using public information only. Google's policies forbid scraping Google Maps reviews.
- Source: [S2 guardrail 8], [S1 Buyer Mapper standard], [S12]
- Check: deterministic
- Example: Bayt search results are read without an account. Google reviews come from the Places Place Details API (up to 5) or an approved adapter.
- Default or locked: locked

## C. Size score

### QL-010 · Score size from the SOP's size evidence against industry thresholds
- Rule: Score size 0–3 from headcount, branches, listings, ad spend or revenue estimates, using `size_thresholds.<industry>` in `defaults.yaml`. Size is 3 when a "very big" threshold is met, or two independent big thresholds are met.
- Why: Size answers "is a win worth it?". Fixed, written thresholds keep the score mechanical, and mechanical prediction beats unaided judgement on average.
- Source: [S1 Size row], [S9]
- Check: deterministic
- Example: A dealer with 395 listed cars (threshold: big 100, very big 300) → size 3.
- Default or locked: default (thresholds); locked (only the SOP size evidence types count)

### QL-011 · Prefer the size signal that scales with the value of our offer
- Rule: When signals disagree, rank the one that grows with the problem's cost first. For speed-to-lead, that is listings and enquiry volume. For bookings, branches and practitioners. For accounting, stores and stock value. Record why it was chosen.
- Why: "Is a win worth it?" depends on how much of the problem they have, not on general bigness.
- Source: [S1 Size "Is a win worth it?"], [S5 operating variables]
- Check: judge
- Example: A jeweller with 2 stores but 60 staff in a wholesale arm → stores are what matter for retail bookkeeping. Note it.
- Default or locked: default

### QL-012 · Review count alone cannot make a company "big"
- Rule: Places `userRatingCount` or review volume may set size to at most 1 when it is the only size evidence. It counts toward 2 or 3 only alongside a direct size signal.
- Why: Review volume reflects footfall, age and how hard a company pushes for reviews, as much as scale. Letting it decide size favours consumer-facing brands with large online footprints.
- Source: [S1 Size evidence list (reviews are not listed)], this playbook's bias rules (QL-029, QL-030)
- Check: deterministic
- Example: A clinic with 1,800 reviews and no branch or doctor count → size 1, flagged `size_from_proxy_only`.
- Default or locked: default

### QL-013 · Unknown size counts as small, and is flagged
- Rule: With no size evidence, size = 0. It is treated as small for priority and flagged `size_unknown` so that Agents 3 and 4 can fill it in later. Never guess big.
- Why: Evidence-or-zero applies to size too. The flag keeps the gap visible instead of hiding it.
- Source: [S1 standards]
- Check: deterministic
- Example: A new broker with a website but no listings found → size 0, `size_unknown`.
- Default or locked: locked

### QL-014 · Groups and franchises are sized at the buying unit
- Rule: For a group row (MM-026), score size on the whole group (branches and total listings), and record `buying_unit` (for example, the national used-car desk).
- Why: At franchise groups the signer is the national used-car manager, who buys for all branches.
- Source: [S1 Buyer Mapper example], Market Mapper MM-026
- Check: deterministic (group sized on branches) + judge (`buying_unit` is sensible)
- Example: AutoNova, 4 branches, 520 listings in total → size 3, `buying_unit: group used-car operations`.
- Default or locked: default

## D. Hard intent score

### QL-015 · Hard 3: a fresh post for the exact role the offer replaces, or a live tender for it
- Rule: Score 3 when a fresh job post (QL-007) is for the role the offer replaces, or when a live tender or RFP asks for the offer. The role match is judged on the **duties** in `roles.<offer_type>.replaced_duties`, in English or Arabic.
- Why: The company is paying a salary, or running a procurement, to fix the very problem our offer fixes. That is the SOP's own example of hard intent. Firm-level vacancy data does reveal what firms are investing in now.
- Source: [S1 Hard intent; dealer example], [S10]
- Check: deterministic (fresh, attributable) + judge (the duties match)
- Example: "Sales coordinator to respond to online enquiries and WhatsApp leads" (Bayt, 9 days old) → hard 3.
- Default or locked: locked (the meaning of 3); default (the duty lists)

### QL-016 · Match on duties, not job titles
- Rule: A title alone ("Sales Executive", "Real Estate Agent", "Accountant") is not an exact match. Read the duties.
  - Duties overlapping the offer's replaced duties at or above `roles.exact_min_overlap` → exact (3).
  - Partial overlap → adjacent (2).
  - Core revenue or professional roles the offer does not replace (agents, doctors, salespeople who close) → 0.
- Why: Titles vary by company and language. Duties show whether the salary is for the problem we fix.
- Source: [S1 "job posts for the role our offer replaces"], [S1 Buyer Mapper "Titles decide the role" (a principle, applied here to duties)]
- Check: judge
- Example: "Real Estate Agent: commission-based, list and sell properties" → hard 0 for an enquiry-response offer.
- Default or locked: default

### QL-017 · Hard 2: adjacent role, a recent hire in the function, a competitor's tool, or repeated complaints
- Rule: Score 2 for any one of these:
  - a fresh adjacent-role post
  - a public announcement of a hire in the function within 90 days
  - ads for or visible use of a competing product (for example a chatbot vendor's widget newly on the site)
  - at least `complaints.hard_min_count` (3) public complaints naming the exact problem within 90 days
- Why: These are the SOP's other hard-intent signals. Each shows money or attention on the problem now, though less directly than an exact-role post.
- Source: [S1 Hard intent row]
- Check: deterministic (counts, dates) + judge (the complaint names the problem)
- Example: 4 Google reviews in the last 90 days saying the clinic "never answers the phone" → hard 2.
- Default or locked: default

### QL-018 · Hard 1 is logged but does not count as hard intent
- Rule: Score 1 for a stale exact or adjacent post (31–90 days) or only 1–2 recent complaints. Priority treats it as no hard intent, and Agent 4 gets a note to re-check it.
- Why: It may be a real but expired signal. Keeping it at 1 records it without letting old evidence promote a company.
- Source: [S1 "right now"], [S11]
- Check: deterministic
- Example: A dealer's enquiry-coordinator post from 75 days ago → hard 1.
- Default or locked: default

### QL-019 · Funding, expansion and new branches add soft intent, not hard
- Rule: A new branch, a funding round, a new licence activity or a mall expansion sets soft intent to at least 1 (soft = max(current, 1)). It never raises soft to 2 or 3 on its own, and it never adds hard intent, unless the announcement itself advertises the replaced role (then QL-015 applies). Mark these as `ab_test` until results show lift.
- Why: There is no credible evidence that these triggers predict purchase of this kind of offer. They raise the stakes of the problem, not proof of a fix being sought. Treating them as hard intent would break "hard intent = trying to fix this right now".
- Source: [S1 Hard vs Soft definitions], SOURCES "Not found" (no quantitative evidence)
- Check: ab_test
- Example: A jeweller with no other soft evidence announces a second store → soft 1 (does not count), hard unchanged.
- Default or locked: default

## E. Soft intent score

### QL-020 · Score soft intent only from company-specific evidence
- Rule:
  - **2** for one company-specific sign: the problem is visible in their public footprint (reviews or comments naming it, an unanswered enquiry channel, no booking path), **or** their model clearly depends on what the problem hurts. Model dependence is shown by **how they sell or operate**, for example "every listing routes enquiries to a WhatsApp/phone button with no instant reply".
  - **3** for both.
  - **1** for a weak sign only (a QL-019 trigger, or one ambiguous mention). It does not count as soft.
  - **0** for industry-level reasoning alone.
  - **The same evidence item cannot support both size and soft intent.** A listings count is size, not model dependence.
- Why: Soft intent asks whether the problem would matter to *them*. Industry-level reasoning was already used to choose the industry, so counting it again would give every company soft intent. Re-using the size evidence would make "big" imply "soft" and collapse P2 into "big".
- Source: [S1 Soft intent row; standards "a score without evidence … counts as zero"]
- Check: deterministic (the evidence ids exist; no id shared with size) + judge (the evidence shows the problem)
- Example: A broker whose listings send enquiries to agents' WhatsApp with no instant response (model dependence, E4), plus 2 reviews about unreturned calls (visible, E3) → soft 3 [E3, E4]. The 650 active listings (E1) count only for size.
- Default or locked: default

### QL-021 · Reviews count only when they name the problem
- Rule: Use reviews from approved sources: the Places Place Details API (up to 5), or a ToS-cleared adapter. A review counts toward soft (or hard, QL-017) intent only if it matches the problem's keywords (`complaints.keywords.<problem>`, English and Arabic) **and** it is dated. Store an excerpt of 15 words or fewer, not the full review.
- Why: Generic one-star reviews are about many things. Google forbids copying and storing reviews, and the API returns only up to 5.
- Source: [S12], [S1 Tools "review sites"]
- Check: deterministic
- Example: "Sent 3 WhatsApps about the Patrol, no one replied" → matches slow_reply. "Rude staff" → does not.
- Default or locked: default (keywords); locked (no review scraping outside approved adapters)

## F. Priority

### QL-022 · Thresholds for big, hard and soft
- Rule: big = size ≥ 2, hard = hard intent ≥ 2, soft = soft intent ≥ 2. Scores of 1 never meet a threshold.
- Why: This keeps the priority rule a pure function of evidence-backed scores, so it can be checked by code.
- Source: [S1 Priority rules], [S8]
- Check: deterministic
- Example: size 2, hard 1, soft 2 → big, not hard, soft.
- Default or locked: default

### QL-023 · Priority exactly as the SOP defines it
- Rule:
  - P1 = big **and** hard.
  - P2 = (big **and** soft) **or** (not big **and** hard).
  - P3 = everything else, including big with no intent, and small with only soft intent.
- Why: This is the SOP definition. Agents 3 to 5 work only P1 and P2, so a wrong priority wastes or loses a lead.
- Source: [S1 Priority rule]
- Check: deterministic
- Example: size 1, hard 3 → P2. Size 3, hard 0, soft 0 → P3.
- Default or locked: locked

### QL-024 · Hard intent beats size inside P2
- Rule: Inside P2, rank every small + hard company above every big + soft company. No P3 company may have hard ≥ 2.
- Why: The SOP says "A small company hiring for the exact role we replace is a better lead than a big one that is not looking."
- Source: [S1 Qualifier standards]
- Check: deterministic
- Example: The P2 order is [small dealer hiring an enquiry coordinator] before [large dealer with a review complaint].
- Default or locked: locked

### QL-025 · Tie-break order inside a priority
- Rule: Within a priority group, order by hard intent, then soft intent, then size, then the newest hard-evidence date. Record the rank.
- Why: Agents 3 and 4 work top-down when capacity is short, and a written order keeps it consistent and auditable.
- Source: [S1 "Hard intent beats size"]
- Check: deterministic
- Example: Two P1 dealers with hard 3: the one whose post is 4 days old ranks above the one at 25 days.
- Default or locked: default

### QL-026 · Use unit-weighted rules until outcomes exist; fit weights only on enough data
- Rule: In week 1, score with the fixed rules above (unit weights, no fitted model). Propose a fitted model (logistic regression or a tree) through Gate 4 only once at least `calibration.min_outcomes_for_model` labelled outcomes exist, and only if it beats the rules on held-out companies.
- Why: Simple unit-weighted models are robust and beat intuition. Predictive scoring needs outcome data, which only exists after contact (the iterative feedback loop).
- Source: [S8], [S9], [S6], [S7]
- Check: deterministic (no fitted weights in v1)
- Example: After 400 contacted companies with 40 positive replies, the Analyst proposes a logistic model, and it is A/B tested against the rules.
- Default or locked: default

## G. Judging from public signals per industry

### QL-027 · Keep a signal map per industry; a new industry needs an approved map
- Rule: Each industry in `defaults.yaml` lists its size evidence and thresholds, the replaced-role duties, the problem keywords and the soft-intent footprints. For an industry with no map, draft one from the brief and the SOP table, and submit it as a decision proposal **before** scoring that industry.
- Why: The same signal means different things per industry (listings for dealers, practitioners for clinics). An unapproved map is a non-default decision.
- Source: [S1 three-score table], [S2 §3a], [S5]
- Check: deterministic (the map exists and is approved) + judge (its quality)
- Example: A new industry, "veterinary clinics", gets a draft map (size = vets listed and branches; replaced role = front-desk booking) → proposal → approved → scored.
- Default or locked: locked (approval needed); default (map contents)

### QL-028 · Judged scores carry a `how_judged` note and evidence ids
- Rule: When a score needs judgement (a duties match, or whether a review names the problem), the judge must return the evidence ids it relied on and a note of 30 words or fewer saying how it judged. No ids → 0.
- Why: The acceptance rule allows "a note on how it was judged", but the note must still point at evidence, or it is a guess.
- Source: [S1 acceptance rule; standards]
- Check: deterministic
- Example: `hard_intent: {value: 3, evidence: [E1], how_judged: "Duties 'respond to online and WhatsApp enquiries' match replaced_duties 3/4."}`.
- Default or locked: locked

## H. Avoiding bias

### QL-029 · Judge evidence, not reputation
- Rule: Do not raise any score for brand fame, a polished website, social following, or "they must be busy". The score inputs are only the evidence types in the SOP table. The judge prompt excludes the company name where it is not needed to read the evidence.
- Why: Mechanical rules on stated evidence outperform holistic impressions, and prestige is exactly the impression that misleads.
- Source: [S9], [S8]
- Check: judge
- Example: A famous jewellery house with no posts, complaints or visible problem → P3, even though it "feels" like a top lead.
- Default or locked: locked

### QL-030 · No evidence is not negative evidence; flag low footprints
- Rule: A company with almost no online presence gets 0s, not penalties, and is flagged `low_footprint`. The Analyst checks whether `low_footprint` companies reply at rates different from P3 overall.
- Why: Public signals under-represent small, offline, Arabic-first or WhatsApp-only firms. The flag lets the KPI analysis detect that bias instead of baking it in.
- Source: [S1 evidence-or-zero], [S2 #12 (results-triggered review)]
- Check: deterministic
- Example: A Sharjah dealer with a phone, no website, no posts and 3 reviews → all scores 0 or 1, P3, `low_footprint`.
- Default or locked: default

### QL-031 · Search in Arabic as well as English
- Rule: Run job-board, review and news searches in English and Arabic (Bayt has Arabic listings), using the Arabic duty and complaint keywords in `defaults.yaml`.
- Why: Arabic-first companies would otherwise score 0 on intent they actually show, which skews P1 toward English-speaking firms.
- Source: [S1 Tools (Bayt)], [S2 decision: English and Arabic at launch]
- Check: deterministic (both languages searched)
- Example: "مطلوب منسق مبيعات للرد على استفسارات العملاء عبر واتساب" on Bayt → exact role, hard 3.
- Default or locked: default

### QL-032 · Re-score a blind sample to measure noise
- Rule: Re-score a random `consistency.sample_share` (10%) of companies in a second pass, without the first pass's scores. Any score that differs by more than 1 point, or a changed priority, goes to human review. Report the disagreement rate.
- Why: Judgement varies from one pass to the next, and mechanical consistency is part of why rules beat judgement. A high disagreement rate means the duty or keyword rules need tightening.
- Source: [S9]
- Check: judge (deterministic for the computed rate)
- Example: 3 of 40 re-scored companies changed priority → 7.5% → review the duty-match prompt.
- Default or locked: default

## I. Calibration and recalibration (when results arrive, not on a calendar)

### QL-033 · Compute the KPI as a rate ratio with an interval, and call it insufficient below minimums
- Rule: KPI = (positive replies ÷ companies contacted) for P1, divided by the same for P3. Report it with a 95% log (Katz) interval, and the difference with a Newcombe interval. If either group has fewer than `calibration.min_contacted_per_group` (30) contacted, or fewer than `calibration.min_positive_total` positives in total, the status is `insufficient_data`.
- Why: Small samples make a ratio swing wildly. The SOP already asks for at least 30 sends per version before a winner is picked. Wald intervals are unreliable at small n.
- Source: [S1 Qualifier KPI; Analyst "at least 30 sends per version"], [S16], [S17], [S18]
- Check: deterministic
- Example: P1 3/30 vs P3 1/30 → RR 3.0, 95% CI 0.33 to 27.2 → `insufficient_data` (only 4 positives).
- Default or locked: default (minimums); locked (always report the interval)

### QL-034 · Pass, fail or inconclusive, from the interval
- Rule:
  - **pass:** RR ≥ 2 **and** the lower 95% bound > 1.
  - **fail:** the upper 95% bound < 2, or RR < 1 with ≥ 10 positives in total.
  - **inconclusive:** anything else. Report the sample still needed (`calibration.sample_size_table`).
- Why: "2× or better" cannot be shown with a point estimate. With a P3 rate of 10%, about 199 contacted companies per group are needed to detect 2× at 80% power. Early calls must not overreact.
- Source: [S1 KPI], [S19 (computed)], [S18]
- Check: deterministic
- Example: P1 30/150 vs P3 12/150 → RR 2.5 (1.33 to 4.69) → pass. P1 12/60 vs P3 5/60 → RR 2.4 (0.90 to 6.39) → inconclusive.
- Default or locked: default

### QL-035 · Recalibrate only on a trigger, and change one variable
- Rule: Recalibrate when any of these occurs:
  1. KPI = fail.
  2. A signal type shows no lift: companies with that signal reply no better than those without, over ≥ 30 each.
  3. Agents 3 or 4 send back more than `calibration.handover_reject_max` (5%) of companies for evidence problems.
  4. A new industry's first 30 contacted companies show P1 ≤ P3.

  Change **one** threshold or rule per round, bump the playbook version, and log it.
- Why: Improvements are triggered by results, not a calendar. Changing one variable at a time keeps results attributable.
- Source: [S2 #12; guardrail 5], [S1 Analyst "change one variable"]
- Check: deterministic
- Example: The trigger "competitor-tool signal shows no lift (0/31 vs 3/40)" → drop it from hard 2 to soft +1 → v1.1.
- Default or locked: locked (results-triggered, one variable); default (trigger values)

### QL-036 · Stamp every score with its version
- Rule: Store the `playbook_version` and the `defaults.yaml` hash with each company's scores, so outcomes can be traced to the rules that produced them.
- Why: The Analyst ties outcomes to playbook versions. Without the stamp, a rule change cannot be evaluated.
- Source: [S2 §9 feedback loop]
- Check: deterministic
- Example: `scores.version: {playbook: "1.0", defaults_sha256: "…"}`.
- Default or locked: locked

## J. Qualification frameworks before first contact

### QL-037 · Use only what public evidence can show before contact; never guess the rest
- Rule: Before first contact, score only:
  - Need/Pain/Challenge, as soft and hard intent
  - Timing/Prioritization, from the freshness of hard evidence

  Do **not** score or guess Budget, Authority (Agent 3 finds people), Economic buyer, Decision criteria, Decision process, Champion or Paper process. Those are learned in conversation.
- Why: BANT, CHAMP and MEDDIC/MEDDPICC were built to qualify active opportunities, through conversation. Before contact these fields are unknowable, and guessing them breaks evidence-or-zero.
- Source: [S14], [S15], [S1 standards]
- Check: deterministic (no budget, authority or champion fields in the scores)
- Example: The output has no "budget: high". Hiring an AED 6,000/month coordinator is recorded as hard intent evidence, not as "budget".
- Default or locked: locked

### QL-038 · The handover is complete or it does not go
- Rule: Hand over a company only with all three scores (value plus evidence ids or a `how_judged` note), the priority, the rank, any flags (`size_unknown`, `low_footprint`, `stale_hard_signal`, `size_from_proxy_only`) and the version stamp. Anything incomplete stays with the Qualifier.
- Why: Agents 3 and 4 reject handovers without a source or note per score. The share sent back is our quality score.
- Source: [S1 acceptance rule; "Each agent works like an employee"]
- Check: deterministic
- Example: `{priority: 2, rank: 4, scores: {size: {value: 1, evidence: [E3]}, hard_intent: {value: 3, evidence: [E1]}, soft_intent: {value: 2, evidence: [E2]}}, flags: [], version: …}`.
- Default or locked: locked

## K. Ranking criteria per campaign

### QL-039 · Rank by stated criteria: must-haves filter, preferences order, both judged from evidence
- Rule: Each campaign has written ranking criteria, drafted once from the approved brief and industry knowledge when qualifying starts: must-haves (a company that clearly fails one is excluded as `not_a_fit`, never put in P3) and preferences (more met ranks higher inside its priority, after the locked P2 order and before the QL-025 tie-break). The owner's own words ("What makes a good target?") come first and are never dropped; the owner can replace the criteria. Always check that the company still trades: a page saying it has closed excludes it as `closed`; no sign of activity, a website that does not answer, or a "temporarily closed" listing flags `may_have_closed`, which sorts it last in its group. Judge each criterion per company as meets, fails or unknown, citing evidence ids or an exact page quote; without them the verdict is unknown, and unknown is never a fail. Explain the criteria once in the chat, then one plain line per company.
- Why: The owner needs to know exactly how companies are ranked, and campaigns differ (a 3-star hotel campaign must not chase 5-star resorts). Criteria that are written down, evidence-backed and shown to the owner keep the list auditable without changing the SOP priority rules.
- Source: [S1 Qualifier standards; "evidence or zero"], owner instruction 21 Nov 2026
- Check: deterministic (verdicts without evidence become unknown; must-have fails exclude; order) + judge (the criteria fit the brief)
- Example: Brief "3- or 4-star hotels in Dubai"; a resort whose site says "our five-star resort" fails the must-have → "Dropped Burj Resort: 5-star (must-have: 3- or 4-star hotel)". A hotel with no star rating anywhere is unknown on that must-have and stays in.
- Default or locked: locked (evidence only; unknown is never a fail; the owner's words are kept); default (the criteria themselves)

---

## Output schema (per company)

```yaml
company_id: str
excluded?: {reason: do_not_target|closed|outside_geography|existing_client|bad_contact|not_a_fit}
scores:
  size:        {value: 0-3, evidence: [Eid], how_judged?: str}
  hard_intent: {value: 0-3, evidence: [Eid], how_judged?: str}
  soft_intent: {value: 0-3, evidence: [Eid], how_judged?: str}
derived: {big: bool, hard: bool, soft: bool}
priority: 1|2|3
rank: int                 # within the priority (QL-024, QL-025)
flags: [size_unknown|low_footprint|stale_hard_signal|size_from_proxy_only|may_have_closed]
fit?: {criteria: [{text, kind: must_have|preference, verdict: meets|fails|unknown, evidence_ids, why}],
       must_fail, preferences_met, preferences_total, still_trading: {verdict, evidence_ids, why}}   # QL-039
buying_unit?: str         # QL-014
evidence: [{id, signal_type, source_url, published_at?, observed_at, excerpt, language, match_key, kind}]
version: {playbook: "1.0", defaults_sha256: str}
```
