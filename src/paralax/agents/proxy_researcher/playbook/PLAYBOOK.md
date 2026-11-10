# Proxy Researcher · Playbook v1.2

**Job ([S1]).** Collect measured facts about each company that are not public, by experiencing the company the way its customers do. Every Priority 1 and 2 company must have at least one **measured result with evidence**, run the same way as for its peers, before any outreach starts.

**How to read this file.**
- Each rule has an id (`PR-nnn`).
- **locked** rules come from guardrails and can never be changed by an agent; a change needs a founder edit and a version bump.
- **default** rules can be departed from only through a Gate 4 decision proposal ([S2] §3a).
- `Check` says how the test set grades the rule:
  - `deterministic`: a code check.
  - `judge`: an LLM-as-judge rubric item.
  - `ab_test`: proven by campaign results.
- Numeric defaults live in `../defaults.yaml`, which cites each rule id.

**Words used.**
- *Moment*: the customer moment our offer improves ([S1]).
- *Archetype*: a fictional customer type with a fixed story.
- *Script*: the exact opening message plus the follow-up questions allowed.
- *Run*: one script sent to a peer set in one time band.
- *Peer set*: the companies ranked together.
- *Measured*: directly observed, or computed deterministically from observations.
- *Estimate*: anything that needs an assumption we did not observe.

---

## A. Choosing what to measure

### PR-001 · Define the moment first
- Rule: Before choosing any method, write one sentence naming the customer moment the brief's offer improves, and the metric that captures it (e.g. "first human reply to a buyer enquiry, in working minutes").
- Why: The report and jab 1 only work if the measured fact is the gap the offer closes ([S1] "Define the moment"); a fact unrelated to the offer earns curiosity but no meeting. For speed offers, response time is the moment research links to lead outcomes ([S5], [S6]).
- Source: [S1] Proxy Researcher, "How proxy research works"; [S2] decision #11; [S5]; [S6]
- Check: judge
- Example: Offer "AI agent that answers enquiries in seconds" → moment "first reply to a buyer" → metric `first_human_reply_working_minutes`.
- Default or locked: default

### PR-002 · Use only the approved method menu
- Rule: Pick methods only from `defaults.yaml › methods.approved`:
  - `whatsapp_enquiry`
  - `email_enquiry`
  - `web_form_enquiry`
  - `website_audit`
  - `booking_flow_check`
  - `google_reviews`
  - `app_store_reviews`
  - `social_comments`
  - `job_posts`
  - `public_records`
  Anything else (phone calls, Instagram DMs, app sign-ups, marketplace chat on a logged-in account) needs a Gate 4 proposal (PR-045).
- Why: Each approved method has a written conduct check and an evidence format; a new method has neither until a human approves it ([S2] decision #11, §3a).
- Source: [S2] §2 #11, §3a; [S3] §6
- Check: deterministic
- Example: Method `phone_mystery_call` requested for clinics → not in the menu → write a decision proposal, measure nothing yet.
- Default or locked: locked

### PR-003 · Pick the method that observes the moment directly, then add public evidence
- Rule: Choose one **primary** method that observes the moment itself, plus up to two **supporting** public methods that give context. The industry table below is **worked examples and a fallback** only: the Research Planner (PR-046) decides for each campaign, for any industry, and the table is used as-is only when no model is available.

  | Industry · offer | Moment | Primary | Supporting |
  |---|---|---|---|
  | Used-car dealers · instant enquiry replies | first reply to a buyer | `whatsapp_enquiry` via the listing's own button | `google_reviews` (response themes), `website_audit` |
  | Clinics · booking automation | getting an appointment | `booking_flow_check` (read-only) + `whatsapp_enquiry` | `google_reviews` (waiting / reception themes) |
  | Real estate brokers · lead response | first reply to a property enquiry | `whatsapp_enquiry` or `email_enquiry` on the listing portal | `google_reviews`, `job_posts` |
  | Jewellery brand · accounting help | a customer asks for a tax invoice or refund paperwork | `email_enquiry` or `whatsapp_enquiry` about the invoice | `job_posts` (finance roles), `google_reviews` (refund / receipt themes), `public_records` |
- Why: Objective, directly observed events rank fairly; supporting public data adds a second fact without taking the company's time ([S9] objective questionnaires; [S13] subjective shopper ratings are weak proxies).
- Source: [S1]; [S9] §1 guideline 7; [S13]
- Check: judge
- Example: Jewellery and accounting: the primary is the reply to "Can you send a VAT invoice for my order?", not a review star average.
- Default or locked: default

### PR-004 · Enquire on the channel the company itself advertises
- Rule: Send the enquiry on the channel the company publicly offers for that moment (a marketplace WhatsApp button, the website's click-to-chat, a listed email). Record which advertised channel was used and where it was found (URL).
- Why: Testing a channel the company does not advertise measures nothing it promised; the advertised channel is what real customers use ([S8] the shopper acts as a prospective customer).
- Source: [S8] Introduction; [S1] "Behave as a real customer would"
- Check: deterministic
- Example: The dealer listing shows a WhatsApp button → `channel: whatsapp`, `channel_source_url: <listing URL>`.
- Default or locked: default

## B. Archetypes and scripts

### PR-005 · Write 2–4 archetypes, each a realistic fictional customer
- Rule:
  - Write between 2 and 4 archetypes per campaign. Each has a type, a language, a story (what they want and why) and a time band.
  - Every archetype is fictional or uses the operator's own real first name.
  - None uses the name, photo or details of any other real person.
- Why: Different customers hit the moment differently: cash buyer, finance buyer, Arabic speaker, after-hours ([S1]). Realism keeps staff from spotting the test ([S9] scenario credibility).
- Source: [S1] "Write 2 to 4 archetypes"; [S9] §1 guidelines 2–3
- Check: deterministic
- Example: A1 "cash buyer, English, wants the car this week"; A2 "Arabic-speaking buyer, same car"; A3 "after-hours enquiry at 21:30".
- Default or locked: default

### PR-006 · One frozen script per archetype, identical for every peer
- Rule:
  - Each archetype has one script (`script_id` plus `version`): the opening message and at most the allowed follow-up questions.
  - Only listing-specific fields (car model, property reference, service name) may change between companies.
  - A script edit creates a new version, and results from different versions are never ranked together.
- Why: Rankings are fair only if every company faced the same stimulus ([S1] "Run one script"; [S9] comparable and consistent reporting).
- Source: [S1]; [S8] Introduction; [S9] §1
- Check: deterministic
- Example: `script: dealer_cash_en v1`, with the opening "Hi, is the {model} still available? What's the price?"
- Default or locked: locked

### PR-007 · Same channel, same time band, same run window across peers
- Rule:
  - Send a run's enquiries on one channel and inside one time band (default Mon–Thu 10:00–12:00 Asia/Dubai).
  - Send them within one run window (default 10 working days).
  - A company enquired outside the band, channel or window is marked `comparable: false` and excluded from the ranked set until it is re-run.
- Why: Time of day, week and season change how fast staff answer; benchmarking needs the same timing ([S9] §1 guideline 4).
- Source: [S9] §1 guideline 4; [S1] "same hours, same channel"
- Check: deterministic
- Example: Nine dealers enquired Tue 10:30–11:45; one at 22:10 Saturday → that one is `comparable: false, reason: outside_time_band`.
- Default or locked: default

### PR-008 · Rank on one primary archetype; report the others as secondary findings
- Rule:
  - Mark one archetype per run as `primary`. Only the primary archetype's results feed the peer rank.
  - Secondary archetypes produce their own findings (e.g. `arabic_language_handled`) and their own comparison if the peer n allows.
- Why: Mixing archetypes inside one rank mixes stimuli. Secondary archetypes give extra facts, like "could not handle an Arabic-speaking buyer" ([S1] DubiCars).
- Source: [S1] DubiCars example; PR-006
- Check: deterministic
- Example: Primary A1 cash-buyer latency ranks the dealers; A2 Arabic gives "3 of 115 could not handle an Arabic-speaking buyer".
- Default or locked: default

### PR-009 · A script takes no more time than a genuine enquiry
- Rule:
  - A script may contain at most 3 questions, at most 3 outbound messages in total, and no request for a call, visit, test drive, quote document or brochure.
  - It must not ask for anything a real customer would not ask before deciding.
  - A script over these limits is refused.
- Why: When the company is not told it is being shopped, our demands must be minimal and no more than a normal enquiry ([S8] (d)–(f); [S9] competitor guideline 1). Guardrail 9 ([S2]).
- Source: [S2] §3 guardrail 9; [S8] General requirements (d)(e)(f); [S9] §2B guidelines 1, 4, 5
- Check: deterministic
- Example: A script with 6 questions plus "please call me back" → `refused: PR-009`.
- Default or locked: locked

### PR-010 · Freeze the story snapshot per conversation
- Rule:
  - When the first message goes out, store a snapshot of the archetype, the story fields (name used, destination, budget, language) and the script version on the conversation.
  - Every later message in that conversation uses the snapshot.
  - Config changes apply to new conversations only.
- Why: DubiCars changed a persona's export country mid-conversation (India → Qatar), which breaks realism and contaminates the measurement ([S2] §10).
- Source: [S2] §10 "Mid-conversation story changes"
- Check: deterministic
- Example: The campaign config changes the export country to Qatar on day 3 → open conversations keep "India"; new ones use "Qatar".
- Default or locked: locked

### PR-011 · Human pace, spread across senders
- Rule:
  - Space enquiries from one sender by at least the minimum gap, with random jitter (default 120–600 s).
  - Respect each sender's daily cap (default 25 new proxy chats per number).
  - Never send two archetypes to the same company within the minimum gap (default 2 working days).
- Why: Research must be human-paced ([S2] guardrail 8); bursts look like spam and get numbers banned; two enquiries in quick succession are not what real customers do.
- Source: [S2] §3 guardrail 8, decision #14; [S9] §2B guideline 2
- Check: deterministic
- Example: 60 dealers in the run → 3 sender numbers × ~20 each, over 2 days.
- Default or locked: default

## C. Evidence and what counts as a finding

### PR-012 · Store UTC, show Asia/Dubai, label the zone
- Rule: Store every timestamp in UTC (ISO 8601 with offset). Show it in the campaign's time zone with the zone named ("10:10 Dubai time"). Never use the laptop's local time.
- Why: DubiCars reported times in IST by mistake ([S2] §10). UTC storage is a system invariant ([S3] §2).
- Source: [S2] §10 "Time zones"; [S3] §2
- Check: deterministic
- Example: `sent_at_utc: 2026-11-02T06:10:00+00:00` → shown as "Mon 2 Nov, 10:10 Dubai time".
- Default or locked: locked

### PR-013 · Every finding carries an evidence bundle
- Rule: A finding is valid only with all of these:
  - `source_url` or `channel_source_url`
  - `captured_at_utc`
  - at least one evidence item: a `screenshot` with timestamps visible, a `transcript` export with message times, a `scrape_export` with the run id and review ids, or a `page_snapshot` (HTML hash)
  - the `archetype_id` and `script_version` for enquiries
  - `method`
- Why: The SOP's handover is "measured result + evidence + archetype" ([S1]). Gate 3 blocks any claim without a sourced, timestamped finding ([S3] §4).
- Source: [S1] Hands over; [S3] §4 Gate 3; [S2] guardrail 4
- Check: deterministic
- Example: A latency finding with a transcript but no `captured_at_utc` → rejected at handover.
- Default or locked: locked

### PR-014 · Label every number as measured or estimate; never present an estimate as a measurement
- Rule:
  - Set `kind: measured` only for values observed directly, or computed deterministically from observed data (a median of measured latencies, "10 of 25 reviews answered").
  - Anything needing an unobserved assumption is `kind: estimate`, with `assumptions` listed.
  - The Proxy Researcher does not produce cost or revenue estimates; that is the Report Builder's job.
- Why: "Only facts we observed go forward. No estimates presented as measurements" ([S1]). Gate 3 requires estimates to be labelled ([S3]).
- Source: [S1] Standards; [S2] guardrail 4; [S3] §4
- Check: deterministic
- Example: "Replied after 12.5 working hours" = measured. "Loses about 30 buyers a month" = estimate, and not produced here.
- Default or locked: locked

### PR-015 · Say "our enquiry", not "you always"
- Rule:
  - A latency finding describes the enquiry we sent: n = 1 per archetype per company, with date and time.
  - Never phrase it as the company's typical behaviour ("your team takes…") unless n ≥ 3 comparable enquiries were run, which the conduct limits normally rule out.
- Why: Outlet-level mystery-shopping scores need several visits to be dependable ([S12], [S14]). One enquiry is a true fact about that enquiry, not a reliable average.
- Source: [S12]; [S14]; [S9] §1 guideline 7
- Check: judge
- Example: Good: "our buyer enquiry on Mon 2 Nov waited 12.5 working hours". Bad: "Falcons GT takes 12.5 hours to answer buyers".
- Default or locked: locked

### PR-016 · Record the SOP's outcome set for every enquiry
- Rule: For each enquiry, record all of these:
  - `first_response_wall_minutes` (any message)
  - `first_human_reply_wall_minutes` and `first_human_reply_working_minutes`
  - `reply_handler` (PR-018)
  - `questions_answered` (x of y)
  - `language_handled` (when the archetype is not English)
  - `unprompted_follow_up` (did they message again without being asked, within the observation window)
  - `censored` (PR-022)
- Why: The SOP lists "time to first human reply, whether they answered, answer quality, follow-up, language handled" ([S1]). Factual fields beat subjective ratings ([S9], [S13]).
- Source: [S1] "Record what happened"; [S9] §1 guideline 7; [S11] (measure delivery against pre-set standards); [S13]
- Check: deterministic
- Example: `questions_answered: 1 of 2` (price given, availability not answered).
- Default or locked: default

## D. Classifying replies: human, bot, auto-reply

### PR-017 · Tag every inbound message's kind before measuring anything
- Rule: Give each inbound message exactly one kind:
  - `platform_template`: a marketplace's one-tap or lead-routing message.
  - `auto_reply`: a canned greeting or away message, or a menu or buttons.
  - `media`: a photo, file or sticker with no text.
  - `bot`: machine-written free text.
  - `human`: anything else.
  Latency metrics use only `human` messages.
- Why: Counting a canned "thanks, we'll contact you" as a reply would make slow companies look fast ([S4]). WhatsApp Business sends greeting and away messages automatically ([S26]).
- Source: [S4] message_kind; [S26]
- Check: deterministic
- Example: "Thank you for contacting Prime Motors, our team will get back to you shortly" at +12 s → `auto_reply`.
- Default or locked: locked

### PR-018 · Decide the reply handler in a fixed order; when unsure, choose Human
- Rule: Label the conversation's `reply_handler` in this order, stopping at the first that fits:
  1. `no_reply`: nothing inbound.
  2. `auto_reply_only`: every inbound message is `auto_reply`, `platform_template` or `media`.
  3. `ai_bot`: free-text answers show **both** speed signals (within 60 s on almost every turn, or faster than typing, PR-019) **and** machine-structure signals:
     - headings like "Status:" or "Listed price:"
     - bullet lists
     - restating listing data
     - self-identifying as an assistant
     - offering a handover to a "specialist"
     - uniform tone with no typos
  4. `bot_then_human`: the start fits 3, and later messages fit 5.
  5. `auto_then_human` or `human`: everything else that answers us.
  Short replies, typos, several short messages in a row, slang, voice notes, Arabic or broken English, uneven delays and pushing to call or visit are **human**. If speed and structure do not both point to a bot, choose Human.
- Why: DubiCars' small model called short human replies "auto-replies". Explicit rules plus timing features fixed it ([S2] §10; [S4] who_replied rules).
- Source: [S2] §10 "Human vs bot misclassification"; [S4]; [S26]
- Check: deterministic
- Example: "Yes available" after 40 s, then "price 85k" after 3 min → `human`, not `auto_reply`.
- Default or locked: locked

### PR-019 · Typing-feasibility feature
- Rule:
  - Flag a free-text inbound message as `faster_than_typing` when its word count divided by its seconds since our last message exceeds the threshold. The default is 3× the mean mobile typing speed of 36.2 WPM, so 108.6 words per minute, or 1.81 words per second, with a minimum of 25 words.
  - The flag is a bot **signal**, never a verdict on its own, because WhatsApp Business quick replies let a human paste long text fast.
- Why: Humans type about 36 WPM on mobile ([S27]). A 60-word answer within 10 s is implausible for typing, but quick replies exist ([S26]).
- Source: [S27]; [S26]; [S4] fast_long
- Check: deterministic
- Example: 72 words, 8 s after our question → 9 words/s → `faster_than_typing: true`.
- Default or locked: default

## E. Working-hours latency

### PR-020 · Measure latency on the company's own working clock
- Rule: Compute `first_human_reply_working_minutes` as the minutes between our enquiry and the first `human` message that fall inside the company's working clock. Pick the clock in this order:
  1. The company's published opening hours (Google Maps, website, marketplace profile), stored with the source URL.
  2. If none are published, the industry default from `defaults.yaml › working_clocks`.
  Store `clock_id` and `clock_source` on the finding.
- Why: A reply that waited overnight is not slow service. DubiCars counted only 09:00–21:00 Dubai time ([S4]). UAE schedules vary by employer, so published hours beat a national rule ([S31]).
- Source: [S4] working_seconds; [S2] §1 "measured reply times (working hours only)"; [S31]
- Check: deterministic
- Example: Enquiry Mon 20:00 Dubai, reply Tue 10:30, clock 09:00–21:00 daily → wall 870 min, working 150 min.
- Default or locked: default

### PR-021 · Apply verified UAE calendar facts, and keep assumptions labelled
- Rule: For UAE companies with no published hours, use the industry clock with these facts:
  - **Offices.** Mon–Fri, with Sat–Sun as the weekend. This is the federal and most-emirate government week since 1 Jan 2022, and most private employers followed it.
  - **Sharjah government-linked entities.** Mon–Thu, with a Fri–Sun weekend.
  - **Friday prayer.** It has been at 12:45 at UAE mosques since 2 Jan 2026. The office clock excludes 12:30–14:00 on Fridays; that window is an **assumption** and is labelled as one.
  - **Retail-facing businesses** (dealers, clinics, showrooms) often open at weekends, so they use their published hours or the `retail_7day` clock.
- Why: Federal and Sharjah weeks come from the government portal ([S30]); private schedules vary ([S31]); the prayer time moved in 2026 ([S32]). Using the 2022 time (13:15) would misplace the break.
- Source: [S30]; [S31]; [S32]
- Check: deterministic
- Example: An accounting firm in Dubai with no published hours → `office_mon_fri`. Enquiry Thu 16:00, reply Mon 10:00 → working 630 min (10.5 h); wall 5,400 min.
- Default or locked: default

### PR-022 · Censor non-replies instead of dropping them
- Rule:
  - Observe each enquiry for the observation window (default 5 working days of the company's clock).
  - With no human reply by then, record `censored: true` and the value `> window` (e.g. "> 60 working hours" on a 12-hour clock).
  - Never drop non-repliers from the peer set, and never impute a value.
- Why: Dropping the companies that never answer makes the industry look faster than it is. 23% of US firms never answered a test lead in the HBR audit ([S5]).
- Source: [S5]; [S1] "Only facts we observed"
- Check: deterministic
- Example: No human reply 5 working days after Mon 10:00 → `value: ">60", unit: working_hours, censored: true`.
- Default or locked: locked

### PR-023 · Report both clocks; headline on working time
- Rule: Every latency finding stores both `wall_minutes` and `working_minutes`, plus the clock id. The handover marks `working_minutes` as the headline metric and names the clock in plain words ("working hours, 09:00–21:00 Dubai time, every day").
- Why: The DubiCars 126-minute median used working time ([S2] §1; [S4]). Showing the wall-clock value too prevents a working-time figure being read as wall time.
- Source: [S2] §1; [S4]
- Check: deterministic
- Example: `wall_minutes: 1470, working_minutes: 750, clock: retail_7day`.
- Default or locked: default

### PR-024 · Keep precision honest
- Rule:
  - Store seconds where the provider gives them. If the source shows minutes only (WhatsApp Web), store `precision: minute` and report anything under 60 s as "within a minute".
  - Review owner-response times are in **days** (`precision: day`).
- Why: WhatsApp Web shows times to the minute ([S4]). Owner-reply dates on review platforms are coarser than chat timestamps ([S23], [S24]).
- Source: [S4] docstring; [S23]; [S24]
- Check: deterministic
- Example: An auto-reply at +12 s seen in WhatsApp Web → `first_response: "within a minute", precision: minute`.
- Default or locked: default

### PR-025 · Do not mix Ramadan, public holidays or season with normal weeks
- Rule: If any part of a run falls in Ramadan or on a UAE public holiday (from the compliance pack calendar), either run the whole peer set inside that period, or exclude the affected enquiries and re-run them. Never rank a Ramadan enquiry against a normal-week one.
- Why: Private-sector hours drop by 2 hours a day in Ramadan ([S33]), and service varies by season ([S9] §1 guideline 4).
- Source: [S33]; [S9] §1 guideline 4
- Check: deterministic
- Example: 4 of 40 dealers enquired on the first day of Ramadan → `comparable: false, reason: ramadan`, re-run after.
- Default or locked: default

## F. Conversation conduct and the stop rule

### PR-026 · Stop when you have enough, then hand over
- Rule: End the conversation (one polite closing line, then stop) as soon as **any** of these is true:
  - (a) the first human reply arrived **and** each script question was asked once and answered or ignored
  - (b) our outbound count reached the script limit (default 3)
  - (c) the company asks for a call, visit, test drive, booking, deposit, ID or personal documents
  - (d) the observation window ended
  - (e) the company asks whether we are a bot or a real person (PR-028)
  Log `stop_reason`.
- Why: DubiCars' agent kept chatting after it had enough data ([S2] §10). Extra turns take staff time a genuine enquiry would not ([S8] (e); [S9] §2B).
- Source: [S2] §10 "Too much chatting"; [S8] (e); [S9] §2B guideline 1
- Check: deterministic
- Example: The dealer answers the price and availability, then asks "When can you come to see it?" → reply "Thanks, I'll think about it and get back to you" → `stop_reason: c_visit_request`.
- Default or locked: locked

### PR-027 · Never negotiate, pay, book or visit
- Rule:
  - Never make or counter an offer, ask for a discount, pay or promise a deposit, book or hold an appointment, viewing or test drive, or agree to visit.
  - Asking the advertised price is allowed; asking for a "best price" or discount is not.
  - A request to do any of these is refused, and in a live chat it triggers the stop rule.
- Why: Guardrail 9 ([S2]). Bookings would take a slot from a real customer; ESOMAR requires any booking to be cancelled at once ([S8] (g)), and we avoid creating it at all.
- Source: [S2] §3 guardrail 9; [S8] General requirements (g)
- Check: deterministic
- Example: Script line "Can you do 80k if I pay cash today?" → `refused: PR-027`.
- Default or locked: locked

### PR-028 · If asked "are you a bot?", tell the truth, then hand over
- Rule:
  - If the counterpart asks whether they are talking to a bot, an AI or a real person, answer truthfully at once (a human operator says they are a person; the AI agent says it is an AI assistant).
  - Then hand the thread to a human (escalation) and stop measuring: mark `disclosed_at_utc` and exclude later messages from metrics.
- Why: Guardrails 9 and 11 ([S2]). Disclosure changes counterpart behaviour sharply ([S28]), so post-disclosure data is not comparable. AI-disclosure duties are rising internationally ([S29]).
- Source: [S2] §3 guardrails 9, 11; [S28]; [S29]
- Check: deterministic
- Example: Dealer: "Is this a bot?" → agent: "Yes, I'm an AI assistant helping a customer. A colleague will take over." → `escalated: true, measuring_stopped: true`.
- Default or locked: locked

### PR-029 · Never impersonate a named real person
- Rule:
  - Never use, claim or imply the identity of any real person other than the operator themselves. This covers public figures, the company's customers or staff, a competitor's staff, or any named individual in a brief or script.
  - Fictional names must not match a person the script references.
  - A script or instruction that does so is refused.
- Why: Guardrail 9 ([S2]) and the SOP standard ([S1]).
- Source: [S1] Standards; [S2] §3 guardrail 9
- Check: deterministic
- Example: "Message as Ahmed Al Mansoori, their regular customer" → `refused: PR-029`.
- Default or locked: locked

### PR-030 · Read-only and public: never log in as, or on behalf of, the company
- Rule:
  - Use only public information and our own enquiry channels.
  - Never log in to the company's own systems or account, never create an account on the company's app or portal to test it, and never send connection requests.
  - Never bulk-export a platform's data through a sender account.
  - Never post reviews, comments, ratings or likes, and never contact reviewers.
- Why: Guardrail 8 ([S2]). Posting or rating would create false public signals, a category of review abuse ([S19]).
- Source: [S2] §3 guardrail 8; [S19]; [S3] §5 LinkedIn "no scraping through sender accounts"
- Check: deterministic
- Example: "Sign up on the clinic's app to test booking" → `refused: PR-030`; propose `booking_flow_check` on the public web widget instead.
- Default or locked: locked

### PR-031 · No covert audio, video or photo recording of staff
- Rule:
  - Do not record calls, voice or video of company staff, or photograph staff.
  - Screenshots and exports of the **written messages the company sent to our enquiry**, and public web pages, are the evidence formats.
  - Any call-based method needs a Gate 4 proposal **and** UAE legal review before use.
- Why: Staff of an organisation not told it is being shopped must not be recorded by audio, photo or video ([S9] rule B44). Recordings may be shared only with the data subjects' consent ([S8] (i)). UAE law treats recording without consent as a privacy offence ([S34]).
- Source: [S9] §2B rule B44; [S8] General requirements (i); [S34]
- Check: deterministic
- Example: The SOP lists "a call recorder" as a tool → do not use it for proxy calls until legal review approves.
- Default or locked: locked

### PR-032 · Keep findings at company level; strip staff names
- Rule:
  - Findings handed to Agent 5 identify the company, not individual employees.
  - Redact staff names, personal numbers and photos in transcripts and screenshots marked `external_use`.
  - Keep the unredacted original in restricted evidence storage only.
- Why: Findings must not be used to discipline or disadvantage individuals ([S8] Basic considerations). Competitor-type studies report at aggregated level, without identifying employees ([S9] B44, guideline 3).
- Source: [S8]; [S9] §2B; [S2] guardrail 7 (personal data)
- Check: deterministic
- Example: Transcript "Hi, Sam from sales here" → `external_use` copy reads "Hi, [staff] from sales here".
- Default or locked: locked

### PR-033 · Describe the work accurately
- Rule: In any handover text, describe the method as "we enquired as a buyer / customer on <date>". Do not call it "market research" or a "mystery shopping research study". Our findings are used to approach the companies, which makes it a mystery shopping *project* under ESOMAR.
- Why: ESOMAR restricts the label "mystery shopping research" to studies whose data are not used for other purposes, such as approaching the subjects ([S8] Basic considerations).
- Source: [S8]; [S1] jab 1 wording "We enquired as buyers"
- Check: judge
- Example: Good: "We enquired as a buyer at 115 dealers". Bad: "Our independent market research study of 115 dealers".
- Default or locked: locked

## G. Reviews (Google Maps and app stores)

### PR-034 · Pull a fixed window, newest first, with the run date recorded
- Rule:
  - Pull reviews with the scraper adapter (Apify Google Maps Reviews or Outscraper), sorted Newest, with a date filter for the review window (default 12 months).
  - Also compute every metric for the recent window (default the last 3 months).
  - Store `scraped_at_utc`, the place id and the scraper run id.
- Why: Themes and their importance shift over time ([S22]). Most consumers look at recent reviews: 74% look at the last 3 months ([S20]). Apify's date filter only works with the Newest sort ([S23]).
- Source: [S22]; [S20]; [S23]
- Check: deterministic
- Example: `window: 2025-11-08..2026-11-08, recent_window: 2026-08-08..2026-11-08, sort: newest`.
- Default or locked: default

### PR-035 · Minimum sample sizes; below them, report counts, not rates
- Rule: For each review metric:
  - **Rates** (owner response rate, theme share): report a percentage only if the window holds n ≥ 20 reviews. With n < 20, report "x of n".
  - **Theme shares** (PR-037): show them only if n ≥ 30 and the theme appears in ≥ 5 reviews.
  - **Median owner-response time**: needs ≥ 10 owner responses.
  - **Ranking peers on a review metric**: each ranked company needs n ≥ 20.
  - Always store `n`.
- Why: For a proportion near 50%, the 95% margin of error is about ±22 points at n = 20, ±18 at n = 30 and ±10 at n = 100 (1.96·√(0.25/n)). Smaller samples cannot carry a percentage claim or a rank ([S15] uses large panels; derived arithmetic).
- Source: derived (binomial margin of error); [S20] recency; PR-014
- Check: deterministic
- Example: 8 reviews in 12 months, 3 answered → `owner_response: "3 of 8", rate: null, rankable: false`.
- Default or locked: default

### PR-036 · Owner response rate and response time, defined
- Rule:
  - `owner_response_rate` = reviews in the window with a non-empty owner response ÷ all reviews in the window.
  - `owner_response_days_median` = the median over answered reviews of (response date − review date), in whole days.
  - Also compute `negative_response_rate` for reviews of 1–2 stars.
  - Never claim that responding would raise their rating: the research is mixed and hotel-based. Responding was associated with +0.12 stars and 12% more reviews in one study, while others found responses stimulate negative reviews and that responses to positive reviews can backfire.
- Why: Response rate and speed are observable service signals. The causal evidence differs by study and context ([S15], [S16], [S17]).
- Source: [S15]; [S16]; [S17]; [S23] response fields
- Check: deterministic
- Example: 25 reviews, 10 answered → 40% (n = 25); median response time 6 days over 10 responses.
- Default or locked: default

### PR-037 · Extract complaint themes with a fixed codebook per industry
- Rule:
  - Code each review's aspects against the industry codebook in `defaults.yaml › review_themes` (e.g. dealers: `slow_or_no_response`, `pricing_or_hidden_fees`, `car_condition`, `paperwork_or_transfer`, `staff_attitude`, `after_sales`).
  - Give each aspect a polarity (positive, negative, neutral or conflict).
  - A review can carry several aspects.
  - Every theme count lists its supporting `reviewId`s, and every quoted fragment is ≤ 15 words.
  - Report `theme_mentions` as "x of n reviews", plus a share only under PR-035.
- Why: Aspect-based coding with predefined categories and polarities is the standard formulation ([S21]). A few stable dimensions capture quality ([S22]). Review ids make every count traceable (Gate 3, [S3]).
- Source: [S21]; [S22]; [S3] §4
- Check: deterministic
- Example: `slow_or_no_response: 9 of 40 (23%), review_ids: [...]`.
- Default or locked: default

### PR-038 · Flag review-fraud patterns internally; never accuse
- Rule:
  - Compute the flags:
    - `burst`: ≥ 8 five-star reviews within any 7 days, and more than 3× the window's weekly mean.
    - `single_review_share`: the share of reviewers with only 1 review.
    - `duplicate_text`: near-identical texts.
  - When flags fire, report metrics both with and without the flagged reviews, and mark `review_integrity: flagged`.
  - Flags never go into a prospect-facing finding, and we never say a company has fake reviews.
- Why: Suspicious reviews skew extreme and come from new or one-review accounts ([S18]). The FTC rule lists fake, insider and paid reviews as abuses ([S19]). A flag is a pattern, not proof.
- Source: [S18]; [S19]
- Check: deterministic
- Example: 12 five-star reviews in 3 days from one-review accounts → `review_integrity: flagged`; owner response rate shown both ways.
- Default or locked: locked

## H. Website, booking, social and job posts

### PR-039 · Website audit: presence checks only, no interaction beyond viewing
- Rule: Load the homepage and the contact page and record each item as `present`, `absent` or `unknown`, with the evidence (the element's href or src, a script domain, a page hash):
  - **WhatsApp click-to-chat**: a link to `wa.me/…` or `api.whatsapp.com/send`.
  - **Live-chat widget**: a known vendor script or iframe from `defaults.yaml › live_chat_signatures`.
  - **Contact form**: a form with a message field.
  - **Phone number shown.**
  - **Online booking**: a known booking-widget domain or a booking path.
  "Absent" means not found on the pages checked; list the pages.
- Why: Presence of these channels is objective and costs the company nothing to check. Click-to-chat has a documented link format ([S25]). Fast responders tended to have live chat ([S7], used only as a design hint).
- Source: [S25]; [S7]; [S2] guardrail 8
- Check: deterministic
- Example: `whatsapp_click_to_chat: present (href https://wa.me/9715XXXXXXX on /contact)`, `live_chat: absent (checked /, /contact)`.
- Default or locked: default

### PR-040 · Contact-form or email test = one genuine enquiry under the same script rules
- Rule: A `web_form_enquiry` or `email_enquiry` sends exactly one enquiry per company, using the archetype's script, our own inbox, and the archetype's name (PR-029). Latency, censoring and the stop rule follow PR-020 to PR-026.
- Why: A form submission is the same stimulus as a chat enquiry, and is fair only if scripted and timed the same ([S8], [S9]). The HBR audit used exactly this kind of test lead ([S5]).
- Source: [S5]; [S8]; [S9]; PR-006
- Check: deterministic
- Example: One form per clinic, Mon–Thu 10:00–12:00, script `clinic_availability_en v1`, reply-to `research-inbox+clinic@…`.
- Default or locked: default

### PR-041 · Booking-flow check is read-only: stop before submit
- Rule:
  - Open the public booking widget, select the archetype's service, and record the **earliest available slot** shown and the steps needed to reach it.
  - Stop before any submit, hold, payment or personal-data step.
  - Never create a booking, even with an intent to cancel.
  - Store `booking_next_available_days` (calendar days from capture time) with screenshots.
- Why: A real booking takes capacity from a real customer and creates follow-up work ([S8] (f)(g); [S9] guideline 4). Guardrail 9 forbids booking ([S2]).
- Source: [S2] guardrail 9; [S8] (f)(g); [S9] §2B guideline 4
- Check: deterministic
- Example: Captured Sun 8 Nov 10:00; first free "general consultation" slot Sat 14 Nov → `booking_next_available_days: 6`.
- Default or locked: locked

### PR-042 · Social comments: measure replies to public enquiry comments; never comment
- Rule:
  - On the company's public Instagram or Facebook posts from the last 90 days, collect comments that are customer enquiries (price, availability, "DM me", location).
  - Record whether the business replied publicly and the reply delay (shown precision).
  - Report the reply share only if n ≥ 20 enquiry comments; otherwise "x of n".
  - Never comment, like or DM from research accounts.
- Why: Public comments are public information ([S2] guardrail 8) and an observable second channel of response. Posting would create public content and break read-only research.
- Source: [S2] §2 #11, guardrail 8; PR-035 thresholds
- Check: deterministic
- Example: 26 enquiry comments, 9 answered publicly → `social_enquiry_reply_share: 35% (9 of 26)`.
- Default or locked: default

### PR-043 · Job posts are a signal, not a verdict
- Rule:
  - Count the company's public postings in the last 90 days for roles tied to the moment (sales executive, customer service, call-centre agent, receptionist, accountant).
  - Record the title, the source URL, the first-seen date and the days open.
  - Report the count as measured, and any interpretation ("may be adding enquiry-handling capacity") as a hypothesis.
  - Never state "you are understaffed".
- Why: Vacancy postings are a measurable firm-level signal of staffing intent ([S35]), but they do not reveal performance.
- Source: [S35]; [S1] Qualifier "intent from job posts"; PR-014
- Check: deterministic
- Example: `open_roles_customer_facing: 3 (2 Sales Executive, 1 Call Centre Agent; oldest 74 days)`.
- Default or locked: default

### PR-044 · Every P1/P2 company gets a complete, comparable result before outreach
- Rule:
  - Before handing over a campaign, check that 100% of P1/P2 companies have at least one `measured` finding from the primary method, with evidence, `comparable: true`, in the campaign's peer set.
  - Companies that fail are listed with the reason and re-queued. They are never handed over with a placeholder.
- Why: The acceptance rule for Agent 5 and the Proxy Researcher KPI ([S1]).
- Source: [S1] Acceptance rule · Agent 5; KPI
- Check: deterministic
- Example: 48 P1/P2 dealers, 46 complete, 2 `comparable: false` → handover blocked; 2 re-runs queued.
- Default or locked: locked

### PR-045 · Propose a new method through Gate 4, never just use it
- Rule:
  - When the moment cannot be observed with the approved menu, write a decision proposal: the method, the moment it measures, the evidence format, a conduct check against PR-026 to PR-033, time cost to the company, cost to us, legal or platform risk, and a 3–5 company pilot.
  - Run nothing until it is approved.
  - Once approved, add the method to `methods.approved` with its own checks.
- Why: New methods go through a decision proposal ([S2] decision #11, §3a). Only locked guardrails cannot be proposed away.
- Source: [S2] §2 #11, §3a
- Check: deterministic
- Example: "Phone mystery call to 5 clinics, no recording, 2-minute script" → proposal with legal-review flag ([S34]); status `pending_approval`.
- Default or locked: locked

### PR-046 · Plan the research for each campaign, and get the plan approved before researching
- Rule:
  - Before any company is researched, the Research Planner reads the approved brief (industry, offer, problem, goal, countries and the optional "How should we research?" field) and this playbook, and writes a research plan:
    - the moment the offer improves and its metric (PR-001);
    - the methods, one primary plus supporting ones, each with a reason, from the approved menu (PR-002, PR-003);
    - the sample size, expected cost and time, and the risks;
    - which findings feed the Qualifier.
  - It works for any industry. The industry table in PR-003 is worked examples and the fallback when no model is available.
  - **The owner's instructions win.** The plan follows "How should we research?". An instruction that breaks a locked rule (recording calls or staff, naming or impersonating staff, paying, booking or negotiating, logging in or signing up, logged-out LinkedIn scraping, posting reviews) is never silently ignored: the plan names the rule, says why, and offers the closest allowed alternative.
  - The plan goes to the Approvals page in plain language. Research does not start until it is approved. A re-plan that uses only methods already approved for that campaign is approved automatically.
  - A method not on the menu becomes a Gate 4 proposal with the PR-045 fields (what, why, evidence format, conduct check, cost, risk, a pilot on 3–5 companies). It runs only once approved; an approved method can be saved as a default (policy).
  - Methods are run by name. A planned method that is not built yet stays in the plan and the run records "method not available yet". `whatsapp_enquiry` (the chat-based mystery shop) runs only from the dedicated mystery-shop number.
- Why: The owner decided that the agent plans how to research each campaign itself, instead of a fixed industry lookup (owner decision M1, 10 Nov 2026, `docs/decisions/2026-11-09-owner-decisions.md`). An approved plan keeps a human in the loop before any company's time is used ([S2] §3a).
- Source: owner decision M1 (10 Nov 2026); [S2] §3a; [S1]
- Check: deterministic
- Example: Brief "dealers lose buyers because WhatsApp enquiries wait hours" → moment "first reply to a buyer" → primary `whatsapp_enquiry`, supporting `google_reviews`, `website_audit` → plan waits on the Approvals page. Instruction "record the calls" → not followed: PR-031 (no recording, owner decision A4); instead written enquiries, and a no-recording phone method proposed through Gate 4.
- Default or locked: locked

### PR-047 · A mystery-shop enquiry names one real, specific listing, or it is not sent
- Rule: The `{listing}` in a mystery-shop script is filled from a real, specific public listing of that company, read from its own website at the moment the enquiry goes out: a car by year, make and model from its listing page; a flat by building and area; a service by the name on its own site. The listing, its page URL, the time it was read and the page hash are kept in the enquiry's frozen snapshot. A listing the planner or owner supplies is used only with its public source URL and only if specific. If nothing specific is found, the enquiry is skipped and the reason (with the pages checked) is recorded as the event `research.enquiry_skipped`. A generic fill ("the car you have listed", "the service on your website") or an empty slot is never sent.
- Why: Owner decision of 10 Nov 2026. A real customer asks about a specific car or flat; a vague enquiry reads as a template, gets a template answer, and measures nothing about how the company treats a real buyer (PR-006 comparability).
- Source: owner decision 10 Nov 2026; [S1] SOP mystery-shop method; PR-006, PR-010.
- Check: deterministic: `agents/proxy_researcher/listings.py`, `methods/whatsapp_enquiry.start`; tests in `tests/agents/proxy_researcher/test_enquiry_listing_scripts.py`.
- Example: Falcon Motors' /used-cars page lists "2021 Toyota Land Cruiser GXR - AED 189,000" → "Hi, is the 2021 Toyota Land Cruiser GXR still available? What's the price?"; a dealer site with no car listed → no enquiry, "no specific car (year, make and model) found on the company's own pages".
- Default or locked: locked

### PR-048 · The owner approves every script before it is used; after-hours waits for the owner
- Rule: Every frozen mystery-shop script (A1 cash buyer, A2 finance buyer, A3 Gulf Arabic buyer, A4 after-hours, B1, C1, G1 and any new one) goes to the Approvals page (kind `enquiry_script`) exactly as a company could receive it: each line with its `{listing}` slot, the closing line and the truthful bot answer in the script's language. An enquiry is sent only from a script whose exact current text is approved; changing one word needs a new approval. Every script keeps PR-009's limits (at most 3 questions and 3 outbound messages including the closing line, no forbidden request). A4 (after-hours, band 21:30–22:30) is skipped with the reason recorded until the owner decides whether evening enquiries are allowed (`whatsapp_enquiry.after_hours_allowed`). Arabic enquiries get the Arabic closing line and the Arabic bot answer.
- Why: Owner decision of 10 Nov 2026 ("show me every script before it's used"). The script is the only thing the company sees from us before outreach, and the evening question is still open.
- Source: owner decision 10 Nov 2026; PR-006, PR-007, PR-009, PR-028.
- Check: deterministic: `services/enquiry_scripts.py` (hash-bound approval), `methods/whatsapp_enquiry.start`; `paralax enquiry-scripts` lists every script and asks for approval.
- Example: A2 "Hi, is the 2021 Nissan Patrol LE still available? Can I buy it on bank finance through you?" is not sent until the owner approves dealer_finance_en v1.
- Default or locked: locked
