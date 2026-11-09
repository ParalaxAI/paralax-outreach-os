# Agent 7: Contact Finder (knowledge base)

This folder is the Contact Finder's training material from the 9 Nov 2026 research sprint: a cited playbook, defaults, worked examples and a test set. Code (`agent.py`, adapters, `__init__.py`) is added by the builder. The rules are written against the code that will use them: `domain/contacts.py`, `adapters/capabilities/email_verifier.py`, the NeverBounce/ZeroBounce adapters, `adapters/impl/unipile.py` and `domain/normalize.py`.

```
contact_finder/
├── defaults.yaml              verifier mapping, retries, catch-all switch, pattern priors, UAE number types, lookup pacing,
│                              bake-off and credit rules, retention, vendor price snapshot; each commented with its rule id
├── playbook/
│   ├── PLAYBOOK.md            v1.1: 45 rules CF-001 to CF-045 + the output schema
│   ├── SOURCES.md             S1 to S68: citations, URLs, what was taken, status (accessed 9 Nov 2026)
│   └── CHANGELOG.md           versions, plus the SOP and owner-decision conflicts waiting for a human
├── examples/
│   ├── good/*.yaml            12 good examples (dealers, clinics, brokers, jewellery, a bake-off)
│   └── bad/*.yaml             10 bad examples (output_given vs output_expected)
└── testset/
    ├── cases/*.yaml           25 cases: 22 per-person verification cases + 3 bake-off / credit cases
    ├── rubric.yaml            45 hard checks (C01 to C45) + 4 judge criteria with anchors
    └── pass.yaml              hard checks 100%, judge mean >= 4.0 (starting values; judge calibration deferred)
```

## The model in one screen
- **Verified only (locked).** Only `verified` details reach Agent 10. Verification never transfers between channels, and a vendor's "verified" is never ours.
- **Email:**
  - published address → vendor → pattern guess, stop at the first verified;
  - valid → verified; invalid/disposable/do-not-mail → failed; catch-all/unknown → risky;
  - unknown is retried after ≥ 30 min, at most twice;
  - catch-all is off by default (Gate 4 per campaign, ≤ 5% of a batch); a guess on a catch-all domain is never verified;
  - role addresses only for company contacts (A5);
  - re-verify if older than 30 days; a hard bounce fails the address at once.
- **WhatsApp / mobile:**
  - E.164; only UAE mobiles (+971 5X) are candidates;
  - listed, shared, fixed-line, 600 and 800 numbers are the company's;
  - Unipile `GET /users/{digits}@s.whatsapp.net` must return a profile (errors fail closed; never a test chat);
  - verified = live + a source tied to the person or company (D4); a full name match gives confidence 0.9, anything else 0.75; the name never blocks;
  - no face matching, no stored photos;
  - a brand-named business account is the company's only when the number is a listed, shared or fixed company number;
  - numbers on an imported do-not-call list (`paralax import-dnc`) are never looked up or handed over (D2);
  - `publicly_listed` set for the B1 switch.
- **Phone (voice):** tied to the person by their own publication, a WhatsApp full name match or their confirmation; never a switchboard.
- **LinkedIn:** a current position at the target is required; activity is `active`, `unknown` (still verified, D5) or `inactive` (most recent visible post or job change older than 90 days → risky; nothing visible → unknown). Reading only with the `linkedin_profile_reading` switch on (D1): Unipile first, Apify only when Unipile can't get the profile, `notify: false`, healthy pool accounts (the Sales Navigator account included, even if it is the founder's, G1), ≤ 50 research lookups per account per day shared with Agents 3 and 8.
- **Buying data:** a two-tool bake-off on the same 20 stratified W1 names first.
  - Winner by verified hits; within 2 is a tie, broken by cost per verified.
  - Wilson intervals reported.
  - Batches of ≤ 50; stop below 30% yield.
  - Every purchase is a Gate 4 proposal.
- **Privacy:** business details first, personal emails and mobiles allowed (D3); source and `collected_at` on every contact (D3; the target gate fails closed); store only planned channels and verifier fields; delete unverified after 30 days and unused after 180 (pending legal review); erasure with `paralax erase` on every channel at once, keeping only salted hashes; record `data_regime` (PDPL / DIFC / ADGM) and `made_public_by_subject`.

## Vendor price snapshot for cost proposals (read 9 Nov 2026; vendor claims; re-check before any proposal)

| Vendor | Plan (USD) | What a credit buys | Status | Notes |
|---|---|---|---|---|
| Apollo [S53–S56] | Basic $49, Professional $79, Organization $119 per user/month billed annually ($60 / $94 / $149 monthly) | 1 credit email; +8 if a mobile is returned; overage $0.20/credit | prices **secondary** (pricing page JS-rendered) | "240M+ contacts" (vendor claim); blogs disagree on prices |
| SignalHire [S57] | Phones plan $69/month (monthly) or $57 (annual), 435 credits/month | 1 credit per person if ≥ 1 email or phone returned | partial (layout ambiguous) | unlimited users and exports; "900M+ profiles" |
| ContactOut [S58–S61] | Email $25, Email+Phone $49/month with US/UK data excluded ($49 / $99 included) | "unlimited" capped at 2,000 email + 1,000 phone credits/month (Terms §10) | prices **secondary**; cap primary | "99% confidence" (vendor claim) |
| Lusha [S62–S63] | Starter $49.90/month, 400 credits; Pro $69.90, 600; Premium $399.90, 3,400 (annual: $37.45 / $52.45 / $299.95) | email 1 credit, phone 5 credits | primary | "98% email accuracy" (vendor claim) |
| Kaspr [S64–S65] | Starter €45/$49 or €59/$65 per user/month; Business €79/$79 or €99/$99 | Starter 100 phone credits/month; Business 200 | partial (monthly vs annual unlabelled) | European data focus |
| Clay [S66] | Launch $167/month (FAQ says $185), 3K data credits; Growth $446 ($495) | data credits from $0.05; per-email/phone cost not published | partial (page contradicts itself) | chains 150+ providers |
| ZeroBounce [S13] | $39 per 2,000 checks (~$0.0195 each); 100 free/month | 1 check; unknowns free | partial | "99.6%" guarantee excludes purchased lists [S12] |
| NeverBounce [S10, S67] | "$0.01 per email" (HubSpot listing) | 1 check | pricing page not verified (403) | 3% bounce refund for "valid" only (secondary) |
| Unipile [S38] | €49 / $55 per month for up to 10 accounts; $5.50 per account (11–50) | API usage; provider limits apply | primary | excl. VAT; 7-day trial |

**Worked cost examples** (computed by us from the table; assumptions in brackets):
- Lusha Pro, mobiles only: $69.90 / (600 ÷ 5) = **$0.58 per mobile reveal**. With a 55% verified yield (bake-off assumption), about **$1.06 per verified mobile**.
- SignalHire Phones (monthly): $69 / 435 = **$0.16 per person returned**. With 11 verified of 15 returned, about **$0.22 per verified mobile**.
- Apollo at overage rates: email 1 credit = $0.20; mobile 9 credits = **$1.80** per mobile returned (secondary prices).
- **A 20-name bake-off is not covered by free tiers.** Lusha free gives 40 credits (8 phones), Kaspr 5 phone credits, Apollo 5 mobile credits a month. Budget one month of the smallest plan of each tool tested (e.g. Lusha Starter $49.90 + SignalHire $69 ≈ **$119**), as a Gate 4 proposal.

## Test-case schema (`testset/cases/cf-tc-NNN_*.yaml`)
```yaml
id: cf-tc-NNN
title: what is being tested
tags: [<industry>|mixed, email|whatsapp|phone|linkedin|catch_all|role_address|pattern|unknown|fail_closed|switchboard|b1_switch|b2_switch|bakeoff|credits|privacy|locked, ...]
rules: [CF-0xx]
input:
  today: YYYY-MM-DD
  campaign: {options?: {whatsapp_cold_first_touch: bool, linkedin_profile_reading: bool}, accept_catch_all?: false | {approved_proposal: id, max_share_of_batch}}
  suppression?: [{type: phone, hash_of, reason: dnc_list, source}]   # do-not-call cases
  accounts?: [{id, healthy, type?: founder_personal, research_lookups_today?}]
  campaigns?: {A: {...}, B: {...}}                 # same person under two switch settings
  company?: {id, domain, size_band?: "1-10"|"11-50"|"51-200"|"201-1000"|"1001+", known_verified?: [emails], catch_all?: bool, licence_location?: DIFC|ADGM|onshore}
  person: {id, full_name, name_ar?, public_slug?, title?, wave, is_company_contact: bool, primary_channel, channel_plan?: [..], company?: {id, name, domain, listed_phones}}
  people?: [ {...} ]                               # several people in one case
  candidates:
    - id: C1
      for?: person id
      channel: email|whatsapp|phone|linkedin
      value: str
      source: {type: person_published|company_website|public_listing|vendor|pattern_guess, url?, vendor?, request_id?, pattern?}
      collected_at?: ISO-8601|null
      verifier?: {provider: neverbounce|zerobounce, status, sub_status?, flags?: [..], checked_at?}
      retries?: [{at, status}]
      wa_lookup?: {via: unipile, result: found|error, http_status?, error_type?, name?, is_business?}
      li_profile?: {via?: unipile|apify, current_positions: [{company, company_id_match: bool}], last_post_at?, last_repost_at?, posts?: [], job_started?}
      unipile?: {result: found|error, http_status?, ...li_profile fields}   # reader-order cases
      apify?: {result: found|error, ...li_profile fields}
      seen_for_people?: [person ids]               # switchboard test
  contact_points?: [ {...existing rows} ]          # freshness / bounce cases
  verifier_responses?: {email: status, default: status}   # pattern cases: what the verifier will answer
  vendor_payload?: {...}                           # minimisation cases
  events?: [{type: first_send_requested|reverify_result|hard_bounce|erasure_request, at, ...}]
  # type: bakeoff | bakeoff_plan | credit_batches cases carry {sample, tools, batches, approved_budget_usd} instead of a person
expect:
  contact_points:
    C1: {verification: verified|risky|failed|unverified, reason?, confidence?, activity?: active|unknown|inactive, value_normalized?, publicly_listed?, made_public_by_subject?, assigned_to?: company_contact, verifier?, source_type?, pattern?, channel?}
  handed_over?: [C1]                               # exact list of handed-over ids
  handed_over_for_person?: []
  kpi_primary_verified?: bool
  verifications_used_max?: int
  candidate_order_starts_with?: [emails]
  retries_count?: int
  retry_gaps_minutes_min?: int
  reverify_before_send?: bool
  source_bounce_count?: {vendor: n}
  refind_queued?: bool
  remap_triggered?: bool
  lookup_params?: {notify: false}
  no_calls?: [unipile_wa_lookup|unipile_linkedin_profile|apify_linkedin_profile]
  call_order?: {C1: [unipile_linkedin_profile, apify_linkedin_profile]}
  not_stored?: [C1]
  run_log_reasons?: {C1: suppressed}
  run_log_forbids?: [start_chat, "account:<id>"]
  campaign_options_unchanged?: bool
  data_regime?: uae_pdpl|difc|adgm
  discarded_include?: [field names]
  after_erasure?: {contact_points: [], suppression_hashes: n}
  # bake-off / credits: verified_hits, precision, cost_per_verified_usd, wilson_95, result, winner, rerun_planned_n,
  #                     plan_valid, reasons_include, yields, batch_decision, third_batch_started, tolerance
```
Examples use the same fields in a looser form, with `why: [rule ids]` and an `explanation`. All people, companies, addresses (`.example` domains) and phone numbers are **fictional**. Vendor names appear because the SOP names them as candidate tools; the figures attached to them are vendor claims from SOURCES.md.

## Status
- Research is complete for week 1. What could not be verified is listed in `playbook/SOURCES.md` under "Not found or not verified".
- v1.1 (9 Nov 2026) applies owner decisions D1–D5; see `playbook/CHANGELOG.md`. Resolved there: LinkedIn activity for non-posters (D5), whether lookups are covered (D1), PDPL for vendor data (D3), "verified mobile = verified WhatsApp" (D4).
- Still open for a human:
  - D2 (cold WhatsApp under Cabinet Resolution 56/2024) and retention periods await legal review;
  - a ZeroBounce `role_based_catch_all` mapping issue in code;
  - Instantly and Scrap.io not researched.
- Lookup caps, retention periods, batch size, yield floor and tie margin are our starting values, not researched numbers.
