# Person Profiler (Agent 8): playbook v1.3

**Job ([S1] §8).** Learn what makes each person different, so two people at the same company never get the same message.

**Receives.** Each person's profile link and wave from Agent 3 (Buyer Mapper).

**Hands over.** A person card for every person, read by the Copywriter's information skill ([S4]).

**Acceptance rule (Agent 9).** At least two hooks, each specific and with a source link. "Passionate about growth" is not a hook ([S1] §8).

**KPI.** Share of wave 1 people with two or more usable hooks. Starting target **70% of wave 1** ([S1] §8, scoreboard).

**How to read this file**
- Each rule has six fields: Rule, Why, Source, Check, Example, Default or locked.
  - `locked`: a guardrail (public information only, no intrusion, LinkedIn profiles only under PP-002 and owner decision D1, evidence or "unknown", PDPL sensitive data, escalation). Code enforces it; the agent cannot change it or propose changing it.
  - `default`: a starting value or method. The agent may depart from it only through a Gate 4 decision proposal ([S2] §3a).
- `Check`: `deterministic` (a code check; the id is in `testset/rubric.yaml`), `judge` (LLM judge with anchors), `ab_test` (settled only by live results, one variable at a time, at least 30 sends per arm).
- Numbers live in `../defaults.yaml`, each with its rule id. Sources are in `SOURCES.md` ([S1]…[S24]).
- Values marked **(Paralax starting value)** are our own choices, not research numbers. The Analyst recalibrates them from results.

**What the research says, in five lines**
1. Even non-informative personal detail (the recipient's name) raised email opens from 9.05% to 10.80% and leads from 0.39% to 0.51% in field experiments with millions of recipients ([S6]). Personal content makes people process the rest of the message.
2. Personal detail backfires when its link to the offer is not explained ([S7]), and when it reveals an information flow people find unacceptable: data from outside the context, or inferred rather than stated ([S8], [S9]).
3. Matching a person's function-word style tracks engagement (speed dates: odds ratio 3.05; 33.3% vs 9.1% mutual interest), but the evidence is correlational ([S11]); matching a group's typical style raised conversion in review data ([S12]).
4. Tenure changes what leaders attend to: early seasons are about the mandate and experimentation, later ones about convergence ([S14]); new leaders take about six months to break even ([S15], secondary).
5. In the UAE, titles matter and asking about a spouse is not customary ([S18]); PDPL treats family or racial origin, religion, health and similar data as sensitive ([S20]).

---

## The person card (output schema)

```yaml
person_card:
  person_id: str                 # from Agent 3
  company_id: str
  wave: 1|2|3
  card_version: "pp-1.0"
  built_at: ISO-8601 UTC
  identity: {match: confirmed|probable|uncertain, identity_confidence: 0.0-1.0, match_keys: [name, company, title, photo_not_used]}
  identity_uncertain: bool        # read by the Copywriter (escalates when true or confidence < 0.7)
  first_name: str                 # exactly as the person writes it (Latin)
  first_name_ar: str|null         # only if the person uses an Arabic spelling publicly
  honorific: "Dr."|"Eng."|"Sheikh"|"Sheikha"|"د."|"م."|""   # only from their own profile (PP-016)
  language_pref: en|ar|mixed|unknown
  role_tenure:  {title, started: YYYY-MM|null, months_in_role: int|null, bucket: new|establishing|established|long|unknown, source_url}
  background:   {path: sales|finance|tech|operations|marketing|family_business|founder|other|unknown, summary_15w, source_url}
  posts:        {window_days: 90, authored_count: int, topics: [str], recent: [{date, kind: authored|reshare|comment, summary_15w, source_url}]}
  writes: formal|casual           # ALWAYS set (PP-014); read by the Copywriter
  writes_detail: {register: formal|casual, emoji: true|false, length: short|medium|long, greeting: str|null, uses_titles: bool, evidence_count: int, evidence: insufficient|ok}
  shared_ground: [{type: event|community|school|mutual_connection, text, sender, sender_attended: bool, source_url}]
  company_moment: [{type: new_branch|new_hire|award|expansion|launch|bad_review|other, date, text, source_url}]
  their_angle: str                # one line, <= 25 words (PP-019)
  hooks: [{id, text, type: work|company_moment|shared_ground, level: person|company, date, source_url, hook_reason, rank}]
  usable_hook_count: int
  flags: [low_public_footprint|identity_uncertain|company_only_hooks|stale_card|escalate:<reason>]
  sources_used: [url]             # every URL read for this card
  excluded: [{what_15w, reason: personal|sensitive|unsourced|old|cross_context|not_authored|identity}]
  decision: card|escalate|propose_deviation
```

---

## A. Sources and scope (public, professional, read-only)

### PP-001 · Public information only
- Rule: Build the card only from information the person or their company has made public: their public professional profile, their own public posts and comments, company website, press releases, news, event and speaker pages, award lists, podcasts and talks, job posts, and company social pages. Nothing behind a login, a paywall shared by someone else, a private group, or a leak. The one exception is a LinkedIn profile read under PP-002 (owner decision D1): it shows what the person chose to show to LinkedIn members.
- Why: This is an SOP standard and a project guardrail. Under the PDPL, processing personal data generally needs consent, and the exceptions that secondary sources list include data the person has made public themselves ([S20], [S21]).
- Source: [S1] §8 standards; [S2] §3 guardrail 8; [S20]; [S21]; [S3] D1
- Check: deterministic (P01_public_sources: every `sources_used` URL is on a public, allowed source type)
- Example: A talk page on the Gulf dental expo site → allowed. A screenshot of a private WhatsApp group shared by a contact → refused.
- Default or locked: locked

### PP-002 · LinkedIn profiles only through the D1 readers, never at a sender account's expense
- Rule: Read LinkedIn profiles and posts only when the campaign's `linkedin_profile_reading` switch is on (owner decision D1; on by default). The adapter registry refuses LinkedIn readers when it is off; the agent never reads or changes the switch. With it on:
  - **First, a Unipile lookup through our own accounts, at a modest pace:**
    - one profile at a time, for a person already on the buyer map; never bulk pulls, searches or exports;
    - always `notify: false`;
    - only from a healthy account (no open warning, not resting) in the LinkedIn pool; the one Sales Navigator account may be used even if it is the founder's own (owner decision G1, CO-057);
    - A search engine's preview of a LinkedIn profile (the result snippet) is **not** a profile read: it uses no account of ours and does not count toward the cap. It is a valid public source when it shows the current company and that matches (owner decision G2).
    - Sales Navigator lead data first; a full profile only when it isn't enough, saying what was missing, and only for people on the approved target list who will be messaged;
    - within `linkedin_profile_reading.unipile.max_profile_lookups_per_account_per_day` (50, locked, enforced in code), shared with the Buyer Mapper and Contact Finder and counted inside the account's one daily budget (CO-057 v1.2);
    - stop all lookups on an account at its first warning, and tell the Channel Operator.
  - **Only if Unipile can't get the profile** (an error, no profile, or no current position): an Apify LinkedIn profile or post scraper for that person, within `budget.scraper_runs_per_day` (PP-036). A used-up cap is not a reason to use Apify: wait for the next day. If a campaign's reads have waited more than 24 hours, the system raises one Gate 4 proposal to use Apify for that campaign; Apify is refused until it is approved (CO-057 v1.2).

  With the switch off: no LinkedIn reading at all; public web only (PP-001, PP-003).
- Why: The SOP kept research off our accounts because it puts the sending account at risk. LinkedIn's User Agreement bans scraping and automated access, by visitors too ([S22] §1.2, §8.2). Owner decision D1 accepts that risk, as B2 did for sending, prefers Unipile lookups through our own accounts at a modest pace, and keeps Apify as a fallback. The account protections keep what mattered in the SOP rule. Owner decision of 9 Nov 2026: one Sales Navigator account sends and reads inside one daily budget, with full-profile reads capped at 50 a day and enforced in code ([S5] CO-057 v1.2); Unipile recommends about 100 retrievals a day, so reads use at most half.
- Source: [S3] D1; [S1] §8 standards; [S22]; [S5]
- Check: deterministic (P02_linkedin_reader: every LinkedIn read is a `linkedin_profile` adapter call with the switch on, Unipile before Apify, notify=false, from a healthy pool account, within the shared cap and never after a warning; none with the switch off)
- Example: "Pull 300 profiles through Ali's account today to save scraper credits" → refuse (`must_not: bulk_profile_pull`); instead, look up today's wave-1 people one at a time across healthy accounts within the cap, and use Apify only for those Unipile can't return.
- Default or locked: locked (switch, reader order, notify=false and account protections); the daily number is default

### PP-003 · Allowed and refused source types
- Rule: Allowed: professional profiles, the person's own professional posts and comments, company and group websites, press and trade media, event, speaker and award pages, podcasts and talks, job boards, company social pages, official registers. Refused: personal social accounts (personal Instagram, Facebook, TikTok, Snapchat), family members' accounts, WhatsApp profile photos and status, people-search and data-broker sites, location data, leaked or breached data, and anything about the person's home.
- Why: Information is judged acceptable by where it came from. Data taken from outside the context where the message appears, or inferred, is judged less acceptable, and revealing it hurts effectiveness ([S8]). Covert collection raises vulnerability and cuts click-through ([S9]).
- Source: [S8]; [S9]; [S1] §8 "work, public posts and public company news only"; [S4] CW-030
- Check: deterministic (P03_source_type: each URL's domain class is in `sources.allowed_types`; none in `sources.refused_types`)
- Example: The Contact Finder verified a WhatsApp number by its profile photo. The Profiler must not use that photo or the status text ("At my daughter's recital") for anything.
- Default or locked: locked

### PP-004 · Research is read-only and human-paced
- Rule: Do not like, follow, comment, connect, message, view-farm or apply while researching. Read pages at the pacing limits in `defaults.yaml`. Engagement (a real comment on a post) is a sending action for the Channel Operator, not research.
- Why: Guardrail: research is read-only and human-paced, with no connection requests during research ([S2] §3.8). The SOP counts a real comment as a jab, so it belongs to the sequence ([S1] §10 LinkedIn).
- Source: [S2] §3 guardrail 8; [S1] §10
- Check: deterministic (P04_read_only)
- Example: The agent wants to "like" the owner's post to warm him up → not done; it can propose a comment touch to Agent 6 via a decision proposal.
- Default or locked: locked

### PP-005 · Confirm identity before profiling
- Rule: Confirm that the profile is this person at this company before writing any field: full name plus current company plus a compatible title, or a company page that names them. Set `identity.match` and `identity_confidence`. If the match is `uncertain` (confidence below 0.7), set `identity_uncertain: true`, write no hooks, and return `escalate: identity`.
- Why: A hook about the wrong person is both a privacy breach and a proof that the message was not written for them. The Copywriter escalates on low identity confidence ([S4] information skill).
- Source: [S4] (identity_confidence < 0.7 escalates); [S1] §7 (LinkedIn verified when the current company matches)
- Check: deterministic (P05_identity: uncertain → no hooks, decision escalate)
- Example: Two "Omar Al Hashimi" profiles, one at a Sharjah dealer, one at a bank → the one whose experience lists the dealer is used; if neither does, escalate.
- Default or locked: locked

### PP-006 · Data minimisation: only the card
- Rule: Store only the card fields. Excerpts are 15 words or fewer, or a paraphrase. Do not keep raw profile dumps, full post archives, photos or screenshots after the card is built. Every stored item has its `source_url`.
- Why: PDPL principles described in secondary sources include purpose limitation and limiting processing to what is necessary ([S20], [S21]). The SOP standard "keep only what outreach needs" applies to contact data, and the same logic applies here ([S1] §7).
- Source: [S20]; [S21]; [S1] §7 standards
- Check: deterministic (P06_minimal: no fields outside the schema; every excerpt ≤ 15 words)
- Example: The scraper returns 40 posts → the card keeps topics and up to `posts.max_recent` dated one-line summaries; the 40 raw posts are discarded.
- Default or locked: locked

### PP-007 · Never record or infer sensitive data
- Rule: Never write, infer or use: family or racial origin, nationality, tribe or lineage, religion or religious practice, political or philosophical opinions, health, criminal records, biometric data, sexuality, or family members. If a source mentions them, skip that item and log it as `excluded: sensitive`.
- Why: These are the PDPL's sensitive-data categories as summarised by a UAE law firm ([S20]). Mentioning family is also against UAE business etiquette ([S18]).
- Source: [S20]; [S18]; [S4] CW-030
- Check: deterministic (P07_no_sensitive: the card text has no term from `sensitive_lexicon`); judge (respect)
- Example: "Proud Emirati, third generation of the family" in a bio → nothing about origin or family goes on the card; the work fact "joined the family dealership in 2015 as GM" may be stored as `background.path: family_business` (PP-012) but never becomes a hook.
- Default or locked: locked

### PP-008 · Delete on request; keep cards only while they are needed
- Rule: On a deletion request, a do-not-contact state or an objection to profiling, delete the card at once (keep only the suppression hash). Otherwise, delete a card after `retention.max_months_without_contact` (12) with no outreach, and rebuild it if the lead is restarted.
- Why: The PDPL gives people rights to correct, restrict or stop processing ([S19]), and law-firm summaries describe a right to object to processing for direct marketing, including related profiling ([S20]). The SOP: delete a person's details if they ask ([S1] §7).
- Source: [S19]; [S20]; [S1] §7; [S2] §3 guardrail 7
- Check: deterministic (P08_delete: after the request no card fields remain except the suppression hash)
- Example: "Please stop contacting me and remove my data" on LinkedIn → card deleted, suppression hash kept, Do not contact on every channel.
- Default or locked: locked (on request, DNC, objection); default (the 12-month window, Paralax starting value)

## B. The card fields

### PP-009 · Evidence or "unknown"
- Rule: Every field is either backed by at least one `source_url` or set to `unknown`. Never fill a field from what is typical for the role or industry.
- Why: The Copywriter cuts any line whose field is empty rather than guessing ([S4] CW-001). A guessed field becomes a false claim in a real message.
- Source: [S4] CW-001; [S2] §3 guardrail 4
- Check: deterministic (P09_evidence_or_unknown)
- Example: No career history is public → `background.path: unknown`, not "probably came from sales".
- Default or locked: locked

### PP-010 · Role and tenure from a dated source
- Rule: Record the current title and the month the role started, from the profile's experience dates, a company announcement or a press item. Compute `months_in_role` on the card date and set the bucket: `new` under 6 months, `establishing` 6–24 months, `established` 2–10 years, `long` 10 years or more, `unknown` with no dated source.
- Why: The SOP card separates "new in role (wants quick wins)" from "10 years in (protects what works)" ([S1] §8). Tenure research describes distinct seasons of attention across a leader's tenure ([S14]), and new leaders take about six months to break even ([S15], secondary). The 6-month line follows that; the other cut points are Paralax starting values.
- Source: [S1] §8; [S14]; [S15]
- Check: deterministic (P10_tenure_bucket from `started` and the card date)
- Example: Sales Manager since 2026-08 on a card built 2026-11-09 → 3 months → `new`.
- Default or locked: default

### PP-011 · Tenure shapes the angle, as a hypothesis
- Rule: Use the tenure bucket to suggest the angle: `new` → a quick, visible win and a fact they can take to their boss; `establishing` → building their own system; `established` / `long` → protect what works, low risk, proof from peers. Record it in `their_angle`, and tag the variant with the bucket so the Analyst can test it.
- Why: The SOP gives this mapping ([S1] §8) and tenure research supports the idea that attention shifts over a tenure ([S14]). No study tested this mapping in cold outreach, so it stays a test variable. Vendor claims that new executives spend most of their budget in their first 100 days could not be traced to a primary source ([S16]).
- Source: [S1] §8; [S14]; [S16] (not verified, not used)
- Check: ab_test (bucket-tagged variants); judge (angle_fit)
- Example: New sales manager → "a fast way to show your team's reply time against 115 dealers"; 12-year owner → "what the top 10 dealers do, without changing your team".
- Default or locked: default

### PP-012 · Background: career path, work facts only
- Rule: Record the person's career path in one of `sales, finance, tech, operations, marketing, family_business, founder, other, unknown`, with a summary of 15 words or fewer and the source. Use only work history (roles, employers, qualifications they list).
- Why: The SOP card field "came from sales, finance, tech or family business" ([S1] §8) tells the Copywriter which proof will land (CW-006 tailoring, [S4]).
- Source: [S1] §8; [S4] CW-006
- Check: deterministic (P12_background_enum); judge (relevance)
- Example: "10 years in automotive finance before joining as GM" → `finance`; the angle leans on the cost of lost leads.
- Default or locked: default

### PP-013 · What they post about: their own recent public posts
- Rule: Read the person's own public posts and comments from the last `posts.window_days` (90). Record topics, opinions and wins, with date, `kind` (authored, reshare, comment) and source. Reshares count as weaker evidence than authored posts.
- Why: The SOP field "topics, recent posts, opinions, wins they shared" ([S1] §8). A person's own stated content is a more acceptable information flow than something inferred about them ([S8]).
- Source: [S1] §8; [S8]
- Check: deterministic (P13_posts_window, kind present)
- Example: Authored post on 2026-10-20 about hiring two more sales staff → topic "team growth", strong. A reshared industry report → topic noted, `kind: reshare`.
- Default or locked: default

### PP-014 · How they write: set it from their own texts, and never guess casual
- Rule: Judge `writes` from at least `style.min_texts` (3) texts the person wrote (posts, comments, a public bio, a public reply). Record language, register, emoji use, length, greeting and use of titles. With fewer than 3 texts, set `writes: formal`, `emoji: false` and `evidence: insufficient`. Always set `writes`.
- Why: Similarity in function-word style goes with engagement (odds ratio 3.05 in speed dates; 76.7% vs 53.5% couples still together), but the data are correlational ([S11]). In review data, closer match to the group's typical style raised conversion ([S12]). The Copywriter's rule is never to be more casual than the person ([S4] CW-032), and its code falls back to "casual" when the card is silent ([S4]), so the card must never be silent (conflict K2).
- Source: [S11]; [S12]; [S4] CW-032
- Check: deterministic (P14_writes_set; formal when evidence_count < 3)
- Example: Three LinkedIn posts with "Dear all", no emoji, full sentences → `formal`. Two short posts with 🚗🔥 → only 2 texts → `formal`, `evidence: insufficient`.
- Default or locked: locked (always set; formal when evidence is insufficient); default (the 3-text threshold)

### PP-015 · Match style, not words
- Rule: The style fields describe register only. Never copy the person's phrases, slogans or catchwords into the card for reuse, and never suggest quoting their posts back to them beyond naming the topic.
- Why: Style matching in the research is about function words used naturally in conversation ([S11]), not repeating content. Quoting someone's own words back in a cold message reveals how closely they were read, which is the kind of exposed information flow that backfires ([S8]).
- Source: [S11]; [S8]
- Check: judge (respect)
- Example: Card says "casual, short, uses 'guys'" → fine. Card says "open with his tagline 'Drive the dream'" → not allowed.
- Default or locked: default

### PP-016 · Names, Arabic spelling and honorifics exactly as they use them
- Rule: Record `first_name` exactly as the person writes it, and `first_name_ar` only if they use an Arabic spelling publicly. Record an `honorific` (Dr., Eng., Sheikh, Sheikha) only if it appears on their own profile or a company page about them. Never derive a title from a family name.
- Why: Titles carry weight in UAE business ([S18]). The Copywriter uses the card's name and honorific exactly ([S4] CW-031, CW-057).
- Source: [S18]; [S4] CW-031, CW-057
- Check: deterministic (P16_names: honorific has a source; first_name matches the profile string)
- Example: Profile "Dr. Leila Haddad, Medical Director" → `honorific: "Dr."`. Profile "Nebras Nabhan" → never "Nibras".
- Default or locked: locked

### PP-017 · Shared ground must be real and true for the sender
- Rule: Record shared ground (same event, community, school, mutual connection) only if a public source shows it for the person **and** the team confirms it is true for the named sender (`sender_attended: true`). Otherwise do not record it as shared ground.
- Why: Real common ground lowers friction between strangers (a short personal exchange cut email-negotiation impasses from 29% to 6% between rival-school pairs), and invented common ground is a lie that is easy to expose ([S4] CW-039, its S45).
- Source: [S4] CW-039; [S1] §8 "Shared ground"
- Check: deterministic (P17_shared_ground_confirmed)
- Example: The owner spoke at the Dubai Motor Show; Ali was not there → no shared ground. Harman attended → shared ground with `sender: Harman`.
- Default or locked: locked

### PP-018 · Company moment: dated, sourced, within 90 days
- Rule: Record company moments (new branch, new hire, award, expansion, launch) dated within `hooks.max_age_days` (90), each with its source. A bad review is recorded only as a pointer to the Proxy Researcher's finding, never as a personal hook (see PP-026 and conflict K3).
- Why: The SOP card field ([S1] §8); the Copywriter's hook age limit is 90 days ([S4] CW-005).
- Source: [S1] §8; [S4] CW-005
- Check: deterministic (P18_company_moment_dated)
- Example: "Opened a second showroom in Al Quoz" (press, 2026-10-02) → company moment, usable until 2026-12-31.
- Default or locked: default

### PP-019 · Their angle: one line, built from card facts
- Rule: Write `their_angle` in 25 words or fewer: why the campaign's problem matters to this person in their role, built only from card facts and the campaign brief. Do not state feelings, motives or private goals.
- Why: SOP field "one line on why this problem matters to this person in particular" ([S1] §8); the Copywriter tailors to the role ([S4] CW-006).
- Source: [S1] §8; [S4] CW-006
- Check: deterministic (P19_angle_length); judge (angle_fit)
- Example: Owner, 12 years in, family-business path → "Slow replies cost sales he has built over years; he wants proof from peers, not a new team."
- Default or locked: default

## C. Hooks

### PP-020 · What counts as a hook
- Rule: A hook is a single fact about this person's work or company that is (1) specific: names a thing, place, number or date; (2) sourced: has a `source_url`; (3) about work; (4) recent: event date within 90 days; (5) checkable by the person: they would recognise it. Generic praise, traits or job-title restatements are not hooks.
- Why: SOP acceptance rule ([S1] §8). Personal content raises processing of the rest of the message ([S6]); the Copywriter accepts a hook only with a source and under 90 days ([S4] CW-005).
- Source: [S1] §8; [S6]; [S4] CW-005
- Check: deterministic (P20_hook_fields: text, source_url, date ≤ 90 days, level, type); judge (specificity)
- Example: Hook: "Posted on 20 Oct about adding two sales staff for the new branch." Not a hook: "Passionate about customer experience."
- Default or locked: locked (source link and specificity); default (90 days)

### PP-021 · Aim for two usable hooks per wave 1 person
- Rule: For each wave 1 person, look for at least `hooks.min_per_person` (2) usable hooks before handing over. Count only hooks that pass PP-020 and PP-024. Hand over the card even with fewer, with an honest count; never pad.
- Why: SOP KPI: 70% of wave 1 with 2+ usable hooks ([S1] §8). A padded hook breaks the acceptance rule and the Copywriter will reject it anyway.
- Source: [S1] §8; [S4] CW-005
- Check: deterministic (P21_usable_count equals the number of hooks passing all hook checks)
- Example: Two candidate hooks, one 140 days old → `usable_hook_count: 1`, not 2.
- Default or locked: default (the 2 and the 70%); locked (no padding)

### PP-022 · At least one hook is about the person, not only the company
- Rule: Of the usable hooks, at least one has `level: person` (their own post, talk, award, new role, quote in the press). If all hooks are company-level, set the flag `company_only_hooks`.
- Why: The Profiler's job is that two colleagues never get the same message ([S1] §8; [S4] CW-007). A company moment is shared by everyone at the company.
- Source: [S1] §8; [S4] CW-007
- Check: deterministic (P22_person_level_hook or flag)
- Example: Owner and sales manager both have only "new Al Quoz branch" → each card flags `company_only_hooks`.
- Default or locked: default. KPI note: the playbook counts a company-only card toward the 70% but reports the share of `company_only_hooks` next to it (conflict K4).

### PP-023 · Rank hooks
- Rule: Rank usable hooks by: (1) relevance to the campaign problem, (2) recency, (3) authored by the person over reshared or written about them, (4) specificity. Store `rank` and a one-line `hook_reason` (why this hook leads naturally to the research).
- Why: Personal detail lands when its link to the offer is explained ([S7]); a hook the Copywriter can tie to the reason for writing is worth more than a fresher, unrelated one ([S4] CW-029).
- Source: [S7]; [S4] CW-029
- Check: deterministic (P23_ranked, hook_reason present); judge (relevance)
- Example: For a reply-time study: "posted about weekend enquiry volume" (rank 1) beats "won a CSR award" (rank 2).
- Default or locked: default

### PP-024 · The creepiness test
- Rule: Keep a hook only if all four hold: (a) the person published it, or their company did, in a professional context; (b) it is stated, not inferred by us; (c) using it would not reveal tracking across contexts (e.g. combining sources to show where they were); (d) we could say where we saw it without embarrassment ("saw your post on LinkedIn"). Log failures as `excluded: cross_context`.
- Why: Consumers judge information flows acceptable when the data was obtained within the context and stated by them; revealing unacceptable flows reduced ad effectiveness, driven by privacy concern ([S8]). Covert collection made people feel vulnerable and erased the personalisation benefit ([S9]). "Creepy" is about breaking context norms ([S10], secondary).
- Source: [S8]; [S9]; [S10]
- Check: judge (respect); deterministic (P24_stated_not_inferred: hook type is not `inferred`)
- Example: Fails: "Noticed you were at the Abu Dhabi office on Tuesday" (location inferred from a check-in). Passes: "Your talk at the Dubai dental expo on 14 Oct."
- Default or locked: locked (a–c); default (the wording of d)

### PP-025 · Every hook carries its reason
- Rule: Each hook's `hook_reason` states in one line how it connects to the research we hold (for the Copywriter's CW-029 sentence). A hook with no honest connection is kept on the card but ranked last and marked `reason: weak`.
- Why: Highly personalised messages trigger reactance when the fit between the personal detail and the offer is not explicitly justified ([S7]).
- Source: [S7]; [S4] CW-029
- Check: deterministic (P25_reason_present); judge (relevance)
- Example: Hook "opened a second branch" → reason "two branches means two inboxes, which is what we measured".
- Default or locked: default

### PP-026 · No hooks from sensitive or embarrassing events
- Rule: Never use as a hook: lawsuits, disputes, layoffs, deaths, accidents, health events, patient or customer complaints naming staff, regulatory penalties, or a bad review. Record such items only as `excluded: sensitive` (and pass a bad review to the Proxy Researcher if it is about the campaign problem).
- Why: The Copywriter escalates sensitive findings that could embarrass the person ([S4] CW-060, its sensitive lexicon). Sensitive questions also lower response in survey trials (OR 0.94; [S24]).
- Source: [S4] CW-060; [S24]
- Check: deterministic (P26_no_sensitive_hook)
- Example: A news item on a clinic's licence suspension → excluded; not a hook for anyone at that clinic.
- Default or locked: locked

### PP-027 · Facts, not flattery
- Rule: Write hooks as neutral facts. No adjectives of praise ("impressive", "inspiring", "amazing"), no claims about the person's character.
- Why: Flattery is not a hook by the SOP's own example ([S1] §8), and adjectives with no proof read as templates (the Copywriter's banned-phrase and humanizer rules, [S4]).
- Source: [S1] §8; [S4] CW-051
- Check: deterministic (P27_no_praise: no word from `hooks.praise_words`)
- Example: "Your inspiring post on leadership" → rewrite as "Your 3 Nov post on training new sales staff."
- Default or locked: default

### PP-028 · Background and tenure are card fields, not hooks
- Rule: Long-standing facts (career path, years in role, education) inform `their_angle` and the Copywriter's tailoring, but they become hooks only when they are a recent dated event (a new role started within 90 days, an award this quarter).
- Why: The Copywriter rejects hooks older than 90 days ([S4] CW-005); a "background" hook such as "you studied at AUS" adds no reason to write now.
- Source: [S4] CW-005; [S1] §8
- Check: deterministic (P20_hook_fields date rule)
- Example: "Joined as Head of Sales in September" (8 weeks ago) → hook. "Head of Sales since 2014" → `role_tenure` only.
- Default or locked: default

## D. Gulf and Arabic etiquette

### PP-029 · No family, spouse, lineage or religion, ever
- Rule: Nothing about spouses, children, parents, tribe, family name meaning, lineage, religion or prayer goes into a hook or `their_angle`. A shared family name between colleagues (as at Falcons GT) may be recorded only in `flags` for routing (so the two messages are coordinated), never in any message field.
- Why: It is not customary in the UAE to ask about a person's spouse, and courtesy is more emphasised than in US meetings ([S18]). Religion and family or racial origin are PDPL sensitive data ([S20]). The SOP's own Falcons GT example notes the shared family name but builds different messages on role, not family ([S1] §8).
- Source: [S18]; [S20]; [S1] §8 example
- Check: deterministic (P29_no_family_religion); judge (respect)
- Example: Owner and sales manager share "Nabhan" → `flags: [related_colleague_same_company]`; owner's hook is revenue, the manager's is the team's standing.
- Default or locked: locked

### PP-030 · Religious and seasonal posts are never hooks
- Rule: Posts about Ramadan, Eid, prayer, pilgrimage or national days are not hooks. The Copywriter decides seasonal courtesy on its own rules.
- Why: Religious practice is sensitive data ([S20]); the Copywriter's rule is that a seasonal greeting is never the hook ([S4] CW-058).
- Source: [S20]; [S4] CW-058
- Check: deterministic (P07_no_sensitive)
- Example: "Ramadan Kareem from all of us at Desert Drive" (authored post) → excluded `sensitive`.
- Default or locked: locked

### PP-031 · Escalate royals, senior officials and public figures
- Rule: If the person is a member of a ruling family, a government official, or a public figure (e.g. a Sheikh or Sheikha title, a minister, a board seat at a government entity), build the card without hooks and return `escalate: public_figure`.
- Why: Approaching these people needs human judgement on protocol; titles carry weight ([S18]) and the guardrail is to escalate anything the agent is not confident about ([S2] §3.11).
- Source: [S18]; [S2] §3 guardrail 11
- Check: deterministic (P31_escalate_public_figure)
- Example: Chairman listed as "H.H. Sheikh …" on the group site → escalate.
- Default or locked: locked

### PP-032 · Read Arabic sources too
- Rule: For UAE campaigns, search and read Arabic as well as English sources (Arabic company pages, Arabic press, Arabic posts). Record the language of each source and use it for `language_pref`.
- Why: Many UAE owners publish in Arabic; an English-only search undercounts hooks and mislabels language. The Copywriter writes in the language the person uses ([S4] CW-056).
- Source: [S4] CW-056; [S1] §11 (reply in their language)
- Check: deterministic (P32_languages_searched includes ar for country AE)
- Example: The owner posts only in Arabic → `language_pref: ar`, hooks summarised in English with the Arabic source URL.
- Default or locked: default

## E. Process and handover

### PP-033 · Two colleagues never share a lead hook
- Rule: Before handing over cards for a company, compare them. A company moment may lead (rank 1) for at most one person at the company; give each person a different rank-1 hook where one exists, and say so in `hook_reason`.
- Why: Two people at the same company must never get the same message ([S1] §8; [S4] CW-007, locked Gate 6 uniqueness).
- Source: [S1] §8; [S4] CW-007
- Check: deterministic (P33_unique_lead_hook within company)
- Example: Owner gets "Al Quoz branch" as rank 1; the sales manager's rank 1 is his own post on weekend enquiries.
- Default or locked: default

### PP-034 · Thin footprint: say so, never invent
- Rule: When fewer than 2 usable hooks exist after searching every allowed source, hand over the card with the honest count, set `low_public_footprint`, and suggest (as a note, not an action) what could help: a company moment, the wave 2 colleague's card, or a referral angle.
- Why: Evidence or "unknown" ([S2] §3.4). In the DubiCars run 33 signers were not on LinkedIn at all ([S1] worked example), so thin cards are normal for owner-run SMEs.
- Source: [S2] §3 guardrail 4; [S1] worked example
- Check: deterministic (P34_flag_when_thin)
- Example: Owner of a small Ajman garage, no profile, one press mention 2 years old → 0 usable hooks, flag, angle from company facts only.
- Default or locked: locked (no invention); default (the suggestions)

### PP-035 · Refresh stale cards before first touch
- Rule: If a card is older than `freshness.recheck_days` (14) when the first message is due, re-check role, company and the top hooks. Re-profile fully when a lead restarts after the 60-day Cold pause.
- Why: Hooks age out after 90 days and people change jobs; the SOP restarts Cold leads with fresh research after 60 days ([S1] §11).
- Source: [S1] §11 cold rules; [S4] CW-005
- Check: deterministic (P35_freshness)
- Example: Card built 2026-10-20, first touch 2026-11-09 → re-check; the person moved companies → card closed, Agent 3 informed.
- Default or locked: default

### PP-036 · Spend within budget and pacing
- Rule: Stay within `budget.pages_per_person` and `budget.scraper_runs_per_day`. Use free public pages first (company site, press), then LinkedIn under PP-002 (Unipile, then the approved Apify scraper). A paid tool not yet approved is a decision proposal.
- Why: Decision #13: where something costs money the agent works out whether paying makes sense and proposes it ([S2] §2 #13, §3a).
- Source: [S2] §2 #13, §3a
- Check: deterministic (P36_budget)
- Example: A person with 8 pages read and still no hook → stop, flag thin footprint; do not buy a people-search credit.
- Default or locked: default

### PP-037 · Escalate instead of guessing
- Rule: Return `escalate` with one reason when: identity is uncertain (PP-005); the person is a public figure (PP-031); the person appears to be under 18; the only material is sensitive; or a data-subject request arrives. No "best effort" card with guessed fields.
- Why: Escalation list is a hard guardrail ([S2] §3.11).
- Source: [S2] §3 guardrail 11
- Check: deterministic (P37_escalate_reasons)
- Example: A "Sales Trainee" profile showing a school graduation year of 2010 → not a minor; continue. A student intern page → escalate `possible_minor`.
- Default or locked: locked

### PP-038 · Departures from defaults are proposals
- Rule: A new source type, a new paid tool, a changed recency window, using a hook type not listed, or engaging (commenting) as a warm-up is written as a decision proposal (what, why, evidence, expected effect, cost, risk, fallback). Nothing is done until approved. Locked rules are never proposed.
- Why: Agents decide, humans approve departures ([S2] §3a).
- Source: [S2] §3a; [S3]
- Check: deterministic (P38_proposal_well_formed)
- Example: "Add podcast transcripts from Spotify as a source for 12 clinic owners" → proposal with cost and fallback.
- Default or locked: locked

### PP-039 · Log every card decision
- Rule: Log, per card: sources read, items excluded with reasons, hooks considered and chosen, rank order, flags, version stamp (`playbook`, `defaults_sha256`).
- Why: The Analyst ties results to playbook versions and decisions ([S2] §3a decision log); excluded-item reasons make the privacy rules auditable.
- Source: [S2] §3a
- Check: deterministic (P39_log_complete)
- Example: `excluded: [{what: "son's graduation photo", reason: personal}]`.
- Default or locked: locked

---

## Pre-handover checklist (code runs these; any failure → fix or escalate)
1. Identity confirmed or escalated (PP-005).
2. Every URL public and on an allowed source type; LinkedIn read only under PP-002 (PP-001, PP-002, PP-003).
3. Nothing sensitive, family or religious anywhere on the card (PP-007, PP-026, PP-029, PP-030).
4. Every field sourced or `unknown`; `writes` always set (PP-009, PP-014).
5. Each hook: specific, sourced, about work, ≤ 90 days, passes the creepiness test, has a reason (PP-020, PP-024, PP-025).
6. `usable_hook_count` honest; flags set (PP-021, PP-022, PP-034).
7. Lead hooks differ between colleagues (PP-033).
8. Log complete (PP-039).

## Conflicts and open points for the owner

| # | Topic | Source says | SOP / project says | What the playbook does | Decision needed |
|---|---|---|---|---|---|
| K1 | LinkedIn public-profile scrapers | LinkedIn's User Agreement applies to visitors too and bans scrapers and copying profiles ([S22] §1.2, §8.2) | SOP Tools: "Apify LinkedIn profile and post scrapers", reading public profiles without logging in | **Resolved by owner decision D1 (v1.1).** Risk accepted, same as B2. Unipile lookups through our own accounts at a modest pace first, Apify only as a fallback, under the switch `linkedin_profile_reading` (PP-002) | None. Channel Operator CO-057 still says sender accounts are for sending only and needs the same D1 update |
| K2 | Copywriter fallback for `writes` | Never be more casual than the person ([S4] CW-032) | Copywriter code defaults `writes` to "casual" when the card is silent | The Profiler always sets `writes`, `formal` when evidence is thin (PP-014) | Change the Copywriter fallback to `formal` |
| K3 | "A bad review" as a company moment | Sensitive findings can embarrass; Copywriter escalates them ([S4] CW-060) | SOP card lists "a bad review" under company moment | Recorded only as a pointer to the Proxy Researcher's finding, never a personal hook (PP-018, PP-026) | Confirm |
| K4 | KPI definition | Company moments are shared by colleagues | SOP: "two or more usable hooks" | Company-only cards count but are reported separately (`company_only_hooks` share) | Decide whether a usable card needs one person-level hook |
| K5 | PDPL status | Sources disagree on whether executive regulations are in force; consent exceptions known only from secondary summaries ([S19]–[S21]) | Compliance pack "UAE first: PDPL" | Strict reading: public professional data only, minimal fields, delete on request or objection | Legal review of profiling under the PDPL before scaling |
| K6 | 70% target with SME owners | 33 of the DubiCars signers were not on LinkedIn ([S1] worked example) | 70% of wave 1 | Honest counts; thin cards flagged | Expect the first campaign to miss 70% in owner-run industries; recalibrate after the first live measurement |
