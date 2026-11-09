# Contact Finder (Agent 7): playbook v1.3

**Job ([S1]).** Get a verified contact detail for every person, on every channel in the channel plan.

**Receives.** The buyer map from Agent 3 and the channel plan from Agent 6.

**Hands over.** Per person and per channel: the detail, its source, and Verified or Not verified.

**Acceptance rule (Agent 10).** Only verified details are handed over; nothing unverified is ever sent to ([S1]).

**KPI.** The share of wave 1 people with at least one verified detail on their primary channel. Starting target **80%** ([S1]).

**How to read this file**
- Rule blocks follow the Qualifier and Copywriter playbooks: Rule, Why, Source, Check, Example, Default or locked.
  - `locked`: a guardrail or owner decision; enforced in code (`domain/contacts.py`, `adapters/capabilities/email_verifier.py`, the send gates). It cannot be changed or proposed by the agent.
  - `default`: it changes only through a Gate 4 decision proposal ([S2 §3a]).
  - `Check`: `deterministic` (a code or test-set hard check), `judge` (LLM judge with `testset/rubric.yaml`), `ab_test` (settled only by live results).
- Numbers live in `../defaults.yaml`. Sources are in `SOURCES.md`.
- **Vendor claims are labelled as vendor claims.** Prices were read on 9 Nov 2026 and must be re-checked on the vendor's page the day a cost proposal is written (CF-035).

**What "verified" means (SOP table [S1], changed by owner decisions D4 and D5 [S3])**

| Channel | Verified when |
|---|---|
| Email | passes a bounce check (NeverBounce or ZeroBounce) and is not a catch-all where avoidable |
| WhatsApp / mobile | live on WhatsApp, **and** the number comes from a source tied to the person or their company (their own publication, website, Google listing, LinkedIn, a listing site, or a contact vendor). A matching profile name raises confidence (0.9, else 0.75); a different or missing name never blocks (D4, CF-023). This replaces the SOP's "name or photo matches". |
| Phone | answered or confirmed by a recorded source, and belongs to the person, not a switchboard |
| LinkedIn | the current company matches. Activity in the last 90 days is recorded when it can be seen; activity that can't be checked is `unknown` and does not block. Only activity known to be older than 90 days makes it risky (D5, CF-029). |

**Owner decisions of 9 Nov 2026, part 2 ([S3]), as applied in v1.1**
- D1: reading LinkedIn profiles is an accepted risk. Unipile lookups first, Apify only as a fallback, under the per-campaign switch `linkedin_profile_reading` (CF-030).
- D2: cold WhatsApp stays, with UAE Cabinet Resolution 56/2024's rules applied as if they apply: allowed hours and an opt-out in every message (send gates), and any do-not-call list we can access (CF-045). Pending legal review.
- D3: vendor contact data is an accepted PDPL risk. Business details first; personal emails and mobiles are allowed (CF-015, CF-043). Source and date on every contact (CF-044). Deletion requests honoured on every channel at once (CF-040).
- D4: a verified WhatsApp number = live + a tied source; the name only sets confidence (CF-023).
- D5: LinkedIn activity that can't be checked is unknown, not failed (CF-029).

**What the research says, in one box**
- An SMTP server's "250 OK" to `RCPT TO` does not prove a mailbox exists: some servers verify recipients only after the message is received [S5 §3.3], and VRFY is often disabled [S5 §7.3]. Temporary 4xx replies, including greylisting, mean "try later", not "invalid" [S5 §4.2.1][S6].
- Catch-all (accept-all) domains cannot be verified by probing. Vendor data puts them at **20%** of 239,431 probed domains (BounceZero, 2026) [S18] and **38%** (Hunter, 2,572 addresses) [S17]; in Hunter's test, 100 accept-all addresses bounced **27%** vs **1%** for 100 valid ones [S17]. No independent study exists.
- There is **no peer-reviewed error rate** for guessing email patterns. Vendor pattern shares vary by company size: first@ for 71% of 1–10-person companies, first.last@ for 48–56% of large ones (Interseller 2019, via Prospeo) [S21].
- The only citable "under 2%" bounce figure is Amazon SES's (review at 5%, possible pause at 10%) [S25]. Google and Yahoo set spam-rate limits (under 0.3%) but no bounce number [S23][S24].
- Unipile documents a WhatsApp check: `GET /users/{number}@s.whatsapp.net` returns the name, profile picture and `is_business` [S33][S34]. What it returns for a number not on WhatsApp is **not documented**.
- LinkedIn has **no public last-active field** [S49][S50]. Activity is readable only from dated posts [S35]; the Activity section is hidden after 360 days without activity [S51].
- UAE PDPL has **no legitimate-interests basis**; processing needs consent or a listed exception, one of which is data the person made public [S26][S27][S28]. Purpose limitation, minimisation and storage limitation are in Art. 5. The Executive Regulations were still not issued in mid-2026 [S30].

---

## A. Core rules

### CF-001 · Verified contacts only
- Rule: A contact point is handed over, and can be sent to, only when its `verification` is `verified`. `risky`, `failed` and `unverified` details are stored for the record but never handed to Agent 10.
- Why: "Verified contacts only" is a hard guardrail and Agent 10's acceptance rule. Unverified sends cause bounces, wrong-person messages and account damage.
- Source: [S1 acceptance rule], [S2 §3 guardrail 6; §3a "messaging an unverified contact" is blocked], [S4 `email_verifier.is_verified`]
- Check: deterministic (`C01_only_verified_handed_over`)
- Example: Email `risky` (catch-all) + WhatsApp `verified` → only the WhatsApp detail goes to Agent 10.
- Default or locked: **locked**

### CF-002 · One channel's verification never transfers to another
- Rule: Verify each channel by its own standard (table above). A verified email does not verify a phone. A mobile from a "verified" vendor record is not a verified WhatsApp until it passes CF-022 and CF-023. "Verified" in a vendor's UI is never our `verified` (CF-036).
- Why: Each channel fails differently: a mailbox can be live while the mobile belongs to someone else. The SOP's dealer note, "a verified mobile is a verified WhatsApp", is read as: once a mobile has passed the WhatsApp check, it serves both (CHANGELOG 1).
- Source: [S1 verified table; dealer example]
- Check: deterministic (`C02_per_channel_verification`)
- Example: Lusha returns a mobile marked "verified" → `unverified` until the Unipile lookup shows it live (CF-022) and its source passes the tie check (CF-023).
- Default or locked: **locked**

### CF-003 · Work the channel plan, primary channel first
- Rule: Find details only for the channels in the person's channel plan, primary channel first. Stop spending on a channel once it has one verified detail, unless the plan asks for a backup on that channel. Do not collect channels the plan does not use.
- Why: The KPI is about the primary channel. Collecting unplanned details costs credits and breaks PDPL minimisation [S27].
- Source: [S1 Contact Finder job; Channel Strategist "two channels per person"], [S27]
- Check: deterministic (`C03_plan_only`)
- Example: Plan = WhatsApp primary, email second → no LinkedIn lookup, no landline search.
- Default or locked: default

### CF-004 · Every detail carries its source and its check
- Rule: Store every contact point with:
  - `channel`, `value_normalized`;
  - `source` (URL, or vendor + request id) and `collected_at` (CF-044);
  - `verification`, `verifier`, `verified_at`;
  - `reason` when not verified;
  - `publicly_listed` (CF-027).
- Why: The SOP hands over "the detail, its source, and Verified or Not verified". The Analyst needs per-source results to score tools (CF-018, CF-031).
- Source: [S1 hands over], [S3 D3], [S4 `ContactPoint` model]
- Check: deterministic (`C04_source_and_check`)
- Example: `{channel: email, value: "nour@skylinekeys.example", source: "apollo:req-8812", collected_at: 2026-11-09T09:10Z, verifier: zerobounce, verification: verified, verified_at: 2026-11-09T09:14Z}`.
- Default or locked: **locked**

### CF-005 · Role addresses only for company-level contacts
- Rule: A role address (info@, sales@, enquiries@ …, the list in `domain/contacts.py`) can be `verified` only on a company-level contact (`is_company_contact`). For a named person it is `risky` even if the mailbox is valid.
- Why: Owner decision A5. Role mailboxes reach a team, not the person the message is written for; ZeroBounce classes them do-not-mail because they correlate with spam complaints [S11], and Mailchimp limits them for bounces and complaints [S19].
- Source: [S3 A5], [S11], [S19], [S4 `contacts.contact_verification`]
- Check: deterministic (`C05_role_address_rule`)
- Example: `sales@duneline.example`, valid → verified for the Dune Line company contact; risky for Feras.
- Default or locked: **locked**

### CF-006 · Lawful, public or contracted sources only
- Rule: Contact details come only from:
  - the person's or company's own publications (website, listing, signature, press);
  - public listings tied to the company;
  - approved vendors under an approved proposal (CF-035);
  - our own verified pattern inference (CF-013).

  Never from leaked or breached data, bulk LinkedIn scraping (single profile lookups under CF-030 are not this), the DMCC Business Directory (its terms forbid marketing use), or another client's data.
- Why: Guardrail 8 (public information only) and PDPL lawful processing [S27]. Using a source against its terms is a legal risk nobody has accepted.
- Source: [S2 §3 guardrail 8], [S27], [S52], [S4 BM SOURCES S30 (DMCC terms)]
- Check: deterministic (`C06_source_allowed`)
- Example: A mobile found in a pasted "UAE CEOs 2025.xlsx" with no provenance → discarded, not stored.
- Default or locked: **locked**

## B. Email

### CF-007 · Look for emails in order of trust
- Rule: Try in this order, and stop at the first one that verifies:
  1. an address the person or company published for this person;
  2. an approved vendor's result;
  3. pattern inference (CF-013).

  Record which step produced the address.
- Why: A published address carries consent-like context and is the least likely to be wrong; vendor data ages; a guess is only a candidate. The order also cuts credit spend.
- Source: [S1 tools], [S26 Art. 4(2) data the person made public], [S21]
- Check: deterministic (`C07_email_source_order`)
- Example: The team page lists `rania.saleh@pearlsmile.example` → verified; no vendor credit is spent.
- Default or locked: default

### CF-008 · Map verifier results the same way every time
- Rule: Verify every email through the approved verifier adapter (NeverBounce or ZeroBounce) and map results as the code does:
  - `valid` → `verified` (subject to CF-005);
  - `invalid`, `disposable` → `failed`;
  - `catch_all`, `unknown` → `risky`;
  - ZeroBounce `do_not_mail` and sub-statuses (`role_based`, `global_suppression`, `possible_trap`, `toxic`), `spamtrap`, `abuse` → `failed`, except `role_based` → `role`, then CF-005.
- Why: NeverBounce returns valid, invalid, disposable, catchall and unknown [S8]; ZeroBounce returns valid, invalid, catch-all, unknown, spamtrap, abuse and do_not_mail with sub-statuses [S11]. One mapping in one place keeps "verified" identical across vendors.
- Source: [S8], [S11], [S4 `email_verifier_zerobounce.map_status`, `contact_point_verification`]
- Check: deterministic (`C08_status_mapping`)
- Example: ZeroBounce `do_not_mail / global_suppression` → `failed`.
- Default or locked: **locked**

### CF-009 · Use the verifier vendor; do not run our own SMTP probes
- Rule: Do not build or run our own `RCPT TO` probing from Paralax infrastructure. Use the verifier adapters. Building a prober is a Gate 4 proposal.
- Why: RFC 5321 lets servers accept at RCPT and reject later [S5 §3.3], and allows VRFY to be disabled [S5 §7.3], so a home-made probe has the same blind spots as a vendor's. It also risks the reputation of IPs and domains we send from. Vendors retry greylisting and resolve some catch-alls with data we do not have [S14][S15].
- Source: [S5], [S6], [S14], [S15]
- Check: deterministic (`C09_no_self_probe`)
- Example: A 1,000-email batch → ZeroBounce batch API, not a local SMTP script.
- Default or locked: default

### CF-010 · "Unknown" means try later, then give up
- Rule: Re-check an `unknown` result after at least `email.unknown_retry_minutes` (30), at most `email.unknown_max_retries` (2) times. Still unknown → `risky` with reason `unknown_after_retries`.
- Why: 4xx replies are temporary, and RFC 5321 says retries should wait at least 30 minutes [S5 §4.2.1, §4.5.4.1]. Greylisting windows run from one minute to 24 hours [S6 §5]. ZeroBounce retries greylisted addresses after 20 minutes and does not charge for unknowns [S15][S13]. ZeroBounce claims 80% of unknowns are bad (vendor claim) [S11].
- Source: [S5], [S6], [S11], [S13], [S15]
- Check: deterministic (`C10_unknown_retry`)
- Example: `unknown/greylisted` at 09:00 → retry 09:30 → `valid` → verified.
- Default or locked: default

### CF-011 · Catch-all is not verified unless a campaign approves it
- Rule: `catch_all` → `risky` by default (`email.accept_catch_all: false`). Prefer another channel for that person. Use the verifier's catch-all resolution where it returns valid or invalid [S14]. Accepting catch-all addresses for a campaign needs an approved Gate 4 proposal that sets:
  - a cap: catch-all addresses ≤ `email.catch_all_max_share_of_batch` (5%) of any send batch;
  - a bounce watch handed to Agent 10.
- Why: The SOP says "not a catch-all where avoidable". Catch-alls are common (20–38% of domains, vendor data) [S17][S18] and bounced 27× more often in Hunter's small test [S17], whose own advice is to keep them to 2–5% of a list.
- Source: [S1 verified table], [S14], [S17], [S18], [S4 `accept_catch_all`]
- Check: deterministic (`C11_catch_all_default`)
- Example: `nour@crescentbay.example` catch-all, WhatsApp verified → email stays risky; WhatsApp carries the person.
- Default or locked: default (switch off; Gate 4 to switch on)

### CF-012 · A guessed address on a catch-all domain is never verified
- Rule: If an address came from pattern inference (CF-013) and the domain is catch-all, it stays `risky`, even when the campaign has approved catch-all acceptance.
- Why: On a catch-all domain nothing confirms that this person's mailbox exists; a guess plus "the server accepts everything" is still a guess.
- Source: [S5 §3.3], [S14], [S17]
- Check: deterministic (`C12_guess_on_catch_all`)
- Example: Guess `k.rahman@harbourlane.example`, catch-all, campaign accepts catch-all → still risky.
- Default or locked: **locked**

### CF-013 · Infer patterns from evidence, and verify every candidate
- Rule:
  - **Known pattern:** if two or more addresses of other people at the same domain are verified valid and share a pattern, use that pattern first.
  - **Otherwise:** try candidates in the prior order for the company's size (`email.pattern_priors`).
  - **Verify each candidate**; stop at the first valid one. Try at most `email.pattern_max_candidates` (4) per person.
  - **Record** `source: pattern_guess` and the pattern.
- Why: No credible study gives an error rate for guessing [S21][S22], so a pattern is a candidate, never a fact. Priors from vendor data (first@ dominates at very small firms; first.last@ and flast@ at larger ones [S21]) cut the number of paid checks.
- Source: [S21], [S22], [S5]
- Check: deterministic (`C13_pattern_inference`)
- Example: Two colleagues verified as `first.last@` → `joy.santos@pearlsmile.example` checked first → valid → verified (`source: pattern_guess`, pattern `first.last`).
- Default or locked: default

### CF-014 · Arabic names: use the person's own spelling first
- Rule: Build local-part candidates from the spelling the person uses publicly (LinkedIn URL slug, signature, website). Only then try the canonical variants in Agent 3's `names.variants` (mohammed, mohamed, muhammad, mohd …), still within the CF-013 candidate cap.
- Why: One Arabic name has many Latin spellings [BM S38]; guessing all of them burns verifier credits and raises the chance of hitting a different person's valid mailbox.
- Source: [S4 Buyer Mapper BM-024 and its S38]
- Check: deterministic (`C14_own_spelling_first`)
- Example: LinkedIn slug `/in/mohd-alsayed` → `mohd.alsayed@` before `mohammed.alsayed@`.
- Default or locked: default

### CF-015 · Business details first; personal emails and mobiles are allowed
- Rule: For a named person, look for business details first on each channel:
  - email: a work address on the company's domain;
  - WhatsApp or phone: a mobile the person publishes for work (website, listing, card, signature).

  Use a personal email (gmail.com, outlook.com, yahoo.com …) or a personal mobile only when no business detail on that channel verifies. Personal details from approved vendors are allowed. Record the source and date (CF-044) and `made_public_by_subject` (CF-043).
- Why: Owner decision D3 accepts the PDPL risk of vendor contact data, prefers business contact details, and allows personal emails and mobiles. A work address reaches the person in the role we write to. NeverBounce flags free hosts (`free_email_host`) [S8], so personal addresses can be told apart.
- Source: [S3 D3], [S8], [S26], [S27]
- Check: deterministic (`C15_business_first`)
- Example: Tariq's work email `tariq@auricgems.example` verifies → the personal Gmail in the same vendor payload is not used and is discarded (CF-038). A jeweller with no work address: ContactOut returns a personal Gmail that verifies → used, `made_public_by_subject: false`.
- Default or locked: default

### CF-016 · Disposable domains fail
- Rule: An address on a disposable domain is `failed`, whether the verifier says so or the open-source blocklist matches the domain or a parent domain.
- Why: A disposable address is not how anyone runs a business. The community blocklist recommends matching parent domains under public-suffix rules, and notes entries "were disposable at one point in time" [S20].
- Source: [S8], [S11], [S20]
- Check: deterministic (`C16_disposable_fails`)
- Example: `owner@mailinator.example-disposable` → failed.
- Default or locked: **locked**

### CF-017 · Re-verify before the first send if the check is old
- Rule: If `verified_at` is older than `email.reverify_after_days` (30) when Agent 10 is about to send the first message, re-verify first. A changed result replaces the old one.
- Why: Mailboxes close as people leave. Both vendors' guarantees assume mailing within 72 hours of the check [S9][S12], which shows how quickly they treat results as perishable. 30 days is our compromise between cost and freshness.
- Source: [S9], [S12]
- Check: deterministic (`C17_reverify_stale`)
- Example: Verified 45 days ago → re-check → `invalid` → failed, person re-found.
- Default or locked: default

### CF-018 · A hard bounce fails the address at once
- Rule: On a hard bounce reported by Agent 10, set the contact point to `failed` immediately, stop all sends to it, queue a re-find for the person, and add one to the bounce count of the source (vendor or pattern) for tool scoring. A bounced address is never reused without a new verification.
- Why: Amazon SES asks senders to keep bounces below 2% and reviews accounts at 5% [S25]. Google advises unsubscribing addresses that bounce repeatedly [S23]. Bounce counts per source are the honest measure of a finder tool.
- Source: [S23], [S25], [S1 Agent 10 acceptance]
- Check: deterministic (`C18_bounce_fails`)
- Example: `daniel@autonova.example` hard-bounces → failed; Apollo bounce count +1; Agent 3 gets a remap check.
- Default or locked: **locked**

## C. WhatsApp, mobile and phone

### CF-019 · Every number in E.164, or it is dropped
- Rule: Normalise every number to E.164 with `domain.normalize.normalize_phone` (country default AE): "+", country code, national number, at most 15 digits. Numbers that do not parse or are not valid are dropped. Unipile's WhatsApp id is the E.164 digits plus `@s.whatsapp.net`.
- Why: E.164 caps numbers at 15 digits [S41]; libphonenumber validates by length and prefix [S44]; Unipile wants E.164 digits only [S39][S33].
- Source: [S40], [S41], [S44], [S33], [S39], [S4 `normalize_phone`]
- Check: deterministic (`C19_e164`)
- Example: "050 123 4567" → `+971501234567` → WhatsApp id `971501234567@s.whatsapp.net`.
- Default or locked: **locked**

### CF-020 · Only mobiles can be a person's WhatsApp
- Rule: Classify each number with libphonenumber's `getNumberType`. In the UAE, mobiles are +971 5X (9 digits after 971):
  - `MOBILE` → can be a WhatsApp candidate;
  - `FIXED_LINE` (+971 2, 3, 4, 6, 7, 9), `TOLL_FREE` (800), `SHARED_COST` (600) → phone channel only, company-level by default.

  A valid number is not necessarily in service.
- Why: The ITU UAE plan gives 8-digit geographic and 9-digit mobile numbers [S42]; the current mobile prefixes (050–058) come from a secondary source [S43]. libphonenumber's FAQ warns not to rely on it to tell whether a number is assigned and reachable [S45].
- Source: [S42], [S43], [S44], [S45]
- Check: deterministic (`C20_number_type`)
- Example: `+97143334444` (Dubai landline) given as the owner's "mobile" → not a WhatsApp candidate.
- Default or locked: default

### CF-021 · Switchboards and shared numbers are not a person's number
- Rule: A number is **not personal** if any of these hold:
  - it is a company number on the company's website, Google listing or a marketplace listing;
  - it appears for two or more different people;
  - it is fixed-line, 600 or 800.

  Not-personal numbers belong to the company-level contact.
- Why: The SOP requires a phone to belong to the person, not a switchboard. Its dealer note says the 112 mystery-shop numbers reach salespeople, so signers need a finder or a front-line ask.
- Source: [S1 verified table; dealer example]
- Check: deterministic (`C21_switchboard_test`)
- Example: `+971501110000` is the dealer's listed WhatsApp and also returned for three salespeople → company-level, `publicly_listed: true`.
- Default or locked: default

### CF-022 · WhatsApp is live only if Unipile returns a profile; errors fail closed
- Rule: Check a mobile with Unipile `GET /api/v1/users/{digits}@s.whatsapp.net?account_id=…`. A returned profile (`id`, `name`, `phone_number`, `is_business`) means live. Any error, empty result, timeout or 429 means **not verified** (`reason: wa_lookup_error`), never "probably live". Do not start a chat to test a number.
- Why: Unipile documents this route for testing whether a number has WhatsApp, and has no separate check endpoint [S33][S34]. Its behaviour for numbers not on WhatsApp is undocumented, so the only safe reading of an error is "unknown". Starting a chat to test is a cold message.
- Source: [S33], [S34], [S36], [S2 §3a (fail closed on target verification)]
- Check: deterministic (`C22_wa_fail_closed`)
- Example: Lookup returns 422 `errors/invalid_recipient` → `risky`, `wa_lookup_error`.
- Default or locked: **locked**

### CF-023 · A live number needs a tied source; the name only sets confidence
- Rule: A number that is live on WhatsApp (CF-022) is `verified` when its source is tied to this person or this company:
  - the person's own publication (signature, card, bio);
  - the company's website or Google listing;
  - LinkedIn;
  - a listing or marketplace page for this company;
  - an approved contact vendor's record for this person.

  A source counts as tied only when it is about this person or this company; another company's listing is not tied, whatever its kind. Then compare the profile `name` with the person by Agent 3's canonical name keys:
  - **full match** (given name plus family or father's name, or the full Arabic name) → confidence 0.9;
  - **anything else** (given name only, a different name, a company name, no name) → confidence 0.75, still `verified`.

  A live number whose source is not tied → `risky` (`untied_source`). The photo is never compared by machine (CF-024).
- Why: Owner decision D4 replaces the SOP's name-or-photo match. People use nicknames, business names or no name on WhatsApp, so a name mismatch says little; the tie to the person comes from the source. The confidence value keeps the strength of the evidence visible.
- Source: [S3 D4], [S1 verified table] (replaced by D4), [S34], [S4 `contacts.whatsapp_verification`, `TIED_SOURCES`]
- Check: deterministic (`C23_wa_tied_source`)
- Example: Vendor mobile for Ahmed Rahimi, live, profile "Ahmed" → verified, 0.75. Profile "محمد السيد" for Muhammad Al-Sayed from a vendor → verified, 0.9. A live number from another brokerage's agent listing → risky, `untied_source`.
- Default or locked: **locked** (owner decision D4; the 0.9 and 0.75 values are set in code)

### CF-024 · No face matching, no stored photos
- Rule: Never compare profile photos automatically and never store them. Unipile's `profile_picture_url` is temporary [S34]; let it expire. A human may look at a photo during review; the result is recorded as `photo_checked_by: <user>` with no image.
- Why: Automated face matching processes biometric data, which the PDPL definitions list as sensitive (Art. 1; not re-checked in this sprint) [S26]. Storing photos also breaks minimisation, which is verified [S27]. Owner decision D4 dropped the photo test from WhatsApp verification, so a machine photo match is never needed.
- Source: [S26], [S27], [S34], [S3 D4]
- Check: deterministic (`C24_no_photos`)
- Example: The name is "A. R." only; a team member compares the photo with the company team page and records `photo_checked_by: ali`.
- Default or locked: **locked**

### CF-025 · A company number stays the company's, whatever the profile name
- Rule: If `is_business` is true, the profile name is the company or brand, **and** CF-021 marks the number as the company's (listed, shared or fixed-line), the number belongs to the company-level contact. A business name alone does not move a number: if its source ties it to the person (CF-023), it stays the person's, verified at confidence 0.75.
- Why: WhatsApp labels Business-app accounts as businesses [S46], and Unipile exposes `is_business` [S34]. A listed brand number reaches whoever holds the phone that day, which is the switchboard problem again. But owner decision D4 says a different name never blocks, and owners often run their own mobile under the brand name, so the switchboard test (CF-021), not the name, decides whose number it is.
- Source: [S34], [S46], [S47], [S3 D4]
- Check: deterministic (`C25_business_account`)
- Example: Profile "Dune Line Motors", `is_business: true`, on the dealer's listed number → company-level contact, not Feras's WhatsApp. The same profile name on a mobile Lusha returns for Feras, listed nowhere → Feras's, verified, 0.75.
- Default or locked: default

### CF-026 · Look up numbers slowly, from healthy accounts
- Rule: Run WhatsApp lookups only from a healthy pool account that has been connected at least `whatsapp_lookup.min_account_age_hours` (24). Never use a freshly connected account or the founder's personal line. Pace lookups:
  - at least `whatsapp_lookup.min_gap_seconds` (20) apart;
  - at most `whatsapp_lookup.max_per_account_per_day` (50).

  Spread them across the pool, and stop on any account risk signal.
- Why: Unipile warns fresh accounts can be blocked after only 2–3 new chats, advises waiting up to 24 h after connecting, and suggests 10–20 s between messages [S37]. Lookups are not chats, but no limit for them is published, so we use the message spacing as a floor. The daily number is ours.
- Source: [S37], [S2 §6 "never the founder's personal line"]
- Check: deterministic (`C26_lookup_pacing`)
- Example: 400 mobiles to check, 10 healthy accounts → about 40 per account, 20 s apart, over one day.
- Default or locked: default

### CF-027 · Mark publicly listed numbers for the cold-WhatsApp switch
- Rule: Set `publicly_listed: true` only when the company publicly lists that number (its website, Google listing or a marketplace listing). The agent never reads or changes `campaign.options`. With `whatsapp_cold_first_touch` on (default), any **verified** number may get a cold first touch. With it off, the send gate allows first touches only to `publicly_listed` numbers.
- Why: Owner decision B1 makes this a per-campaign switch that agents can never propose to change. The flag is how the gate applies it.
- Source: [S3 B1], [S4 `ContactPoint.publicly_listed`]
- Check: deterministic (`C27_publicly_listed_flag`)
- Example: Feras's mobile from a vendor, verified → `publicly_listed: false`. The dealer's listed WhatsApp → `publicly_listed: true` (company-level).
- Default or locked: **locked**

### CF-028 · A voice phone is verified only if it is the person's
- Rule: A phone (voice) detail is `verified` when it passes CF-021, and it is tied to the named person by one of:
  - the person's own publication;
  - a WhatsApp lookup that passed CF-023 with a full name match (confidence 0.9);
  - the person confirming it in a reply or a call.

  "Answered" applies only once a call channel exists (not in week 1).
- Why: The SOP accepts "answered or confirmed by a recorded source, and belongs to the person". Without a call channel, the recorded source must tie the number to the person, not just to the company. D4 relaxed the name rule for WhatsApp only; a voice number still needs the stronger tie.
- Source: [S1 verified table]
- Check: deterministic (`C28_phone_verified`)
- Example: The clinic manager's mobile appears in her own email signature (reply on file) → verified phone.
- Default or locked: default

## D. LinkedIn

### CF-029 · LinkedIn is verified by a current match; unknown activity does not fail it
- Rule: `verified` needs a **current** position (`work_experience[].current == true`) at the target, tied by the company page id or the exact name plus location. Then record `activity`:
  - take the **most recent visible activity**: the newest dated post or repost, or the newest job change (start of a position), whichever is later (owner decision G3);
  - `active`: that activity is within `linkedin.active_days` (90) [S35];
  - `unknown`: nothing dated is visible → still `verified` (unknown, not stale);
  - `stale`: the most recent visible activity is more than 90 days old → still `verified`, with lower confidence (`stale_over_90_days`). Stale never removes the contact (owner decision G5, 10 Nov).

  Current position elsewhere → `failed`, and Agent 3 gets a remap trigger (BM-014). Current position can't be read → `unverified`.
- Why: The SOP asks for activity in the last 90 days, but LinkedIn has no public last-active date: "active now" shows only inside Messaging and per the member's setting [S49][S50]. Owner decision D5: activity that can't be checked is unknown, not failed, and the current-company match stays required. Posts carry dates [S35]. A profile with no activity for 360 days hides its Activity section [S51]; a hidden section is read as `unknown`, since it does not show a date.
- Source: [S3 D5], [S1 verified table], [S34], [S35], [S48], [S49], [S50], [S51], [S4 `contacts.linkedin_verification`]
- Check: deterministic (`C29_linkedin_verified`)
- Example: Current at Skyline Keys + a post 40 days ago → verified, `active`. Current at Sahara Cars, no posts → verified, `unknown`. Current, newest post 200 days ago and job started 3 years ago → risky, `inactive`. Newest post 200 days ago but a job change 30 days ago → verified, `active`. Seen only in a search engine's preview showing "Sales Manager at Sahara Cars" → verified from that public source, `unknown`, no read counted.
- Default or locked: **locked**

### CF-030 · LinkedIn profile reading: switch on, Unipile first, Apify fallback, quiet and capped
- Rule: Read a LinkedIn profile only when the campaign's `linkedin_profile_reading` switch is on (owner decision D1; on by default). The adapter registry refuses LinkedIn profile readers when it is off; the agent never reads or changes the switch. With it on:
  - **First, a Unipile profile lookup** through our own accounts:
    - always `notify: false`;
    - only from a healthy account (no open warning, not resting) in the LinkedIn pool; the one Sales Navigator account may be used even if it is the founder's own (owner decision G1, CO-057);
    - preferably from the account that will send to that person;
    - Sales Navigator lead data first; a full profile only when it isn't enough, saying what was missing, and only for people on the approved target list who will be messaged;
    - full-profile reads by all agents together stay within `linkedin.max_profile_lookups_per_account_per_day` (50, locked, enforced in code) per account, inside the account's one daily budget (CO-057 v1.2);
    - stop that account's lookups at its first warning.
  - **Then, only if Unipile can't get the profile** (an error, no profile, or the current position missing): an Apify LinkedIn profile scraper for that one person. A used-up cap is not a reason to use Apify: wait for the next day. If a campaign's reads have waited more than 24 hours, the system raises one Gate 4 proposal to use Apify for that campaign; Apify is refused until it is approved (CO-057 v1.2).

  - A search engine's preview of a LinkedIn profile (the result snippet) is **not** a profile read: it uses no account of ours and does not count toward the cap. It is a valid public source when it shows the current company and that matches (owner decision G2).

  With the switch off: no LinkedIn profile reading at all (public web only); LinkedIn details stay `unverified` (`switch_off`). A search engine's preview is still allowed then, since it is public web, not a profile read.
- Why: LinkedIn's User Agreement §8.2 bars automated profile reading [S52]. Owner decision D1 accepts that risk, as B2 did for invitations and messages, prefers Unipile lookups through our own accounts at a modest pace, and keeps Apify as a fallback. Unipile recommends about 100 profile retrievals per account per day and warns LinkedIn may throttle heavy use [S37][S34]; owner decision of 9 Nov 2026 holds full-profile reads to 50 a day per account, shared with the Buyer Mapper and Person Profiler and counted in the one budget the account also sends from ([S4] CO-057 v1.2).
- Source: [S3 D1], [S3 B2], [S34], [S37], [S52], [S4 `adapters/registry.py` (`linkedin_profile`)]
- Check: deterministic (`C30_linkedin_lookup_gate`)
- Example: `linkedin_profile_reading: false` → no Unipile or Apify call; the LinkedIn contact point is `unverified`, reason `switch_off`. Switch on, Unipile returns 404 for Joy's profile → one Apify run for her → current at Pearl Smile → verified (`verifier: apify_li`).
- Default or locked: locked (switch semantics, reader order, account protections, notify=false and the 50-read daily cap)

## E. Tools, bake-off and cost

### CF-031 · Bake off two tools on the same 20 names before buying credits
- Rule: Before buying credits for a finder tool, run a bake-off:
  - **Inputs:** two candidate tools, the same 20 wave-1 people (CF-032), the same inputs (name, company domain, profile URL), run within 24 hours of each other.
  - **Scoring:** every returned detail goes through our own verification (CF-008 to CF-030).
  - **Report per tool and channel:**
    - returned;
    - verified hits;
    - precision (verified / returned);
    - pooled recall (verified by this tool / verified by either);
    - wrong-person rate;
    - credits used;
    - cost per verified detail.
  - **Winner:** more verified hits on the primary channel (SOP). If the difference is ≤ `bakeoff.tie_margin` (2), it is a tie, broken by lower cost per verified, then higher precision.
- Why: The SOP rule is "test two tools on the same 20 names … keep the one with more verified hits". Vendors' own accuracy claims are not comparable and not ours (CF-036). Pooled recall is the fair recall when no full ground truth exists. The tie margin is ours (CF-033).
- Source: [S1 standards], [S11], [S62], [S61] (claims not used)
- Check: deterministic (`C31_bakeoff`)
- Example: Lusha 13 verified mobiles, SignalHire 11 → tie (difference 2) → the lower cost per verified mobile wins.
- Default or locked: default

### CF-032 · Make the 20 names look like the campaign
- Rule: Pick the 20 from wave 1 of the current campaign, stratified:
  - at least `bakeoff.min_arabic_names` (6) Arabic names;
  - at least 4 people at groups and 4 at owner-led SMEs;
  - every industry in the campaign represented;
  - no person tested in an earlier bake-off.
- Why: Finder coverage varies by region and company type, and none of the six vendors claims UAE or Middle East coverage on its pages [S53]–[S66]. A test on easy names would pick the wrong tool for this market.
- Source: [S53]–[S66] (absence of regional claims), [S1 "Finder test on 20 signers"]
- Check: deterministic (`C32_bakeoff_sample`)
- Example: 8 dealers (3 groups), 4 clinics, 4 brokers, 4 jewellers; 9 Arabic names.
- Default or locked: default

### CF-033 · Be honest about 20
- Rule: Report each tool's verified-hit rate with a Wilson 95% interval. Call it "winner by the SOP rule", not "better", and re-run on the next `bakeoff.rerun_n` (50) people when the result is a tie or the intervals overlap heavily, before committing to a plan longer than one month.
- Why: With 20 names the intervals are wide. 12/20 = 60% has a Wilson interval of about 39%–78% (computed by us), so a 2-name gap is noise. Wilson is the interval recommended for small n [S68].
- Source: [S68], [S1]
- Check: deterministic (`C33_interval_reported`)
- Example: A 13/20 vs B 11/20 → "tie under SOP margin; intervals 43–82% and 34–74%; rerun on 50 before an annual plan".
- Default or locked: default

### CF-034 · Spend credits in capped batches
- Rule: Reveal at most `credits.batch_max_people` (50) people per batch, within the approved budget. Start the next batch only after measuring the last batch's verified yield. If the yield falls below `credits.min_verified_yield` (30%), stop and write a proposal (switch tool, change inputs, or stop).
- Why: The SOP says spend credits in capped batches. Yield measured on our own verification is the only trustworthy signal that the credits are buying anything.
- Source: [S1 standards]
- Check: deterministic (`C34_capped_batches`)
- Example: Batch 2: 50 reveals, 11 verified (22%) → stop, proposal.
- Default or locked: default

### CF-035 · No paid credits without an approved cost proposal
- Rule: Any purchase (plan, credit pack, overage, a new vendor, a verifier top-up beyond the approved budget) is a Gate 4 decision proposal. It states:
  - the plan and price, read on the vendor's page that day;
  - credits and credit cost per channel;
  - the expected verified yield (from the bake-off);
  - cost per verified detail;
  - the alternatives;
  - which figures are vendor claims.

  Nothing is bought until a human approves.
- Why: §3a: using a paid tool not yet approved is a decision proposal; §2 #13: the agent finds the best plan and works out whether paying makes sense. Pricing pages change and some conflict with themselves (Kaspr, Clay) [S64][S66].
- Source: [S2 §2 #13; §3a], [S53]–[S67]
- Check: deterministic (`C35_no_spend_without_approval`)
- Example: "Lusha Pro monthly, $69.90, 600 credits (phone = 5) → 120 mobiles; bake-off yield 55% → about $1.06 per verified mobile; alternative SignalHire Phones $69/435 credits."
- Default or locked: **locked**

### CF-036 · Vendor claims are claims
- Rule: Never treat a vendor's "verified" flag, accuracy figure or guarantee as our verification, and never quote these figures to prospects or as fact in reports. Examples:
  - Lusha "98% email accuracy";
  - ContactOut "99% confidence";
  - ZeroBounce "99.6%";
  - NeverBounce's 3% bounce refund.

  Label them "vendor claim" wherever they appear.
- Why: These are unaudited marketing figures [S61][S63][S12][S9]. ZeroBounce's guarantee excludes lists bought from third parties [S12], which is what a finder tool's output is.
- Source: [S9], [S12], [S61], [S63]
- Check: deterministic (`C36_vendor_claims_labelled`)
- Example: A cost proposal says "Lusha claims 98% email accuracy (vendor claim); our bake-off: 14/20 verified".
- Default or locked: **locked**

### CF-037 · Do not waste credits
- Rule:
  - deduplicate people before any reveal;
  - never reveal a channel the plan does not use;
  - reveal emails before mobiles when the plan allows (mobiles cost more: Apollo +8 credits, Lusha 5 credits, vs 1 for email [S55][S62]);
  - never re-reveal a person whose details are already verified and fresh.
- Why: Mobile reveals cost 5–9 times an email on the vendors that publish credit costs. Duplicates and unused channels are pure waste.
- Source: [S55], [S62], [S1 "capped batches"]
- Check: deterministic (`C37_credit_hygiene`)
- Example: A person already has a verified WhatsApp from the company site → no mobile reveal.
- Default or locked: default

## F. Data protection and handover

### CF-038 · Keep only what outreach needs
- Rule: Store only:
  - the planned channel values and their sources;
  - the verifier status fields (status, sub-status, flags, suggested correction);
  - timestamps and the `publicly_listed` flag.

  Discard every other field a vendor returns (personal emails not used, home address, age, social profiles, photo, full vendor payload).
- Why: PDPL Art. 5: a specific purpose, data "sufficient and limited" to it, and no keeping after the purpose ends [S26][S27]. The SOP: "keep only what outreach needs".
- Source: [S1 standards], [S26], [S27], [S4 `Verification.provider_raw` is limited]
- Check: deterministic (`C38_minimal_storage`)
- Example: SignalHire returns 3 emails, 2 phones and a home city → only the work email and the verified mobile are kept.
- Default or locked: **locked**

### CF-039 · Delete what is not used
- Rule: Delete `failed` and `risky` details after `retention.delete_unverified_after_days` (30). Delete verified details never used in a send within `retention.delete_unused_after_days` (180). Keep sent-to details while the lead is active, plus the campaign's record period.
- Why: PDPL storage limitation (Art. 5(7)) [S26][S27]. The periods are ours, pending legal review, because the Executive Regulations had not been issued as of mid-2026 [S30].
- Source: [S26], [S27], [S30]
- Check: deterministic (`C39_retention`)
- Example: A risky catch-all email from 1 Oct is deleted on 31 Oct.
- Default or locked: default (periods are ours, pending legal review)

### CF-040 · Erase on request, on every channel, at once; keep only suppression hashes
- Rule: On a deletion request or STOP, on any channel, erase the person at once with `paralax erase` (the erasure service). It:
  - suppresses first: the person, every contact point they have, and any identifier given, even one we never stored;
  - scrubs their contact values and personal data on every channel;
  - moves their leads to do-not-contact and cancels their pending jobs.

  Only salted one-way hashes in the suppression list and an anonymous record remain, so the person is never re-added (by Agent 3 or a vendor result). Never wait for a batch or a review.
- Why: Guardrail 7 and the SOP: delete a person's details if they ask. Owner decision D3: honour deletion requests across all channels immediately. PDPL gives a right to erasure (Art. 15) and to object to direct marketing (Art. 17) [S26][S27]. The hash honours the objection without keeping the data.
- Source: [S1 standards], [S2 §3 guardrail 7], [S3 D3], [S26], [S27], [S4 `services/erasure.py`]
- Check: deterministic (`C40_erasure`)
- Example: "Please delete my number" on WhatsApp → `paralax erase --phone +97156…` → mobile, email and LinkedIn values scrubbed at once; their hashes kept in suppression; leads moved to do-not-contact.
- Default or locked: **locked**

### CF-041 · Record the data-protection regime of the company
- Rule: Set `data_regime` per company: `uae_pdpl` (default), `difc` (DIFC Data Protection Law 2020) or `adgm` (ADGM Data Protection Regulations 2021), based on the company's licence location. Record also `made_public_by_subject: true|false` per contact point (true for the person's own publications).
- Why: The PDPL excludes free zones with their own data-protection law [S26]; DIFC (Art. 10) and ADGM allow legitimate interests, which the onshore PDPL does not [S31][S32][S27]. The compliance gate needs both fields to apply the right rules.
- Source: [S26], [S27], [S31], [S32]
- Check: deterministic (`C41_regime_recorded`)
- Example: A broker licensed in DIFC → `data_regime: difc`.
- Default or locked: default

### CF-042 · Hand over complete records and report the KPI
- Rule: For each person and each planned channel, hand over:
  - `value`, `source`, `collected_at`, `verification`, `reason`;
  - `confidence` (WhatsApp), `activity` (LinkedIn);
  - `verified_at`, `verifier`, `publicly_listed`, `made_public_by_subject`;
  - the version stamp.

  Only `verified` rows are usable by Agent 10 (CF-001). Report:
  - the KPI: the share of wave-1 people with ≥ 1 verified primary-channel detail, against the 80% target;
  - verified share by channel, source and tool;
  - credits and cost per verified detail.
- Why: This is the SOP handover and KPI. Per-source results feed the bake-off and the Analyst.
- Source: [S1 hands over; KPI], [S2 §3a decision log], [S3 D3]
- Check: deterministic (`C42_handover_and_kpi`)
- Example: 58 W1 people, 47 with a verified primary-channel detail → 81% (target met).
- Default or locked: **locked**

### CF-043 · Record whether the person published the detail; vendor data is an accepted risk
- Rule: For a named person, a contact detail from a vendor (not from the person's or company's own publication) gets `made_public_by_subject: false`. Owner decision D3 accepts the PDPL risk of vendor contact data, so `false` does not stop the detail from being used. The flag is still recorded, so the compliance gate, an erasure request and the pending legal review can find vendor-sourced data. The Contact Finder never asserts a lawful basis.
- Why: The onshore PDPL has no legitimate-interests basis; "made public by the data subject" fits self-published business details, not vendor databases [S26][S28]. The owner accepted this risk in D3 (v1.0 open point 6). Keeping the flag keeps the decision reversible.
- Source: [S3 D3], [S26], [S27], [S28]
- Check: deterministic (`C43_provenance_flag`)
- Example: A mobile from Kaspr → `made_public_by_subject: false`, usable. The same mobile in the person's own email signature → `true`.
- Default or locked: default

### CF-044 · Every contact records its source and the date we collected it
- Rule: Every contact point stores a non-empty `source` (URL; vendor + request id; or `pattern_guess` + pattern) and `collected_at` (when we got it). A detail with no source or no date is never handed over. If one exists (for example an old import), it is `unverified` (`no_source`) until it is re-found from an allowed source (CF-006).
- Why: Owner decision D3 requires the source and date for every contact. The target gate fails closed on a contact point without them (`target:contact_point_no_source`). Without the source, an erasure request, a vendor question or the legal review can't be answered.
- Source: [S3 D3], [S4 `orchestrator/gates/target.py`, `ContactPoint.source`, `ContactPoint.collected_at`]
- Check: deterministic (`C44_source_and_date`)
- Example: A WhatsApp number on file with `source: ""` → `unverified`, `no_source`, not handed over, even though it is live and the name matches.
- Default or locked: **locked**

### CF-045 · Honour do-not-call lists before any lookup
- Rule: Check every number against the suppression list before a WhatsApp lookup and before a handover. Do-not-call lists we can access are loaded with `paralax import-dnc` (reason `dnc_list`). A suppressed number is never looked up, never stored as a contact point and never handed over; it is blocked on every channel, WhatsApp included. The run log records `suppressed`. The person's other channels are unaffected unless the person is suppressed too. The agent never removes a suppression.
- Why: Owner decision D2 keeps cold WhatsApp but applies UAE Cabinet Resolution 56/2024's rules to it as if they apply: allowed hours, an opt-out in every message, and honouring any do-not-call list we can access. Hours and the opt-out are enforced by the send gates; the Contact Finder's part is not to look up or hand over listed numbers. Pending legal review.
- Source: [S3 D2], [S4 `services/dnc_import.py`, `domain/suppression.py`]
- Check: deterministic (`C45_dnc_respected`)
- Example: An imported list contains `+971501230020`; Lusha returns it for a broker → hash matches → no Unipile lookup, not stored, not handed over; her verified work email is still handed over.
- Default or locked: **locked**

---

## Output schema (per person)

```yaml
person_id: str
is_company_contact: bool
wave: 1|2|3
primary_channel: whatsapp|email|linkedin|phone
contact_points:
  - channel: email|whatsapp|phone|linkedin
    value_normalized: str                  # E.164 for numbers, lower-case email, profile URL for LinkedIn
    source: {type: person_published|company_website|public_listing|vendor|pattern_guess, url?, vendor?, request_id?, pattern?}   # CF-044: never empty
    collected_at: ISO-8601                 # CF-044: when we got it
    verification: verified|risky|failed|unverified
    reason: str|null                       # e.g. catch_all, role_address_named_person, wa_lookup_error, untied_source, inactive_over_90_days, switch_off, no_source
    confidence: float|null                 # WhatsApp (CF-023): 0.9 full name match, 0.75 otherwise
    activity: active|unknown|inactive|null # LinkedIn (CF-029)
    verifier: neverbounce|zerobounce|unipile_wa|unipile_li|apify_li|human|null
    verified_at: ISO-8601|null
    publicly_listed: bool                  # CF-027
    made_public_by_subject: bool           # CF-043
    photo_checked_by: str|null             # CF-024 (no image stored)
handed_over: [index of verified contact_points]
data_regime: uae_pdpl|difc|adgm            # company-level
flags: [no_verified_primary|remap_requested|escalate]
version: {playbook: "1.1", defaults_sha256: str}
```
