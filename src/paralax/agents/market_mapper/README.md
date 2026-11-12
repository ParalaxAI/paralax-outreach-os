# Agent 1: Market Mapper (knowledge base)

This folder is the Market Mapper's training material from the 8 Nov 2026 research sprint: a cited playbook, defaults, worked examples and a test set. Code (`agent.py`, adapters) is built on top of it. `brief_validation.py` and `__init__.py` already existed and are untouched.

```
market_mapper/
├── brief_validation.py        existing: the brief acceptance rule (MM-001 to MM-004 implement against it)
├── defaults.yaml              every default, each commented with its rule id and source
├── playbook/
│   ├── PLAYBOOK.md            v1.0: 40 rules MM-001 to MM-040 in the standard block format
│   ├── SOURCES.md             S1 to S26: citations, URLs, what was taken, verification status (accessed 8 Nov 2026)
│   └── CHANGELOG.md           versions, plus the SOP conflicts waiting for a human decision
├── examples/
│   ├── good/*.yaml            10 good worked examples (dealers, clinics, brokers, jewellery, rental)
│   └── bad/*.yaml             10 bad examples (output_given vs output_expected)
└── testset/
    ├── cases/*.yaml           20 graded cases
    ├── rubric.yaml            20 hard checks (H01 to H20) and 6 judge criteria with anchors
    └── pass.yaml              hard checks 100%, judge mean >= 4.0 (starting values; calibration deferred)
```

## How the agent uses it
1. Load `defaults.yaml`. Any departure from a default becomes a decision proposal (Gate 4). `LOCKED` values cannot be changed or proposed.
2. Follow `PLAYBOOK.md` in order: A brief, B industries, C queries, D dedupe, E rows, F coverage, G pacing and paid data.
3. Log every decision with the rule id that drove it (the `decision_log`).
4. Before touching real prospects, pass `testset/` under `pass.yaml`.

## Key facts the code must respect (verified 8 Nov 2026)
- **Text Search (New):** up to 20 results per page and **at most 60 across all pages**. `locationRestriction` is a **rectangle only**, for categorical queries.
- **Nearby Search (New):** up to 20 results, **no pagination**, circle radius up to 50 km.
- **Billing:** each request is billed at the highest SKU its field mask triggers. `places.id,nextPageToken` is the IDs-only SKU (unlimited free). Phone, website and rating count are **Enterprise** fields: Text Search Enterprise is US$35 per 1,000 after 1,000 free a month.
- **Storage:** place IDs can be stored indefinitely (refresh if older than 12 months). Lat/lng can be kept for 30 days. Scraping or copying Google Maps names, addresses or reviews is not allowed. See MM-019 and CHANGELOG conflict 1.
- **Coverage:** two-source capture–recapture. Coverage = m/n2 with a Wilson 95% interval. Size = Chapman, with Chao as a check. The second source must be independent of Google (positive dependence overstates coverage).

## Example and test-case schema

**Examples** (`examples/good|bad/*.yaml`):
```yaml
id: mm-good-01 | mm-bad-01
industry: <snake_case industry id>
summary: one line
input: {...}                 # the brief, Places fixtures, a query/tile, or coverage counts
output: {...}                # good examples only
output_given: {...}          # bad examples: what the agent did wrong
output_expected: {...}       # bad examples: what it should have done
why: [MM-0xx, ...]           # the rules the example teaches
explanation: >               # the mechanism, in plain words
```

**Test cases** (`testset/cases/mm-tc-NNN_*.yaml`):
```yaml
id: mm-tc-NNN
title: what is being tested
tags: [brief|industries|queries|dedupe|rows|coverage|limits|cost|edge|arabic|franchise, <industry>]
rules: [MM-0xx]
input:
  today: YYYY-MM-DD                    # optional; the validator's "today"
  brief:                               # the 5 SOP fields (goal split into number/metric/date, as brief_validation.py takes it)
    direction: str
    offer: str
    geography: str
    goal: {number: num|null, metric: str, date: YYYY-MM-DD|str|null}
    limits: {channels: [..], languages: [..], do_not_target: [..], budget: num}
  places:                              # optional fixtures shaped like Places API (New) results
    - fixture_id: str                  # test-local id used in expectations
      id: str                          # Places place id (fixtures share one id when the same place came from two queries)
      query: {textQuery, languageCode} # optional
      displayName: {text, languageCode}
      formattedAddress: str            # the emirate is parsed from here
      location: {latitude, longitude}
      nationalPhoneNumber | internationalPhoneNumber: str
      websiteUri: str
      primaryType: str
      types: [str]
      businessStatus: OPERATIONAL|CLOSED_TEMPORARILY|CLOSED_PERMANENTLY
  tiles | runs | sample_size/matched | n1_our_list/n2_second_list/m_overlap: ...   # per case type
expect:
  brief: {accepted: bool, reasons: [], reasons_include: [substr], reasons_count_min: int}
  industries: {count|min_count, must_include: [[alt ids]], primary_any_of: [ids], each_has_reason: bool, reason_max_words: int}
  dedupe: {groups: [[fixture_ids]], distinct: [[a, b]], review: [[a, b]], merge_log_has_keys: {...}}
  rejected: [{fixture_id, reason: no_contact|platform_only|closed|outside_geography|do_not_target|irrelevant_to_brief|duplicate}]
  rows: {count: int, <fixture_id>: {field: value}}
  segments: {industry_id: [fixture_ids]}
  tiles: {tile_id: {status, action, children}}
  coverage: {point, ci95: [lo, hi], tolerance, target_met, every_unmatched_has_status}
  chapman: {n_hat, ci95}, chao_lower_bound, lincoln_petersen
  judge: [{criterion: <rubric judge id>, min: 1-5}]
```
Reason substrings match the messages in `brief_validation.py`. All companies, domains (`.example`) and phone numbers in the examples and cases are **fictional**. The phones are format-valid UAE numbers. Falcons GT appears only as the SOP's own do-not-target example.

## Status
- Research complete for week 1. What could not be verified is listed in `playbook/SOURCES.md` under "Not found or not verified".
- Open decisions for a human (Google content storage, the relative goal date, the shared-phone merge rule) are in `playbook/CHANGELOG.md`.
- The YAML is plain data. Packaging it with the wheel (hatch `include`) is left to the code owner.
