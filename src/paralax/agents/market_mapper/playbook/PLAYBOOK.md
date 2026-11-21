# Market Mapper (Agent 1): playbook v1.0

**Job ([S1]).** Turn the direction brief into every industry and every company under it.

**Hands over.** For each industry, a one-line reason it has the problem. For each company under it: name, website, location, public phones, a size signal and the source.

**Acceptance rule (Agent 2).** No duplicates, every row has a website or a phone, and every company sits under one industry.

**KPI.** Companies listed per direction, and coverage, with a starting target of 90%. Coverage is the share of a sample of known companies, taken from a second source, that the list already contains.

**How to read this file**
- Each rule has an id (`MM-0xx`). Ids never change meaning. A rule that is replaced is retired, and its id is not reused.
- **Check** says how the test set grades the rule:
  - `deterministic`: code can check it.
  - `judge`: an LLM judge with `testset/rubric.yaml` grades it.
  - `ab_test`: it can only be proven with live results.
- **Default or locked** follows `docs/PROJECT_CONTEXT.md` §3a ([S2]):
  - `locked`: a guardrail. The agent cannot change it or propose changing it.
  - `default`: the agent may depart from it only through a decision proposal (Gate 4).
- Numbers live in `../defaults.yaml`, each with a comment naming its rule id.
- Sources are in `SOURCES.md`.

---

## A. Brief validation

### MM-001 · Accept only a payable problem plus a dated numeric goal
- Rule: Accept the brief only if the direction names a problem a buyer would pay to fix, and the goal is a positive number with a metric and a future date. Otherwise send it back to the founder with every reason.
- Why: Every later agent measures and pitches against this problem and goal. A brief without them makes the coverage, priority and reply KPIs meaningless.
- Source: [S1 Direction brief, acceptance rule], [S2 §4], [S3 brief_validation.py]
- Check: deterministic
- Example: "10 meetings by 2026-12-15" with "dealers lose buyers because WhatsApp enquiries wait hours" → accepted. The goal "more meetings soon" → returned: "Goal number is missing…", "Goal date is missing…".
- Default or locked: locked

### MM-002 · A direction is a pain sentence, not an industry name
- Rule: Return a direction that is shorter than 6 words or contains no pain word (lose, wait, slow, manual, miss, cost, delay, and so on, in English or Arabic). An industry name such as "Car dealers in UAE" never passes.
- Why: Starting from the problem, not the product or industry, is what lets the mapper find adjacent industries with the same pain. Levitt's railroads lost because they defined themselves by product, not need.
- Source: [S1 Direction brief; MM standards "start wide"], [S18], [S3 brief_validation.py `MIN_DIRECTION_WORDS`, `_PAIN_EN`, `_PAIN_AR`]
- Check: deterministic
- Example: "Car dealers in the UAE" → returned: "too short (5 words)" and "does not name a problem".
- Default or locked: locked

### MM-003 · Relative goal dates are converted at submission, never guessed by the agent
- Rule: The goal date must be an absolute ISO date later than today. If the founder writes a duration ("in 30 days"), the brief form converts it to a date before it is submitted. If it arrives unconverted, return the brief ("not a valid date"). Do not compute it silently.
- Why: The date is what the Analyst measures against. If the agent infers it, that is an invented input (the "evidence only" principle).
- Source: [S1 Direction brief "Goal … 10 meetings in 30 days"], [S3 brief_validation.py `parse_goal_date`]
- Check: deterministic
- Example: goal date "in 30 days" → returned: "Goal date 'in 30 days' is not a valid date (use YYYY-MM-DD)." *(Conflict noted in the CHANGELOG: the SOP's own example uses a duration.)*
- Default or locked: locked

### MM-004 · Return all reasons at once, in plain words
- Rule: When returning a brief, list every failed check in one response, each saying how to fix it. Never return one reason per round trip.
- Why: The brief is the only manual input. Several round trips delay the whole campaign, and the founder fixes everything in one pass.
- Source: [S1 "If either is missing, the brief goes back to the founder"], [S3 brief_validation.py returns `reasons: list[str]`]
- Check: deterministic
- Example: A brief missing the offer and with a past goal date → two reasons in one response.
- Default or locked: default

### MM-005 · Never fill brief gaps yourself
- Rule: Do not invent, infer or "improve" the direction, offer, goal or limits. If you think the direction is too narrow, write a suggestion in the response, but map exactly what was approved.
- Why: The brief is the human approval point (#1). Changing it silently skips the approval.
- Source: [S2 decision #2 (approve the brief), §3a]
- Check: judge
- Example: The brief says "used-car dealers". The mapper still proposes adjacent industries (MM-007), but does not swap the brief's problem for one it prefers.
- Default or locked: locked

## B. Start wide, then narrow

### MM-006 · Restate the direction as the job the buyer needs done
- Rule: Before naming any industry, write the problem as an industry-neutral job: "<who> loses <what> when <moment> is <slow, manual or missed>".
- Why: An industry-free statement is what reveals other industries with the same moment of pain.
- Source: [S1 MM standards], [S18], [S19 (segment from needs, not only from available codes)]
- Check: judge
- Example: "Dealers reply slowly on WhatsApp" → "Businesses whose sale starts with an inbound enquiry lose buyers when the first reply is slow."
- Default or locked: default

### MM-007 · List at least 5 candidate industries before picking one
- Rule: Propose at least 5 industries with the same problem (default `industries.min_candidates`), including the brief's own industry, before choosing where to start.
- Why: This is the SOP standard ("start wide, then narrow"). The DubiCars run found adjacent industries (new-car pre-owned arms, car rental, real estate brokers) that shared the problem.
- Source: [S1 MM standards; MM example; worked example]
- Check: deterministic (count) + judge (relevance)
- Example: Slow replies → used-car dealers, new-car dealers' pre-owned arms, car rental, real estate brokers, private clinics, beauty salons.
- Default or locked: default

### MM-008 · Each industry gets a one-line reason naming the mechanism
- Rule: Give each industry one sentence saying why this problem exists in its business model: what moment, and what it costs. "They need it" or "big market" is not a reason.
- Why: The next agents (Qualifier, Proxy) test exactly this mechanism, and the Report Builder needs it as the industry framing.
- Source: [S1 MM hands over "each with a one-line reason it has the problem"]
- Check: judge
- Example: Car rental: "Walk-in and app bookings compete on speed; an unanswered WhatsApp quote goes to the next agency on the list."
- Default or locked: locked

### MM-009 · Rank industries bottom-up, then pick the first
- Rule: Rank the candidates by a bottom-up estimate: (rough count of companies in the geography) × (offer value per company), adjusted for reachability (public phones and websites). Start with the top one, and record the ranking and its inputs. Every count is labelled `estimate` until mapped.
- Why: A bottom-up figure can be checked input by input, unlike a top-down market report whose category is broader than our offer.
- Source: [S17], [S1 MM example (dealers first)], [S2 §1 (~1,223 UAE dealers on DubiCars)]
- Check: judge
- Example: Used-car dealers ≈ 1,223 on DubiCars (from the DubiCars project) × offer value → first. Clinics come second (count to be mapped, labelled `estimate`).
- Default or locked: default

### MM-010 · Apply the brief's limits before mapping
- Rule: Exclude industries, companies and domains named in the brief's do-not-target list and existing clients, and stay inside the stated geography. Excluded rows are listed with the reason `do_not_target` or `outside_geography`.
- Why: The limits are part of the approved brief. Gate 2 blocks them later anyway, but mapping them wastes the research budget and distorts coverage.
- Source: [S1 Direction brief "Limits"], [S3 Gate 2 "brief do-not-target"]
- Check: deterministic
- Example: The brief says "no companies we already work with: Falcons GT" → Falcons GT is rejected with `do_not_target`.
- Default or locked: locked

### MM-011 · One tab (segment) per industry
- Rule: Hand over each industry as its own segment (tab) with the same columns, so results compare across industries.
- Why: This is an SOP standard. The Analyst compares conversion by industry.
- Source: [S1 MM standards "Each industry gets its own tab so results compare"]
- Check: deterministic
- Example: `segments: [used_car_dealers, car_rental]`, each with the same row schema.
- Default or locked: default

## C. Query strategy (Google Places API, week 1)

### MM-012 · Use Text Search (New) with a Table A type where one exists
- Rule: Query with Text Search (New). When the industry maps to a Table A type, set `includedType` and `strictTypeFiltering: true`, and also run keyword queries (no type) for sub-niches that the type misses. Example keyword: "used cars", since there is no `used_car_dealer` type.
- Why: Text Search paginates (up to 60 results). Nearby Search returns at most 20 with no pagination. A strict type cuts noise, and keywords catch businesses typed differently.
- Source: [S4], [S5], [S10]
- Check: deterministic
- Example: Used-car dealers → `includedType: car_dealer` plus textQuery "used cars" / "معرض سيارات مستعملة".
- Default or locked: default

### MM-013 · Treat 60 results as saturation, not as the market
- Rule: Request `pageSize: 20` and follow `nextPageToken` for at most 3 pages, keeping every other parameter identical. A query that returns the full 60 (or a third page that is full) is **saturated**. Its area must be split (MM-014), never reported as complete.
- Why: Text Search returns at most 60 results across all pages. Any area with more matches silently loses the rest.
- Source: [S4 "maximum of 60 results across all pages"]
- Check: deterministic
- Example: "car dealer" in all of Dubai returns 60 → saturated → split into 4 rectangles.
- Default or locked: locked (the cap is a platform limit; the page count is derived from it)

### MM-014 · Tile the geography and split saturated tiles
- Rule: Cover the geography with rectangles. Each emirate's bounding box is split into tiles of `places.tiling.initial_tile_side_m`. Use `locationRestriction` (rectangle) for categorical queries, and `locationBias` (rectangle) for keyword queries. Split any saturated tile into 4 (quadtree) until it returns fewer than 60 or reaches `min_tile_side_m`. At the minimum size, split by sub-query instead (synonyms, sub-types).
- Why: `locationRestriction` accepts only a rectangle and only for categorical queries. Tiling is the only way to beat the 60 cap. Splitting only saturated tiles keeps requests (and cost) proportional to density.
- Source: [S4] (cap and shapes), [S22] (the seven emirates to tile). The tiling method is our inference (see SOURCES "Not found").
- Check: deterministic
- Example: Deira is saturated at 2.5 km tiles → split into four 1.25 km tiles → each returns fewer than 60 → done.
- Default or locked: default

### MM-015 · Use Nearby Search only to fill gaps around known points
- Rule: Use Nearby Search (max 20, no pagination, circle radius 50 km or less, `rankPreference: DISTANCE`) only to check density around a known cluster (a souk, an auto market, a free zone), never as the main sweep.
- Why: It cannot paginate, so as a sweep it caps at 20 per call and misses businesses silently.
- Source: [S5]
- Check: deterministic
- Example: After tiling, run a Nearby check at Ras Al Khor Auto Market, radius 1,500 m, DISTANCE.
- Default or locked: default

### MM-016 · Query in English and Arabic, and union by place_id
- Rule: Run every query in English (`languageCode: en`) and Arabic (`languageCode: ar`, with Arabic keywords), with `regionCode: AE`. Union the results by `place.id`. Keep both display names (`name_en`, `name_ar`) on the row.
- Why: Arabic-first businesses can be missed by English keywords. Both names on one place_id are the strongest transliteration link for later dedupe (MM-025). `languageCode` is only a preference, with fallback to the closest match.
- Source: [S4], [S11], [S24]
- Check: deterministic (both languages ran) + ab_test (incremental yield of Arabic queries, to be measured)
- Example: "jewellery store Dubai" plus "محل مجوهرات دبي" → the union adds 14 place_ids found only by the Arabic query.
- Default or locked: default

### MM-017 · Discover with an IDs-only mask; fetch details with the smallest mask
- Rule: Two passes.
  1. **Discovery and tiling:** Text Search with the field mask `places.id,nextPageToken`. This is the IDs Only SKU, which is unlimited free.
  2. **Details:** once tiles are final, re-run only the final leaf queries with the details mask from `defaults.yaml` (`places.id,places.displayName,places.formattedAddress,places.location,places.primaryType,places.types,places.businessStatus,places.nationalPhoneNumber,places.internationalPhoneNumber,places.websiteUri,places.userRatingCount,places.googleMapsUri,nextPageToken`). That mask is Enterprise.

  Never use `*`. Never request `reviews` here (Enterprise + Atmosphere); that belongs to the Qualifier and Proxy agents.
- Why: Each request is billed at the highest SKU its mask triggers. Phone, website and rating count are Enterprise fields (US$35 per 1,000 requests after 1,000 free a month), while IDs Only costs nothing. Running the discovery passes, which include all the saturated parent tiles, at Enterprise price would waste money.
- Source: [S6], [S7], [S12], [S4 "discourages `*`"]
- Check: deterministic
- Example: 180 discovery requests at US$0 → 64 leaf requests at Enterprise ≈ 64 of the 1,000 free calls.
- Default or locked: default

### MM-018 · Price the run before running it
- Rule: Before the details pass, compute the request count (leaf tiles × queries × languages × pages) and price it from `defaults.yaml` (`places.pricing`). If the projected spend is above the remaining free cap or the brief budget, do not run. Write a decision proposal with the count, the cost and a cheaper alternative (fewer languages or sub-queries).
- Why: Paid spend outside the approved plan is a non-default decision, and prices and free caps differ by SKU.
- Source: [S7], [S2 §3a, decisions #13 and #14]
- Check: deterministic
- Example: The projection is 2,400 Enterprise requests, above the 1,000 free, which is about US$49 → a proposal is created and the details pass waits.
- Default or locked: default (the threshold); locked (no unapproved spend)

### MM-019 · Places is a discovery source; do not scrape or over-cache Google content
- Rule: Use only the official Places API. Never scrape Google Maps pages or export Google content. Store `place_id` indefinitely. Treat Google-returned names, addresses, phones and reviews as **cached content**: confirm the row's website and phone from the company's own website (or another non-Google source), and record that source as the row's contact source. Google lat/lng are kept for 30 days at most.
- Why: The Places policies allow storing place IDs indefinitely and lat/lng for 30 days, and forbid copying business names, addresses and reviews, or scraping. A company row confirmed from the company's own site is our research, not Google content.
- Source: [S8], [S9]
- Check: deterministic (no scraper adapter bound for Google domains; `place_id` stored; `contact_source` is not Google-only after confirmation)
- Example: The Places row gives www.alsaqrmotors.ae and a phone → the site's contact page shows the same phone → the row's sources are `[places:place_id, website:https://alsaqrmotors.ae/contact]`.
- Default or locked: locked (pending legal review; see the CHANGELOG conflicts)

### MM-020 · Drop closed businesses and refresh stale place IDs
- Rule: Drop `businessStatus = CLOSED_PERMANENTLY` (reason `closed`). Keep `CLOSED_TEMPORARILY` with a flag. Refresh any stored `place_id` older than 12 months. On NOT_FOUND, re-run the original search instead of keeping the row.
- Why: A closed company wastes every later agent's effort. Place IDs change when businesses close or move.
- Source: [S6 `businessStatus`], [S9]
- Check: deterministic
- Example: A dealer with `CLOSED_PERMANENTLY` → rejected `closed`.
- Default or locked: default

### MM-021 · Add non-Google sources per industry
- Rule: For each industry, add at least one source built differently from Google Maps. Examples:
  - a marketplace (DubiCars or Dubizzle for dealers, as the SOP did)
  - a regulator or licence register
  - a trade association or event exhibitor list
  - Sales Navigator Account search, read-only

  Record every row's sources. This list is also where the coverage sample comes from (MM-034).
- Why: The SOP tools list these. Independent sources both raise recall and make the coverage KPI meaningful.
- Source: [S1 MM tools; MM example "115 from Dubizzle, DubiCars and Google Maps"], [S13], [S23] (National Economic Register as a candidate licence source; access unverified), [S25] (free zones keep their own registers)
- Check: judge
- Example: Clinics → Google Places + a health-authority facility register (if public; verify access) + an insurer network list.
- Default or locked: default

## D. Deduplication (entity resolution)

### MM-022 · Standardise every key before comparing
- Rule: Normalise before matching:
  - **Phones** → E.164 with region AE (`domain.normalize.normalize_phone`). Invalid numbers are dropped.
  - **Websites** → registrable host (`normalize_domain`). A **platform domain** (social, marketplaces, link-in-bio, wa.me) is not a website key.
  - **Names** → lower-case, Arabic-Indic digits to ASCII, punctuation removed, legal suffixes and articles removed (`dedupe.legal_suffixes`, `dedupe.articles`), and industry-generic tokens removed for similarity (`dedupe.generic_tokens`).
- Why: Most duplicates differ only in format ("+971 4 321 7788" vs "04-3217788"; "Al Saqr Motors L.L.C." vs "AL SAQR MOTORS"). The survey puts standardisation first, because without it duplicates cannot be compared.
- Source: [S20 §II data preparation], [S3 normalize.py], [S24], [S25]
- Check: deterministic
- Example: "Al-Saqr Motors L.L.C" → core "saqr"; "www.AlSaqrMotors.ae/en" → "alsaqrmotors.ae".
- Default or locked: default (lists); locked (phones and domains via `domain.normalize`)

### MM-023 · Merge on a shared own-domain; merge a shared phone only with a second signal
- Rule: Decide in this order:
  1. Same `place_id` → same place.
  2. Same own-domain → same **company** (merge, keep the locations as `branches`).
  3. Same E.164 phone → same company only if a second signal agrees: name similarity ≥ `review_threshold`, the same own-domain, or a distance ≤ `same_site_m`. Otherwise send the pair to `review` and do not merge.
- Why: The SOP merges by phone and website. But common values carry little evidence (high u-probability), and shared switchboards, business centres and call centres exist. The SOP's own rule for generic names asks for a second signal.
- Source: [S1 MM standards "Duplicates merged by phone and website"; Buyer Mapper "Generic company names need a second signal"], [S21 m/u]
- Check: deterministic
- Example: Two clinics in one Business Bay tower share the reception number +97143391111 but have different names and domains → `review`, not merged.
- Default or locked: default (thresholds); locked (dedupe by phone and website happens)

### MM-024 · Fuzzy-match names only inside blocks, with thresholds
- Rule: When no key is shared, compare names only within a block: the same emirate and the same primary type, or the same 3-digit phone prefix. Name similarity = max(Jaro–Winkler on the core name, token-set ratio on core tokens). The decision:
  - similarity ≥ `auto_merge_threshold` **and** distance ≤ `same_site_m` → merge
  - similarity ≥ `review_threshold` and distance ≤ `same_site_m` → `review`
  - otherwise → distinct
- Why: The number of comparisons grows as n(n−1)/2, so blocking keeps it small. Jaro–Winkler suits short names, and token metrics handle reordering. No single metric is best, so take the max of two and keep a human-review band.
- Source: [S20], [S21 blocking]
- Check: deterministic
- Example: "Star Motors" vs "Star Motor Trading" at the same address → merge. "Al Noor Medical Centre" (Sharjah) vs "Al Noor Polyclinic" (Abu Dhabi) → different blocks → distinct.
- Default or locked: default

### MM-025 · Arabic and English names: link by key or place_id, never by transliterated string alone
- Rule: Never string-compare an Arabic-script name with a Latin-script one.
  - Link them only through the same `place_id` (both languages returned it), a shared own-domain, a shared phone (MM-023), or the same site (≤ 50 m) with the same primary type. The last case goes to `review` unless a key also matches.
  - Two Latin transliterations of one Arabic name (Saqr / Saqer / Sakr) count as a name match only when a key also matches.
- Why: UAE trade names are transliterated, not translated, so one Arabic name yields several Latin spellings. String similarity across scripts is meaningless, and across transliterations it is noisy.
- Source: [S24], [S20 (no single metric fits all data)]
- Check: deterministic
- Example: "الصقر للسيارات" and "Al Saqer Cars" both have +97143217788 → merged. The Arabic name is kept as `name_ar`.
- Default or locked: default

### MM-026 · Franchises and groups: one company row, branches inside
- Rule: When several locations share one own-domain or one brand phone, hand over **one company** (the brand or group) with `branches[]` (each with place_id, emirate and phone) and `size_signal.branches = N`. A franchise whose outlets have their **own** domains and phones stays as separate companies, with `group` set to the brand.
- Why: One group buys once, and at franchise groups the signer sits at group level (the national used-car manager). Separate rows would let two of our people message the same buyer, which breaks "one owner per company".
- Source: [S1 Buyer Mapper example (franchise groups); Conversation Manager "one owner per company"], [S1 MM standards]
- Check: deterministic
- Example: 5 Places results with domain autogroup.ae → 1 company, 5 branches, size signal "5 branches".
- Default or locked: default

### MM-027 · Log every merge; never delete a source row
- Rule: Record each merge as an event: the kept id, the merged ids, the rule (MM-023, MM-024, MM-025 or MM-026), the keys and the similarity. Keep raw source rows archived, and make merges reversible.
- Why: Wrong merges must be undone without re-mapping. This is the DubiCars lesson "never delete history".
- Source: [S2 §10 "Data reset … never delete history"]
- Check: deterministic
- Example: `merge(kept=c_12, merged=[c_40], rule=MM-023, key=phone:+97143217788, name_sim=0.94)`.
- Default or locked: locked

## E. Row standards (the handover)

### MM-028 · Every row has a website or a phone, a location, a size signal and a source
- Rule: Hand over a company only if it has:
  - a name
  - an own-domain website **or** a valid phone
  - emirate and city
  - `size_signal` (or `{kind: none_found}`)
  - `sources[]`, each with a URL and `retrieved_at`

  A row with neither a website nor a phone goes to `rejected` with reason `no_contact`. It is never padded.
- Why: This is Agent 2's acceptance rule. A row nobody can reach or verify costs every later agent.
- Source: [S1 MM hands over; acceptance rule]
- Check: deterministic
- Example: A clinic whose only links are an Instagram page and a Google Maps link → rejected `no_contact` (or `platform_only`).
- Default or locked: locked

### MM-029 · A website means the company's own domain
- Rule: Count `website` only when its normalised domain is not on the platform list (Facebook, Instagram, linktr.ee, wa.me, business.site, sites.google.com, DubiCars, Dubizzle, Bayut, Property Finder, LinkedIn and so on). Keep platform links in `profile_urls`.
- Why: A platform page is not the company's front door and is shared by thousands of companies, which makes it useless as a dedupe key (high u).
- Source: [S21 m/u], [S1 acceptance rule]
- Check: deterministic
- Example: websiteUri `https://www.instagram.com/glowclinic.dxb` → `website: null`, `profile_urls: [instagram]`.
- Default or locked: default (list); locked (platforms never count as the website)

### MM-030 · Phones: valid E.164, public, typed
- Rule: Keep only phones that parse as valid. Store them in E.164 with `type` (fixed, mobile, toll_free) and `publicly_listed: true` plus the URL where each was seen.
- Why: The WhatsApp first touch is allowed only to publicly listed business numbers. An invalid phone breaks the dedupe key.
- Source: [S3 §5 WhatsApp "first touch only to publicly listed business numbers"], [S3 normalize.py]
- Check: deterministic
- Example: "04 321 7788" → +97143217788 (fixed). "800 7246" → +9718007246 (toll_free).
- Default or locked: locked

### MM-031 · One industry per company
- Rule: Assign each company exactly one industry: the one whose problem reason fits its **primary** business, using Places `primaryType`, then the website's own description, then the majority of sources. Record the other fits in `also_fits[]`, which is never a second row.
- Why: This is Agent 2's acceptance rule. One company in two tabs gets two owners and two first messages.
- Source: [S1 acceptance rule "every company sits under one industry"]
- Check: deterministic
- Example: A dealer with a rental desk → industry `used_car_dealers`, `also_fits: [car_rental]`.
- Default or locked: locked

### MM-032 · Record size signals from public data; do not score them
- Rule: Attach every public size signal you meet (branch count, marketplace listings, Places `userRatingCount`, public LinkedIn headcount band, number of agents or doctors listed), each with its source URL and date. Do not convert them into a score; that is the Qualifier's job.
- Why: The SOP asks the mapper for "a size signal". Scoring belongs to Agent 2, which owns the evidence-or-zero rule.
- Source: [S1 MM hands over; Qualifier "Three scores"]
- Check: deterministic
- Example: `size_signal: [{kind: listings, value: 395, source_url: https://www.dubicars.com/…, observed_at: 2026-11-08}]`.
- Default or locked: default

## F. Coverage (the KPI)

### MM-033 · Measure coverage on a random sample from a second source, with a Wilson interval
- Rule: Draw a random sample of known companies from a second source (at least `coverage.min_sample`, or `coverage.recommended_sample` for ±5%). Count how many the list already contains (matched with the MM-022 to MM-025 rules). Report coverage = matched / sample with a 95% **Wilson** interval, plus the sample size.
- Why: This is the SOP KPI. It is also the capture–recapture estimate of list completeness: m/n2 estimates n1/N. The Wald interval misbehaves at small n and near 90%, so use Wilson.
- Source: [S1 MM KPI], [S13 §3.1], [S16]
- Check: deterministic
- Example: 34 of a 40-company sample matched → coverage 85.0%, Wilson 95% CI 70.9% to 92.9%. That is below the 90% target.
- Default or locked: locked (method); default (sample sizes)

### MM-034 · The second source must be built independently of the list
- Rule: Draw the coverage sample from a source collected by a different process (a marketplace, licence register, association or exhibitor list), not from another Google Maps export or a source derived from Google. Record the independence argument with the result.
- Why: Two-source estimates assume the sources are independent. Under positive dependence (both favour visible, mapped businesses), Lincoln–Petersen and Chapman underestimate N, so **coverage looks better than it is**.
- Source: [S13 §2, §6], [S14], [S15]
- Check: judge
- Example: Measuring a Google-built dealer list against a DubiCars sample is acceptable. Measuring it against a Scrap.io Google Maps export is not.
- Default or locked: locked

### MM-035 · Estimate the market size with Chapman, and report Chao as a check
- Rule: When the second source is a whole list (not just a sample), estimate the total number of companies:
  - **Chapman:** N̂ = (n1+1)(n2+1)/(m+1) − 1, with Seber's variance (n1+1)(n2+1)(n1−m)(n2−m)/((m+1)²(m+2)) and a 95% normal interval.
  - **Chao lower bound** as a check: n + f1²/(4·f2), where n = n1+n2−m, f1 = n1+n2−2m and f2 = m.

  If m < `coverage.min_overlap_for_estimate`, report "overlap too small; only bounds".
- Why: Chapman is less biased than Lincoln–Petersen and works when m is small. Chao is less biased when the sources are dependent, so a large gap between the two flags dependence.
- Source: [S13 §3.1, §3.2, §5.2]
- Check: deterministic
- Example: n1 = 200 (our list), n2 = 60 (association list), m = 51 → Chapman N̂ ≈ 234.8 (95% CI ≈ 213.8 to 255.8), Chao ≈ 331.4 → the gap suggests positive dependence, so the market may be larger.
- Default or locked: default

### MM-036 · Check every unmatched sample company by hand before reporting
- Rule: For each sample company not found in the list, check whether it is truly missing or is a matching error (a spelling variant or a branch under a group). Fix matching errors, then report coverage. Log the categories of truly missing companies (area, type, language) as new queries.
- Why: Capture–recapture assumes perfect matching. Missed matches understate coverage, false matches overstate it, and the missing categories show which queries to add.
- Source: [S13 §2 (perfect matching assumption)], [S14 (known intersections are binding)]
- Check: deterministic (every unmatched item has a status) + judge (the status is right)
- Example: 6 unmatched → 2 are spelling variants (fixed), 4 are truly missing, all in Al Quoz under sub-type "car showroom" → a new keyword query is added.
- Default or locked: locked

### MM-037 · Iterate until coverage meets the target or free sources run out
- Rule: If coverage is below `coverage.target` (90%), add the queries and sources the MM-036 misses point to, re-run and re-measure on a **fresh** sample. Stop when coverage meets the target, or when two rounds in a row add less than `coverage.min_gain_per_round` (free sources exhausted). In that case go to MM-038.
- Why: The KPI is 90% coverage, and timing follows results, not a calendar. Re-using the same sample lets you overfit to it.
- Source: [S1 MM KPI], [S2 decision #12]
- Check: deterministic
- Example: 71% → round 1 adds Arabic and sub-type queries → 83% → round 2 adds a marketplace → 88% → round 3 adds 1 point → stop → MM-038.
- Default or locked: default

## G. Paid data, pacing and conduct

### MM-038 · Propose a paid data source only through Gate 4, after a bake-off
- Rule: Propose a paid source (Scrap.io, Apify, TinyFish, a licence-data vendor, Sales Navigator) only when:
  - coverage is still below target after MM-037, **or**
  - the free path would cost more than the paid one (MM-018).

  The proposal states the gap, the price plan, and a bake-off of the candidate tools on the **same sample** (default 20 names), giving matched or verified rows and cost per added row. It also covers ToS compatibility (MM-019). Nothing is bought before approval.
- Why: Paid tools are non-default decisions. The SOP requires testing tools head-to-head on the same names before buying credits.
- Source: [S2 §3a; decisions #1, #13 and #14; §8 "test competing tools … same sample"], [S1 Contact Finder standard "same 20 names"]
- Check: judge
- Example: Coverage is stuck at 81% for clinics. The proposal: vendor A matches 17/20 of the missing clinics at US$X per 1,000 rows, vendor B matches 11/20 → recommend A, with a capped batch.
- Default or locked: locked (approval needed); default (bake-off size)

### MM-039 · Research is read-only and human-paced
- Rule: Never log in, submit forms, send enquiries, connect, follow or export through sender accounts while mapping. Fetch company websites at no more than `pacing.max_requests_per_domain_per_minute`, honour robots.txt, and read at most `pacing.max_pages_per_site` pages per site (home, contact, about, branches).
- Why: Research must not burn sender accounts or alert prospects before the first message, and must stay within public, read-only access.
- Source: [S1 Buyer Mapper standard "Research is read-only and at human pace"], [S2 §3 guardrail 8], [S26]
- Check: deterministic
- Example: The website enrichment for 300 companies is spread at 2 requests a minute per domain, with no form submissions.
- Default or locked: locked

### MM-040 · Public business information only
- Rule: Collect only business-level public data: company name, website, business phones, address, public counts. No personal mobile numbers from private sources, and no personal emails. People belong to Agents 3 and 7.
- Why: PDPL data minimisation applies, and only publicly listed business numbers may receive a first WhatsApp touch.
- Source: [S2 §3 guardrails 8 and 10], [S3 §5 PDPL, WhatsApp]
- Check: deterministic
- Example: A mobile found only in a leaked spreadsheet → not stored. A mobile printed on the dealer's own contact page → stored, `publicly_listed: true`.
- Default or locked: locked

## H. Listing platforms first (owner, 21 Nov 2026)

### MM-041 · Read the industry's listing platforms first, then the map, then each company
- Rule: When `listing_platforms.<industry>` names platforms (sites that list many businesses of the industry in one place: DubiCars for car dealers, booking.com and Agoda for hotels, Houzz and Yellow Pages UAE for interior designers), read each platform for every emirate of the brief **before** the map sweep, page by page, up to `listings.max_pages_per_platform` pages and `listings.max_listings_per_platform` listings per platform and emirate. Then run the map sweep (MM-012 to MM-016), merge both (MM-043), and read each kept company's own website as before (MM-039).
- Why: One platform page lists 16 to 50 companies with their size signals, so it is the cheapest first source; the owner asked for platforms as the primary target and company-by-company reading alongside it.
- Source: [S27], [S28], [S29]; owner instruction 21 Nov 2026
- Check: deterministic
- Example: Hotels in Dubai: booking.com (Apify) and Agoda (Apify) first, then OpenStreetMap `tourism=hotel`, then each hotel's own site.
- Default or locked: default (platform list, limits)

### MM-042 · Platforms are read only with the owner's listing_scraping switch on
- Rule: Read no listing platform unless the campaign's `listing_scraping` switch is on (admin only, off by default). When it is off, skip every platform, map from the map sources only, and say so in the output (`platforms.status: skipped_switch_off`) and in the owner's chat.
- Why: booking.com, Agoda and most directories forbid automated collection in their terms of use. Reading them is a risk only the owner can accept, campaign by campaign.
- Source: [S30]; owner instruction 21 Nov 2026; decision record 2026-11-09 (accepted-risk switches)
- Check: deterministic
- Example: A hotel campaign with the switch off maps 60 hotels from OpenStreetMap and reports "Listing platforms (booking.com, agoda.com) were skipped".
- Default or locked: locked

### MM-043 · A platform row joins a map row on a shared phone or domain, or a close name at the same place
- Rule: Link a platform row to another row by the MM-023 keys (own domain, phone with a second signal). Otherwise compare names (core tokens, the industry's generic words removed) with rows in the same emirate and the same script: merge when the name similarity is at least `dedupe.review_threshold` and the two pins are within `listings.same_site_m`, or when it is at least `dedupe.auto_merge_threshold` and neither has a pin; send a near-identical name at a different place to review. A platform page is never the company's own website (MM-029) and never makes a branch of its own.
- Why: Platform rows rarely carry a phone or website, so their names and pins are the only keys; two independent sources agreeing on name and place is strong evidence of one business.
- Source: [S20], [S21] (blocking and thresholds, as MM-024)
- Check: deterministic
- Example: "Rove Downtown" (booking.com, pin 120 m away) and "Rove Downtown Hotel" (OpenStreetMap) → one company, sources from both.
- Default or locked: default (`listings.same_site_m`)

### MM-044 · Keep the platform data as evidence and size signals, and tell the owner where companies came from
- Rule: Every platform a company was found on is a `sources` entry of kind `listing` (platform, URL, time), and its business facts become size signals (`star_class`, `listing_rating` with its scale, `listing_review_count`, `rooms`, `price_band`, `listed_inventory`). The platform pages are kept in `external_ids.listing_urls`. Report how many companies came from each source and how many were on more than one, and post that line to the owner's chat.
- Why: The Qualifier scores size from public signals (MM-032), and the owner wants to see which platforms paid off.
- Source: [S1 MM row standard], owner instruction 21 Nov 2026
- Check: deterministic
- Example: "Found 180 hotels: 140 from booking.com, 60 from OpenStreetMap, 20 on both."
- Default or locked: default

### MM-045 · A platform-only company needs a name and a phone or website; read its listing page to find them
- Rule: A company found only on a platform is kept when it has a name and a public phone or its own website (MM-028); otherwise it is rejected as `platform_only`. Before rejecting, read the listing page (`listings.detail`) of platform rows that show no phone and no website, for platforms whose `detail` is `when_no_contact`, up to `listings.detail_max_per_run` pages a run (rows with more reviews or listed stock first, pages already in the campaign skipped). Read listing pages only at the platform reader's pace (MM-039); never log in, book or fill in a form other than the platform's public search.
- Why: Directory cards often hide the phone that the listing page shows (DubiCars), while booking.com and Agoda show no phone or website at all, so reading their pages would cost money for nothing.
- Source: [S28], [S29], MM-028, MM-039
- Check: deterministic
- Example: A DubiCars card has no phone; its dealer page's JSON-LD has the phone and the dealer's own website → kept, website read next.
- Default or locked: default (`detail` per platform, `listings.detail_max_per_run`)

### MM-046 · New platforms only through Gate 4
- Rule: The model may name extra listing platforms for an industry; any that are not configured go into ONE `listing_platforms.<industry>` Gate 4 proposal for the campaign (the configured list plus the new ones), with the reader's price and the terms-of-use risk. They are not read before approval, and a key already proposed for the campaign is not proposed again.
- Why: A new site is a new source with its own cost and terms; adding it silently would break MM-038 and MM-042.
- Source: [S2 §3a decisions], MM-038
- Check: deterministic
- Example: For clinics the model names okadoc.com and practo.com → one proposal; after approval they are swept in the next run.
- Default or locked: locked (approval needed)

---

## Handover schema (what Agent 2 receives)

```yaml
industry: {id, name, reason}            # MM-008
company:
  id, name, name_ar?, industry_id, also_fits: []   # MM-031
  website?: own-domain URL               # MM-029
  phones: [{e164, type, publicly_listed, seen_at_url}]  # MM-030
  emirate, city, address?
  branches: [{place_id, emirate, phone?}]            # MM-026
  group?: brand name
  size_signal: [{kind, value, source_url, observed_at}] | [{kind: none_found}]  # MM-032
  sources: [{kind: places|website|marketplace|register|association, url_or_id, retrieved_at}]  # MM-019, MM-028
  external_ids: {google_place_id}
rejected: [{source_ref, reason: no_contact|platform_only|closed|outside_geography|do_not_target|irrelevant_to_brief|duplicate}]
coverage: {sample_source, independence_note, sample, matched, point, ci95, unmatched: [{name, status}]}
```
