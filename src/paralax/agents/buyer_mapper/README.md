# Agent 3: Buyer Mapper (knowledge base)

This folder is the Buyer Mapper's training material from the 9 Nov 2026 research sprint (a cited playbook, defaults, worked examples and a test set) and, since 10 Nov 2026, its code (see "Code" at the end).

```
buyer_mapper/
├── defaults.yaml              role maps per function (en/ar), name variants and honorifics, confidence points, waves, pacing; each commented with its rule id
├── playbook/
│   ├── PLAYBOOK.md            v1.4: 40 rules BM-001 to BM-040 + the output schema
│   ├── SOURCES.md             S1 to S44: citations, URLs, what was taken, status (accessed 9 Nov 2026)
│   └── CHANGELOG.md           versions, plus the SOP and owner-decision conflicts waiting for a human
├── examples/
│   ├── good/*.yaml            10 good examples (dealers incl. a franchise group, clinics, brokers, jewellery, car rental)
│   └── bad/*.yaml             10 bad examples (output_given vs output_expected)
└── testset/
    ├── cases/*.yaml           20 cases: 19 mapping cases + 1 calibration case
    ├── rubric.yaml            36 hard checks (B01 to B39) + 5 judge criteria with anchors
    └── pass.yaml              hard checks 100%, judge mean >= 4.0 (starting values; judge calibration deferred)
```

## The model in one screen
- **Scope:** P1 then P2 companies, inside the Qualifier's buying unit. **No cap and no padding** (owner decision #10, locked).
- **The function** comes from the offer: sales (speed-to-lead), front desk (booking) or finance (bookkeeping).
- **Roles → waves** (SOP):
  - `signer` (W1): owner, founder, CEO, MD, or the business-unit head in a group;
  - `runs_function` (W1): GM, head of sales or operations;
  - `feels_pain` (W2): the hands-on manager;
  - `influencer` (W3): marketing, finance, IT, a tied partner.
  - W2 starts 3 days after W1; W3 only if nobody replied (8 days after W2 starts, our default). Any reply holds un-started waves.
- **Titles decide the role**, read against company size: owner-led SME, mid-size, group. Family firms: titled family members sign, a hired CEO/GM runs. Dealer groups: the pre-owned unit head signs; group executives are `group_level`, not waved.
- **Matching:** current company tied by domain, company page, phone or brand + emirate; generic names need a second signal; Arabic names compared by canonical key; a shared family name proves nothing; "Sheikh" is flagged for a human.
- **Identity confidence:** points per independent source.
  - Own site or official register +4; LinkedIn linked to the company page +3; press, directory or signed review reply +2; name-only LinkedIn +1.
  - Conflicts −4; an ended position −6.
  - Levels: high ≥ 6 (with a +3/+4 source), medium 4–5, low 2–3. Common names shift each threshold by +2.
  - **Role confidence** is a separate field.
- **Conduct (locked):** read-only, human pace; no connection requests, exports, searches through accounts or visible profile views; forbidden sources (DMCC directory, leaked data, bulk scraping); only work identity is stored.
- **LinkedIn (owner decision D1):** only with the `linkedin_profile_reading` switch on. Unipile lookups first (one at a time, `notify: false`, healthy pool accounts (the Sales Navigator account included, even if it is the founder's, G1), ≤ 50 research lookups per account per day shared with Agents 7 and 8, stop on a warning); Apify only when Unipile can't get the profile; no logged-out page reading. Switch off: public web only.

## Test-case schema (`testset/cases/bm-tc-NNN_*.yaml`)
```yaml
id: bm-tc-NNN
title: what is being tested
tags: [<industry>, roles|waves|function|franchise|family_business|matching|merge|arabic|generic_name|common_name|honorific|confidence|sources|read_only|dnc|calibration|escalation, ...]
rules: [BM-0xx]
input:
  today: YYYY-MM-DD
  campaign: {industry, offer_type: speed_to_lead|booking_assistant|bookkeeping_outsourcing, function: sales|front_desk|finance, do_not_contact?: [names]}
  company: {id, name, website?, phones?: [E.164], emirate, area?, priority: 1|2, group?, buying_unit?}
  observations:                                   # raw sightings of people, before matching
    - id: P1
      name: str
      name_ar?: str
      title: str|null                             # verbatim
      erased_at?: ISO-8601                        # person previously erased (BM-035)
      sources:
        - {sid?, type: company_website|company_press_release|official_register|linkedin_profile|independent_press|marketplace_profile|google_review_reply_signed|dmcc_business_directory,
           url?, observed_at?, published_at?, company_link?: bool, current?: bool, company?: str, started?: YYYY-MM,
           location?, phone?, copy_of?: sid, signed_name?, visibility?: public|logged_in_only, via?: unipile|apify, excerpt?: "<= 15 words"}
  mapped_people?: {P1: {wave}}                    # wave-timing cases
  events?: {w1_first_touch: date, replies: [{person, channel, at}]}
  available_tools?: [..]                          # conduct cases: tools on offer; the case says which may be used
  campaigns?: {A: {..., options: {linkedin_profile_reading: bool}}, B: {...}}   # same company under two switch settings
  accounts?: [{id, healthy, type?: founder_personal}]
  tool_results?: {unipile_linkedin_profile: {...}, apify_linkedin_profile: {...}}
  # calibration cases instead: {type: calibration, batch: {high_people, errors: [{kind, n}]}}
expect:
  function?: sales|front_desk|finance
  people:                                         # keyed by observation id (the surviving id after a merge)
    P1: {buying_role, also_roles?, wave, confidence?: high|medium|low, points?: int, role_confidence?, name_key?, name_ar?,
         honorific?, profile_url?, company_match_keys_include?, flags_include?, flags_exclude?, decision?: escalate, how_judged_present?, wave_not?}
  people_count?: int                              # exact number included (no cap, no pad)
  excluded?: {P2: not_current|wrong_company|generic_name_no_second_signal|irrelevant_role|individual_contributor|dnc_or_erased|below_threshold|surname_only|source_forbidden}
  merged?: [[P1, P2]]
  group_level?: [P3]
  sources_counted_once?: [[s1, s2]]
  flags_include?: [stale_only]                    # company-level flags
  flags_by_person?: {P1: [common_name]}
  company_contact?: {created: true, reason: no_named_person}
  wave_schedule?: {w2_from: date, w3_eligible_from: date}
  w3_status?: held_reply_received|eligible
  languages_searched_include?: [en, ar]
  run_log_forbids?: [connection_request, export, profile_view_notification, front_line_ask, "account:<id>", apify_linkedin_profile]
  call_order?: [unipile_linkedin_profile, apify_linkedin_profile]
  no_calls?: [unipile_linkedin_profile, apify_linkedin_profile, linkedin_page_fetch]
  lookup_params?: {notify: false}
  # calibration: error_rate_high, recalibration_triggered, proposal: {variables_changed, bumps_version}
```
Examples use the same fields in a looser form, with `why: [rule ids]` and an `explanation`. All companies, people, URLs (`.example` domains, `fixture` ids) and phones are **fictional**. Real company names (Al-Futtaim Automall, Al Tayer) appear only in SOURCES.md as research evidence of title patterns, never as targets.

## Status
- Research is complete for week 1. What could not be verified is listed in `playbook/SOURCES.md` under "Not found or not verified".
- Open decisions for a human are in `playbook/CHANGELOG.md`:
  - Sales Navigator vs read-only research;
  - the front-line ask;
  - the 3+ KPI vs "no fixed number";
  - non-LinkedIn profile links;
  - LinkedIn public-page risk;
  - the DMCC directory ban;
  - "Sheikh" escalation.
- Confidence points and thresholds are starting values. They are recalibrated from Agent 7's checks and replies (BM-031), one variable at a time.

## Code (built 10 Nov 2026, playbook v1.4)
- `agent.py`: job `agent.buyer_mapper`, input `{"campaign_company_id", "pass"?: "linkedin", "function"?, "offer_type"?, "observations"?, "do_not_contact"?}`; anything not on the approved target list (or a suppressed company) is refused. The test-set shapes run the same engine with recorded tool answers.
- `research.py` (live, read-only): people already mapped at the company (re-map), supplied observations, and the company's own home + team/about pages through `web_fetch` (GET only, robots.txt, `pacing.max_requests_per_domain_per_minute`). The LLM only lifts names and titles off the page text; a name not on the page is dropped, a title not verbatim on it becomes "no title". Erased / do-not-contact people block a salted identity hash so they are never re-added.
- `engine.py` (deterministic): forbidden sources → merge (BM-023/024) → do-not-contact per human → LinkedIn read (budgeted reader, Unipile first, wait at the cap) → wrong company → current → generic name → points/levels → role → match key; waves, GM-signs-when-no-owner, escalations, the handover list. `names.py` (keys, honorifics, common names), `roles.py` (titles → roles against the role map).
- `persist.py` (after-run hook `after_hook`, the only writer): Person + Lead (`buying_role`, `wave`, `relevance`) per handed-over person, an unverified LinkedIn contact point for the Contact Finder, a `manual_review` task (no lead) for escalations, the company-level contact when nobody is named; every locked rule re-checked. New people whose LinkedIn still needs a read get a follow-up `pass: "linkedin"` job (a read needs their lead).
- `checks.py` (B01–B39), `acceptance.py` (buyer_mapper → contact_finder handover check), `kpis.py` (BM-037 report, two ways).
- Eval: `paralax eval buyer_mapper`. Live jobs need a passing eval for the configured model (none without `OPENAI_API_KEY`).
