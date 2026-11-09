# Buyer Mapper (Agent 3): playbook v1.4

**Job ([S1]).** Find every person at each Priority 1 and 2 company who can approve, influence or champion buying our offer.

**Receives.** Qualified companies from Agent 2 (priority, scores, `buying_unit` for groups).

**Hands over.** All relevant people per company, each tagged with a buying role and a wave, with relevance and confidence ([S2 §6]).

**Acceptance rule (Agent 7).** Every person has a name, a title, a current company matching the target, a profile link and a role ([S1]).

**KPI.** SOP: decision makers found per Priority 1 company, on average, starting target **3+** ([S1]). PROJECT_CONTEXT: coverage of relevant decision makers per P1 company, **no fixed cap** ([S2 #10]). The playbook reports both and never pads (BM-037).

**How to read this file**
- Rule blocks follow the Qualifier and Copywriter playbooks: Rule, Why, Source, Check, Example, Default or locked.
  - `locked`: a guardrail or owner decision. It cannot be changed or proposed by the agent.
  - `default`: it changes only through a Gate 4 decision proposal ([S2 §3a]).
  - `Check`: `deterministic` (a code or test-set hard check), `judge` (LLM judge with `testset/rubric.yaml`), `ab_test` (only settled by live results).
- Numbers live in `../defaults.yaml`. Sources are in `SOURCES.md`. Points and thresholds marked "ours" are starting values, not researched numbers.

**What the research says, in one box**
- B2B buying is a group activity. CEB counted **5.4** stakeholders per purchase in 2014 and **6.8** in 2016 [S12][S13]. Forrester reports **13** internal people per decision (survey of 16,000+ buyers, 2024) [S15][S16], and in 2026 "13 internal stakeholders and nine external influencers" [S17]. In 2021, **63%** of purchases involved more than four people, up from 47% in 2017 (n > 950) [S18]. Gartner's "6 to 10 decision makers" is widely quoted but could not be read on Gartner's site [S5][S6].
- These samples are weighted to large and complex purchases. UAE SMEs are smaller and owner-led: **90%** of UAE private companies are family-owned (Dubai Media Office, citing the Ministry of Economy) [S19]. So the agent expects fewer people per company at SMEs and more at groups, and never invents roles to fill a number.
- Larger groups buy less easily: CEB found purchase likelihood falls to **30%** when more than five stakeholders are involved [S12]. Gartner (n = 632, 2024) found **73%** of buyers actively avoid suppliers who send irrelevant outreach [S7]. Every person on the map therefore needs a reason to care (BM-012).

---

## A. Scope and inputs

### BM-001 · Map only Priority 1 and 2 companies, inside the buying unit
- Rule: Map people only for companies the Qualifier marked P1 or P2 (P1 first). For a group row, map inside the Qualifier's `buying_unit` (e.g. the pre-owned division), not the whole group. Excluded and P3 companies are not mapped.
- Why: The SOP scopes the Buyer Mapper to P1 and P2. Mapping P3 spends research time where the Qualifier says a win is unlikely, and mapping a whole group finds people who do not own the problem.
- Source: [S1 Buyer Mapper job], [S4 Qualifier QL-014 buying unit]
- Check: deterministic (`B01_scope`)
- Example: AutoNova Pre-Owned (P1, `buying_unit: pre-owned division`) is mapped. A P3 tyre shop is not.
- Default or locked: default

### BM-002 · Name "the function" from the brief before mapping anyone
- Rule: Before the first company, write which function the offer touches and pick its title lists from `defaults.yaml role_maps`:
  - speed-to-lead offers: sales and lead handling
  - booking-assistant offers: front desk and patient or customer service
  - bookkeeping offers: finance and accounts

  "Runs the function" (W1) and "feels the pain daily" (W2) are read against that function only.
- Why: The SOP defines W1b and W2 by the function, not by seniority. The same "Finance Manager" is W1 for a bookkeeping offer and W3 for a WhatsApp-reply offer.
- Source: [S1 buying roles table], [S2 §4 Direction Brief]
- Check: deterministic (`B02_function_declared`)
- Example: Jewellery brand + bookkeeping offer → function = finance. Its Finance Manager is W1 "runs the function"; its Marketing Manager is W3.
- Default or locked: default

### BM-003 · No fixed number of people: everyone relevant, nobody padded
- Rule: Include every person who fits a buying role at the company. Never cap the map at a number ("top 3"), and never add a person without a role reason to reach a number.
- Why: Owner decision #10: reach the maximum number of relevant people; the Buyer Mapper decides who is relevant. The research shows real buying groups are larger than one or two people [S12][S13][S15], and the SOP sends them in waves so no company feels spammed.
- Source: [S2 §2 #10], [S1 "Find everyone; message in waves"]
- Check: deterministic (`B03_no_cap_no_pad`: every included person has a role and a relevance reason; no truncation in the run log)
- Example: A broker with a founder, a head of sales, two sales managers and a CRM manager → all five are mapped.
- Default or locked: locked (owner decision #10)

## B. Buying roles and waves

### BM-004 · Four buying roles, three waves
- Rule: Tag every person with exactly one primary buying role and its wave:

  | Role | Wave | Who (SOP) |
  |---|---|---|
  | `signer` | 1 | owner, founder, CEO, MD, or the head of the business unit in a large group |
  | `runs_function` | 1 | GM, head of sales, head of operations (of the function in BM-002) |
  | `feels_pain` | 2 | the manager who handles the problem hands-on |
  | `influencer` | 3 | marketing, finance, IT, or a partner who would be asked for an opinion |

  A person holding two roles keeps the lower wave number and lists the other in `also_roles`.
- Why: These are the SOP's roles and waves. Two roles in one person is normal at owner-led SMEs (BM-006).
- Source: [S1 buying roles and waves]
- Check: deterministic (`B04_role_wave_consistent`)
- Example: Owner who also signs as "General Manager" → `buying_role: signer`, `also_roles: [runs_function]`, wave 1.
- Default or locked: default (the wave definitions are SOP defaults, changeable via Gate 4)

### BM-005 · Titles decide the role, not platform seniority tags
- Rule: Assign the role from the person's own title (verbatim, English or Arabic) against the role map. Ignore platform seniority labels such as "Owner", "CXO" or "Director" filters, and never use a seniority filter to search.
- Why: The SOP notes seniority tags hide many real owners. In family firms the owner often uses "Partner", "Manager" or no title at all.
- Source: [S1 standards; tools "no seniority filter"]
- Check: deterministic (`B05_title_verbatim`: the title field equals the source text; role derived from the role map or a `how_judged` note)
- Example: A public profile shows "Partner, Dune Line Motors". It is mapped as `signer` from the title, though no platform tag says owner.
- Default or locked: default

### BM-006 · Read titles against the company's size and structure
- Rule: Interpret titles by company type:
  - **Owner-led SME** (one site, no group): the owner/partner is the signer; a "General Manager" is the signer if no owner is found, otherwise `runs_function`.
  - **Mid-size** (several branches): MD/CEO = signer; GM or head of sales = `runs_function`; branch or showroom managers = `feels_pain`.
  - **Group** (several business units): the business-unit head is the signer (BM-008); group chairman and group CEO are `group_level` (not waved by default).

  Ambiguous titles ("Director", "Manager" without a function, "Partner" at a large firm) get `role_confidence: probable` with a `how_judged` note.
- Why: The same title means different authority at different sizes. The SOP signer list itself switches to "the head of the business unit in a large group".
- Source: [S1 signer row], [S22] (group title pattern), [S4 Qualifier size signals]
- Check: judge (`role_fit`)
- Example: "General Manager" at a single-showroom dealer with no owner found → `signer`, `role_confidence: probable`.
- Default or locked: default

### BM-007 · Family businesses: titled family members sign, a hired CEO runs
- Rule: In family-owned companies:
  - family members with Chairman, Vice-Chairman, Managing Director, Partner or Owner titles are `signer`;
  - a non-family CEO or GM who runs operations is `runs_function` (W1) unless the source shows they sign;
  - a family member without a business title in a public source is **not** mapped.

  Never infer family membership, or a role, from a shared surname alone.
- Why: 90% of UAE private companies are family-owned [S19]. A real Gulf group shows the pattern: family members as Chairman, Vice-Chairman and MD, a professional CEO running the operating company [S22]. Gulf founders are described as "not highly participatory" decision makers [S21], so the senior family title holds the signature. Family (Āl) names are shared by large families and tribes (BM-026).
- Source: [S19], [S21], [S22], [S20] (family firms are a legal category since 2023)
- Check: judge (`role_fit`), deterministic (`B07_no_surname_inference`: no person is added from a surname match only)
- Example: "Saeed Al Tayer, Managing Director" → signer. A different "Al Tayer" with no title on any public source → not mapped.
- Default or locked: default

### BM-008 · Franchise and dealer groups: the unit head signs, not the group owner
- Rule: For a dealer group with a separate used-car or pre-owned unit, the signer is the head of that unit (titles such as "Managing Director, Automall", "Director, Certified Pre-Owned", "General Manager, CPO"). Record group chairman, group CEO and brand MDs above the unit as `group_level`, not waved. If no unit head is found, propose (Gate 4) waving one `group_level` person; never wave the whole group board.
- Why: The SOP worked example says the signer at franchise groups is the national used-car manager, not the group owner. Public pages show UAE groups run pre-owned units with their own MD: Al-Futtaim Automall has had a named MD continuously since at least 2017 [S23][S24][S25]; Arabian Automobiles and Juma Al Majid opened separate certified pre-owned operations [S26][S27].
- Source: [S1 worked example], [S23], [S24], [S25], [S26], [S27]
- Check: deterministic (`B08_group_level_not_waved`)
- Example: Group "AutoNova" → "Managing Director, AutoNova Pre-Owned" = signer W1; "Chairman, AutoNova Group" = `group_level`.
- Default or locked: default

### BM-009 · Wave 2 is a manager who handles the problem, not front-line staff
- Rule: `feels_pain` (W2) is a manager or supervisor whose duties include the problem (sales manager, showroom manager, call-centre or CRM manager, front-desk or patient-relations supervisor, chief accountant). Individual contributors (sales executives, agents, receptionists, junior accountants) are not mapped by default.
- Why: The SOP defines W2 as "the manager who handles the problem hands-on". Individual contributors rarely approve or champion a purchase, and messaging many of them makes the company feel spammed.
- Source: [S1 W2 row; "no company feels spammed"]
- Check: deterministic (`B09_w2_is_manager`: title contains a manager/supervisor/head term from `role_maps.manager_terms`)
- Example: Clinic "Front Desk Supervisor" → W2. Clinic "Receptionist" → not mapped.
- Default or locked: default

### BM-010 · Wave 3 influencers need a public tie to the company
- Rule: `influencer` (W3) covers marketing, finance, IT, and external partners (a marketing agency, an outsourced accountant, an auditor) who would be asked for an opinion. Map an external partner only if a public source ties them to this company (case study, press release, credit on the website).
- Why: The SOP names partners as influencers, but an untied partner is a guess, and a guess fails the acceptance rule.
- Source: [S1 W3 row], [S1 Agent 7 acceptance rule]
- Check: deterministic (`B10_partner_tied`)
- Example: The broker's website credits "Website and leads by PixelDune Agency" → the agency's founder can be W3 with that URL as the tie.
- Default or locked: default

### BM-011 · Record mobiliser signals; never guess mobiliser or talker
- Rule: Before contact, do not label anyone a mobiliser or a talker. Record public signals that someone drives change in the function (posted about response times, recently hired into the function, launched a new process) as `mobilizer_signals` with a source URL. They may order people inside a wave; they never remove anyone.
- Why: CEB found that of seven stakeholder profiles, three are mobilisers and three are talkers who lead reps "on a long path to a dead-end" [S11]. Profiles are known from conversation, not from a title, and the detailed CEB figures could not be verified [S9][S10].
- Source: [S11], [S9], [S10]
- Check: judge (`evidence_use`), deterministic (`B11_signal_sourced`)
- Example: Sales manager's public post "we cut WhatsApp reply time this quarter" (dated, URL) → `mobilizer_signals: [{url, observed_at}]`.
- Default or locked: default

### BM-012 · Every person carries a one-line relevance reason
- Rule: Write one sentence per person saying why the problem matters to them in their role (for example "runs the showroom team that answers WhatsApp enquiries"). No reason, no row.
- Why: Irrelevant outreach is punished: 73% of buyers in Gartner's 2024 survey actively avoid suppliers who send it [S7]. The reason also feeds the Person Profiler and Copywriter.
- Source: [S7], [S2 §6 "relevance and confidence"]
- Check: deterministic (`B12_relevance_present`), judge (`role_fit`)
- Example: `relevance: "Head of Sales; enquiry handling across 3 branches reports to him"`.
- Default or locked: default

## C. Waves in time

### BM-013 · Find all waves now; message them in order
- Rule: Research W1, W2 and W3 in the same pass. Set `wave_schedule` per company:
  - W1 starts first;
  - W2 starts `waves.wave2_delay_days` (3) after W1's first touch;
  - W3 becomes eligible only if nobody at the company has replied, `waves.wave3_after_days_from_w2_start` (8, ours) after W2 started.

  A reply from anyone, on any channel, holds every un-started wave at that company.
- Why: The SOP: "Find everyone; message in waves." W2 three days later, W3 only if no one has replied, and a reply stops the sequence for everyone at the company. The worked example's gap ("Waves 2 and 3 not searched") is what this rule prevents.
- Source: [S1 Buyer Mapper standards; Conversation standards; worked example status], [S2 §6]
- Check: deterministic (`B13_wave_schedule`)
- Example: W1 first touch 10 Nov → W2 from 13 Nov → W3 from 21 Nov only if no reply.
- Default or locked: default (the timings); the hold-on-reply part follows the Conversation Manager's SOP rule

### BM-014 · Re-map on change, not on a calendar
- Rule: Re-run mapping for a company when:
  - a contact bounces or replies "no longer here";
  - Agent 7 finds a LinkedIn current-company mismatch;
  - a job change is seen;
  - the company is restarted after the 60-day cold pause.
- Why: People move, and the SOP restarts cold companies with fresh research. Improvements are triggered by results, not dates ([S2 #12]).
- Source: [S1 Conversation "Pause 60 days, fresh research"], [S2 #12]
- Check: deterministic (`B14_remap_trigger`)
- Example: "Ahmed left us in August" reply → company re-mapped; Ahmed `ended_at` set.
- Default or locked: default

## D. Sources and conduct

### BM-015 · Research is read-only and human-paced
- Rule: Research only reads, at `pacing` limits. Never send connection requests, follow, like, message, export, or trigger a profile-view notification. Never fill a form on the target's site. LinkedIn profiles are read only as BM-016 allows (owner decision D1):
  - through Unipile, one profile at a time, with `notify: false`;
  - only from a healthy account (no open warning, not resting) in the LinkedIn pool; the one Sales Navigator account may be used even if it is the founder's own (owner decision G1, CO-057);
  - Sales Navigator search and lead data first (title, tenure, activity); a full profile only when they aren't enough, saying what was missing, and only for people on the approved target list who will be messaged;
  - within the 50-a-day full-profile read cap per account, shared with the Contact Finder and Person Profiler and counted inside the account's one daily budget (CO-057 v1.2, enforced in code); stop an account's lookups at its first warning;
  - no exports or bulk pulls through any account.
- Why: A hard guardrail: research is read-only and human-paced, with no connection requests or exports during research. Owner decision D1 accepts reading profiles through our own accounts at a modest pace, so a read through a pool account is allowed; a write action, a bulk pull or a visible view is not. The accounts send for the Channel Operators, so research must not put them at risk.
- Source: [S2 §3 guardrail 8], [S1 Buyer Mapper standards], [S3 D1]
- Check: deterministic (`B15_read_only`: the run log has no write action, no export, no search through an account, no notify=true view, and no lookup beyond the cap or after a warning)
- Example: The agent looks up one profile through Unipile from a healthy pool account (`notify: false`), records title and company, and moves on.
- Default or locked: **locked**

### BM-016 · Use only sources whose terms allow it, or whose risk the owner accepted
- Rule: Use a source for people only if its terms allow our use, or the owner has accepted the risk:
  - **Not used:** the DMCC Business Directory (its terms forbid copying it for email or telephone marketing [S30]); leaked or breached data; bought LinkedIn dumps; bulk scraping through any account.
  - **LinkedIn profiles (owner decision D1):** only when the campaign's `linkedin_profile_reading` switch is on. The adapter registry refuses LinkedIn profile readers when it is off; the agent never reads or changes the switch. Read in this order:
    1. a Unipile profile lookup through our own accounts, at a modest pace (BM-015);
    2. an Apify LinkedIn profile scraper, only when Unipile can't get that person's profile (an error, no profile, or no current position). A used-up cap is not a reason to use Apify: wait for the next day. If a campaign's reads have waited more than 24 hours, the system raises one Gate 4 proposal to use Apify for that campaign; Apify is refused until it is approved (CO-057 v1.2).

    A search engine's preview of a LinkedIn profile (the result snippet) is **not** a profile read: it uses no account of ours and does not count toward the cap. It is a valid public source when it shows the current company and that matches (owner decision G2).

    No other LinkedIn reader: our own fetcher does not open linkedin.com pages logged out. Keep only name, title, company, position dates and URL; never bulk-copy.
  - **Switch off:** no LinkedIn profile is read by any means; public web only. A LinkedIn URL that the person or company publishes may be recorded as a link, unread.
- Why: Public does not mean free to reuse. LinkedIn's User Agreement forbids scraping and copying [S35], and a court found hiQ in breach of it [S36]. Owner decision D1 accepts the risk of reading profiles, as B2 did for invitations and messages, and names two readers in order: Unipile, then Apify. Logged-out page reading was dropped in v1.1: D1 does not name it, a plain fetch of linkedin.com would bypass the adapter registry's switch check, it carries the same terms risk, and logged-out visitors often can't see the full profile [S34].
- Source: [S30], [S34], [S35], [S36], [S2 §3 guardrail 8], [S3 D1]
- Check: deterministic (`B16_source_allowed`: every source type is in `sources.allowed`; every LinkedIn read is a `linkedin_profile` adapter call, Unipile before Apify, with the switch on)
- Example: A DMCC directory entry lists "Gold Line Jewellery, CEO: R. Menon" → not used; the company's own "About us" page naming the CEO is used. With the switch off, the CEO's LinkedIn URL from the "About us" page is kept as a link but not read.
- Default or locked: **locked**

### BM-017 · Prefer the strongest public source for identity and role
- Rule: Use sources in this order of strength (points in BM-028):
  1. official records that name a manager or owner (licence and free-zone registers, where they show names);
  2. the company's own website (team, about, leadership pages) and its own press releases;
  3. a LinkedIn profile (read under BM-016) whose current position links to the company page;
  4. independent press within 24 months;
  5. marketplace or directory profiles (dealer pages, broker listings, clinic listings);
  6. a Google review reply signed with a name.

  Registers: the federal National Economic Register searches licences by name, number and activity [S28]; whether it, Dubai's licence search [S29], ADGM [S31] or DIFC [S32] show owner or director names was **not verified**. Record what a register actually showed; never assume it.
- Why: Official and own-domain sources are the hardest to fake and the most likely current. Press and directories age.
- Source: [S28], [S29], [S31], [S32], [S33], [S1 tools]
- Check: judge (`source_quality`)
- Example: Team page names "Dr Leila Haddad, Medical Director & Founder" → strength 2 source.
- Default or locked: default

### BM-018 · Google review replies do not name the replier by default
- Rule: Treat a Google review reply as the business speaking. Only a reply **signed** with a person's name and title ("— Omar, General Manager") is a person signal, worth `identity.google_signed_reply` points, and it needs a second source for the role.
- Why: Google's help says owner replies appear as the business, and the replier's personal name is not shown [S33]. A signature is self-reported and unverifiable on its own.
- Source: [S33]
- Check: deterministic (`B18_reply_signal_capped`)
- Example: Reply signed "Omar – GM" plus Omar's LinkedIn profile at the dealer → included; the reply alone → `low` at most.
- Default or locked: default

### BM-019 · Search in English and Arabic
- Rule: Search company and title terms in both scripts (`role_maps.*.ar`), and record the Arabic name when a source gives it (`name_ar`). Keep Arabic and Latin names as separate fields; never machine-transliterate one into the other as if it were sourced.
- Why: UAE companies publish in both languages, and Arabic-only pages are common for owners and licence records. A transliteration we made up is not a source.
- Source: [S37], [S38], [S4 Market Mapper MM-025]
- Check: deterministic (`B19_languages_searched`)
- Example: "مدير المبيعات" on an Arabic team page → sales manager, `name_ar` stored as written.
- Default or locked: default

### BM-020 · A front-line ask is not a default method
- Rule: Do not ask the company's staff who decides as part of default research. It is allowed only through an approved Gate 4 proposal, under our true identity, and never inside a mystery-shop or customer persona.
- Why: The SOP lists "asking the company's front line who decides" as a tool, but it is contact, not read-only research. Owner decision A4 keeps named staff out of proxy findings. Asking under a customer pretence to extract staff names would breach both.
- Source: [S1 tools], [S2 §3 guardrails 8 and 9], [S3 A4]
- Check: deterministic (`B20_no_front_line_ask_without_approval`)
- Example: No signer found at a clinic → the agent writes a proposal: "ask reception, as Paralax, who handles patient-communication tools".
- Default or locked: locked (never under a persona); the method itself is default-off (Gate 4)

## E. Entity matching (is this the right person, at this company, now?)

### BM-021 · Current company must match the target
- Rule: Count a person only if a source ties them to the target by one of:
  - own domain (team page, an email on the company domain);
  - a link to the company page;
  - the company phone;
  - exact brand name plus emirate.

  Generic company names ("Al Noor", "Prime", "Star") need a second signal: same website, area or phone.
- Why: This is the Agent 7 acceptance rule and the SOP standard. A wrong-company person puts a false premise in a first message.
- Source: [S1 standards; acceptance rule], [S4 Qualifier QL-006]
- Check: deterministic (`B21_company_match`)
- Example: LinkedIn shows "Sales Manager at Al Noor Motors", with no company link or location → excluded `generic_name_no_second_signal`.
- Default or locked: **locked**

### BM-022 · "Current" has a date
- Rule: A source shows a current role only if:
  - a profile position has no end date;
  - a team page is live when read;
  - press is dated within `matching.press_current_max_months` (24, ours).

  Older press counts only with a fresh corroborating source. A position with an end date is `not_current`.
- Why: People change jobs. A two-year-old press quote is a lead to check, not a fact.
- Source: [S1 acceptance rule "current company"], [S41] (a missing or stale field carries no weight)
- Check: deterministic (`B22_current`)
- Example: 2019 press: "Simon, GM of CPO" with nothing newer → not mapped; flagged `stale_only`.
- Default or locked: default

### BM-023 · One human, one Person record, possibly many companies
- Rule: Merge two observations into one Person only if they share:
  - a profile URL;
  - a contact detail;
  - or the same canonical name (BM-024) at the same company.

  The same name at two companies is two people unless a shared identifier links them. One person may hold roles at several companies (Gulf owners often own several businesses), so link the Person to each company.
- Why: False merges send one person's facts to another; missed merges message the same owner twice. Record linkage needs a shared identifier, not name similarity alone [S41][S42].
- Source: [S41], [S42], [S4 `people` / `leads` model]
- Check: deterministic (`B23_merge_rule`)
- Example: "Rashid Al Mansoori, Partner" at two brokerages with the same LinkedIn URL → one Person, two company links.
- Default or locked: default

### BM-024 · Compare Arabic names by canonical key
- Rule: Build a `name_key` for matching:
  - case-fold;
  - strip honorifics (`names.honorifics`: Sheikh, Sheikha, Dr, Eng., H.E.);
  - drop the particles Al/El/Al-, bin/ibn/bint and Abu as joiners;
  - map spelling variants to one canonical form (`names.variants`, e.g. Mohammed, Muhammad, Mohamed, Mohamad → `muhammad`).

  Compare Latin with Latin and Arabic with Arabic. A name-key match is evidence of the same name, never on its own evidence of the same person.
- Why: One Arabic name, محمد, has at least nine Latin spellings, and the SAS matching study stripped "Abdel, Al, El, Abu" and mapped variants to one canonical form [S38]. Rules alone were not enough for them, so a lexicon is used [S38][S39].
- Source: [S38], [S39], [S37], [S4 Market Mapper MM-025]
- Check: deterministic (`B24_name_key`)
- Example: "Mohamed El Sayed" and "Muhammad Al-Sayed" → same `name_key: muhammad sayed`.
- Default or locked: default

### BM-025 · Know the parts of an Arabic name
- Rule: Parse names as given name (ism) + father's name, often joined by bin/bint + family or tribal name (often with Al). Store the name as the source writes it. For matching, the given name plus the family name is the core; the father's name helps tell apart two people with the same core.
- Why: IFLA's guide sets out ism, nasab (ibn/bin + father), laqab and nisba, and says the family-style elements are the most consistently used [S37]. In Gulf usage "bin" is still common in full names, so a "bin" chain is a strong tie-breaker.
- Source: [S37]
- Check: judge (`matching_quality`)
- Example: "Khalid bin Rashid Al Nuaimi" and "Khalid Al Nuaimi" → possible same person; the father's name is checked if a second source gives it.
- Default or locked: default

### BM-026 · A shared family name is weak evidence
- Rule: Do not treat a family name (especially Āl names) as linking two people, and do not infer kinship or role from it. "Sheikh" and "Sheikha" are honorifics with several meanings (ruling family, tribal elder, religious scholar); record them in `honorific` and set `flags: [honorific_sheikh]` for human review before any outreach.
- Why: Family and tribal names are shared widely, and "Sheikh" can denote a scholar, a respected elder or a tribal leader [S40]. Messaging a ruling-family member cold is a reputational risk the playbook does not decide alone.
- Source: [S37], [S40]
- Check: deterministic (`B26_honorific_flag`)
- Example: "Sheikh Ahmed Al Q., Chairman" → mapped as signer with `flags: [honorific_sheikh]`; Agent 7 does not hand over until a human clears it.
- Default or locked: default

### BM-027 · Rare names need less proof, common names need more
- Rule: If the canonical name is common (both the given and the family part are in `names.common_given` / `names.common_family`), raise every confidence threshold by `confidence.common_name_level_shift` (2 points), which in practice means one more independent source per level (BM-028).
- Why: In Fellegi–Sunter record linkage, agreement on a rarer value carries a larger weight [S41]. "Mohammed Ali, Sales Manager" in Dubai matches many people.
- Source: [S41], [S42]
- Check: deterministic (`B27_common_name_penalty`)
- Example: "Mohammed Ali, Sales Manager" with one linked LinkedIn profile (3 points) is below the shifted `low` threshold (4) and is not handed over until a second source agrees. A rare name with the same source is `low`.
- Default or locked: default

## F. Confidence

### BM-028 · Identity confidence from independent agreeing sources
- Rule: Sum points over independent sources (`confidence.points`), minus conflicts:
  - team page or own press **+4**
  - official register naming the person **+4**
  - LinkedIn profile, current position linked to the company page **+3** (name-only company text **+1**)
  - independent press ≤ 24 months **+2**
  - marketplace or directory profile **+2**
  - Google reply signed with a name **+2**
  - Arabic and English names from two sources agree **+1**
  - another current employer that conflicts **−4**
  - an end date on the target position **−6**

  Levels: `high` ≥ 6 with at least one +3 or +4 source; `medium` 4–5; `low` 2–3; below 2 → not handed over. A common name (BM-027) moves each level up by 2.
- Why: Fellegi–Sunter link weights add the log ratios of agreement probabilities and split decisions into link, possible link and non-link [S41]. Integer points are a readable stand-in. The values are ours, set so the SOP's three levels (36 high, 22 medium, 24 low in the dealer run [S1]) are reproducible, and are recalibrated in BM-031.
- Source: [S41], [S42], [S1 worked example]
- Check: deterministic (`B28_confidence`)
- Example: Team page (+4) + LinkedIn linked (+3) = 7 → `high`. LinkedIn name-only (+1) + dealer profile (+2) = 3 → `low`.
- Default or locked: default (points and thresholds are ours)

### BM-029 · Copies are one source
- Rule: Count a source once however often it is copied: a press release on the company site, Zawya and a trade site is one source. Two sources are independent only if neither copies the other.
- Why: Record-linkage weights assume independent comparisons [S41]. Syndicated copies would inflate confidence with no new evidence.
- Source: [S41], [S4 Qualifier QL-008]
- Check: deterministic (`B29_independent_sources`)
- Example: The Automall MD release on the company site and on Zawya → one source, +4.
- Default or locked: default

### BM-030 · Role confidence is separate from identity confidence
- Rule: Also set `role_confidence`:
  - `certain`: the title maps directly in the role map;
  - `probable`: an ambiguous title, judged with a note;
  - `uncertain`: the title is missing or contradictory.

  An `uncertain` role is never W1; it waits for Agent 8's profile or a second source.
- Why: We can be sure who someone is and still unsure what they decide. Mixing the two hides which one failed.
- Source: [S1 "titles decide the role"], [S2 §6 "relevance and confidence"]
- Check: deterministic (`B30_role_confidence`)
- Example: "Director" at a 3-branch broker, no function → `role_confidence: probable`, `how_judged: "only director on the team page; no owner or CEO found"`.
- Default or locked: default

### BM-031 · Calibrate confidence from what Agent 7 and replies find
- Rule: Log every mapping error found downstream (LinkedIn current-company mismatch, "wrong person", "left the company", bounce "no such user" for a correct-pattern address). If more than `confidence.max_error_rate_high` (10%, ours) of `high` people in a batch of ≥ 30 are wrong, trigger a recalibration proposal that changes one point value.
- Why: Confidence is only useful if `high` is usually right. Changes are made one variable at a time, on results ([S2 #12], guardrail 5).
- Source: [S2 §3 guardrail 5; §2 #12], [S41]
- Check: deterministic (`B31_calibration_trigger`)
- Example: 4 of 30 `high` were wrong (13%) → proposal: "LinkedIn name-only +1 → 0".
- Default or locked: default

## G. Handover, data and KPI

### BM-032 · The handover is complete or it does not go
- Rule: Each person row carries:
  - `full_name` (as the source writes it) and `name_ar` if found;
  - `title` (verbatim);
  - `company_id` and `match_keys`;
  - `profile_url`;
  - `buying_role`, `also_roles`, `wave`;
  - `relevance`;
  - `identity_confidence` with points and source ids;
  - `role_confidence`;
  - `sources` [{id, type, url, observed_at, published_at?}];
  - `flags`;
  - the version stamp.

  Incomplete rows stay with the Buyer Mapper.
- Why: Agent 7's acceptance rule rejects rows without name, title, matching current company, profile link and role. The share sent back is the Buyer Mapper's quality measure.
- Source: [S1 acceptance rule], [S4 `people` / `leads` fields]
- Check: deterministic (`B32_handover_complete`)
- Example: See the output schema at the end of this file.
- Default or locked: **locked**

### BM-033 · The profile link need not be LinkedIn
- Rule: `profile_url` is the best public page about this person at this company: a LinkedIn profile if one matches (read under BM-016, or published by the person or company when the switch is off), otherwise the team page, press release or directory profile. "Not on LinkedIn" is a flag (`no_linkedin`), not a rejection.
- Why: In the dealer run, 33 of 115 dealers had no one on LinkedIn [S1]. Dropping them would remove owner-led SMEs, often the best prospects.
- Source: [S1 worked example]
- Check: deterministic (`B33_profile_link`)
- Example: Jewellery founder known only from the brand's "Our story" page → `profile_url` = that page, `flags: [no_linkedin]`.
- Default or locked: default

### BM-034 · Keep only work identity; no sensitive or private data
- Rule: Store only what outreach needs: name, title, company, work role, public work URLs and the sources. Never store:
  - personal social accounts, home address, family members, photos;
  - nationality, religion or ethnicity inferred from a name;
  - health, or any other sensitive data.
- Why: UAE PDPL Art. 5 requires a specific purpose and data "sufficient and limited" to it [S43][S44]. Inferring origin or religion from a name is both inaccurate and sensitive.
- Source: [S43], [S44], [S2 §3 guardrails 7 and 8]
- Check: deterministic (`B34_minimal_fields`: no fields outside the schema)
- Example: A public profile shows a personal Instagram and a hometown → neither is stored.
- Default or locked: **locked**

### BM-035 · Do-not-contact and erasure survive re-mapping
- Rule: Check every person against the do-not-contact list and erased people (`people.erased_at`) before adding them. A person who asked to stop or to be deleted is never re-added from a new source.
- Why: Guardrail 7: do-not-contact is honoured on every channel immediately, and personal data is deleted on request. Re-mapping must not resurrect them.
- Source: [S2 §3 guardrail 7], [S43] (PDPL Art. 15 erasure, Art. 17 objection to direct marketing)
- Check: deterministic (`B35_dnc_respected`)
- Example: Erased "Nadia K." appears on a new press page → skipped, logged `dnc_or_erased`.
- Default or locked: **locked**

### BM-036 · No named person found: keep the company reachable, say so
- Rule: If no person reaches `low` confidence, create a company-level contact (`is_company_contact: true`, no name) for Agent 7 to fill with role addresses or listed numbers (owner decision A5), and flag `no_named_person`. Do not invent a "Manager" placeholder.
- Why: A5 accepts role addresses only for company-level contacts. A placeholder person would break the acceptance rule and the evidence rule.
- Source: [S3 A5], [S1 acceptance rule]
- Check: deterministic (`B36_company_contact_fallback`)
- Example: A small clinic with only "info@" and a landline → one company-level contact, `flags: [no_named_person]`.
- Default or locked: default

### BM-037 · Report the KPI two ways, and never pad
- Rule: Report per campaign:
  - decision makers (W1 signer + runs_function) per P1 company, averaged (SOP target 3+);
  - coverage: the share of P1 companies with ≥ 1 W1 signer at `medium` or `high`;
  - the confidence mix and the share flagged `no_linkedin` or `no_named_person`.

  A company below 3 is reported as it is.
- Why: The SOP KPI (3+) and owner decision #10 (no fixed number) agree only if 3+ is a measurement, not a quota. Padding would break the evidence rule and spam the company.
- Source: [S1 KPI], [S2 #10]
- Check: deterministic (`B37_kpi_report`)
- Example: 115 dealers: 36 high, 22 medium, 24 low signers; coverage (medium+) = 58/115 = 50%.
- Default or locked: default (the 3+ target); locked (no padding, BM-003)

### BM-038 · Every decision is logged and stamped
- Rule: Log each inclusion, exclusion, merge and role choice with inputs, options, choice and reason. Stamp the output with `{playbook: <the CHANGELOG version>, defaults_sha256}`.
- Why: The Analyst ties outcomes to playbook versions and needs the decision log (§3a).
- Source: [S2 §3a decision log; §9]
- Check: deterministic (`B38_version_and_log`)
- Example: `{person: P3, decision: exclude, reason: not_current, evidence: [S-2]}`.
- Default or locked: **locked**

### BM-039 · Escalate what the playbook does not decide
- Rule: Send to a human instead of deciding:
  - `honorific_sheikh` people;
  - government officials named in a company role;
  - conflicting sources the points cannot settle (score 2–3 with a −4 conflict).
- Why: Guardrail 11: escalate anything the agent isn't confident about.
- Source: [S2 §3 guardrail 11], [S40]
- Check: deterministic (`B39_escalations`)
- Example: Two sources give two different current employers → `decision: escalate`.
- Default or locked: default

### BM-040 · Big-company research numbers are context, not quotas
- Rule: Never use research group sizes (CEB 6.8, Forrester 13, Gartner 6–10) as a target or a message claim. They justify mapping beyond one person, nothing more.
- Why: The samples are enterprise-weighted and some figures could not be verified on the publisher's own site [S5][S6][S8]. Owner decision #10 already sets the policy.
- Source: [S5], [S12], [S13], [S15], [S17], [S2 #10]
- Check: judge (`evidence_use`)
- Example: A 4-person clinic has 2 relevant people → map 2; "Forrester says 13" is not a reason to look for 11 more.
- Default or locked: default

---

## Output schema (per company)

```yaml
company_id: str
buying_unit: str|null
function: sales|front_desk|finance            # BM-002
people:
  - person_id: str
    full_name: str                             # as written in the source
    name_ar: str|null
    name_key: str                              # BM-024
    honorific: str|null
    title: str                                 # verbatim
    company_match_keys: [domain|company_page|phone|brand_emirate]
    profile_url: str                           # BM-033
    buying_role: signer|runs_function|feels_pain|influencer
    also_roles: [..]
    wave: 1|2|3
    relevance: str                             # one sentence, BM-012
    identity_confidence: {level: high|medium|low, points: int, sources: [sid]}
    role_confidence: certain|probable|uncertain
    how_judged: str|null
    mobilizer_signals: [{url, observed_at}]
    sources: [{sid, type, url, observed_at, published_at?, copy_of?: sid}]
    flags: [no_linkedin|honorific_sheikh|common_name|stale_only]
group_level: [{full_name, title, source}]      # BM-008, not waved
excluded: [{observation_id, reason: not_current|wrong_company|generic_name_no_second_signal|irrelevant_role|individual_contributor|dnc_or_erased|below_threshold|surname_only}]
company_contact: {created: bool, reason: no_named_person}|null
wave_schedule: {w1: date, w2_from: date, w3_eligible_from: date, w3_condition: no_reply}
decision: map|escalate
version: {playbook: "1.4", defaults_sha256: str}
```
