# Agent 2: Qualifier (knowledge base)

This folder is the Qualifier's training material from the 8 Nov 2026 research sprint: a cited playbook, defaults, worked examples and a test set. Code (`agent.py`, adapters, `__init__.py`) is added by the builder.

```
qualifier/
├── defaults.yaml              thresholds, duty and keyword lists (en/ar), priority function, calibration; each commented with its rule id
├── playbook/
│   ├── PLAYBOOK.md            v1.0: 38 rules QL-001 to QL-038 + the 0-3 scales + the output schema
│   ├── SOURCES.md             S1 to S19: citations, URLs, what was taken, verification status (accessed 8 Nov 2026)
│   └── CHANGELOG.md           versions, plus the SOP conflicts waiting for a human decision
├── examples/
│   ├── good/*.yaml            10 good examples (dealers, clinics, brokers, jewellery, rental, vets)
│   └── bad/*.yaml             10 bad examples (output_given vs output_expected)
└── testset/
    ├── cases/*.yaml           24 cases: 20 company-scoring cases + 4 KPI-calibration cases
    ├── rubric.yaml            18 hard checks (Q01 to Q18) + 5 judge criteria with anchors
    └── pass.yaml              hard checks 100%, judge mean >= 4.0 (starting values; calibration deferred)
```

## The model in one screen
- **Size, hard intent and soft intent are each 0–3.** A value counts as big, hard or soft at **2 or more**.
- **Priority** (SOP, locked):
  - P1 = big + hard.
  - P2 = big + soft, or small + hard.
  - P3 = the rest.
  - Inside P2, small + hard ranks above big + soft.
- **Evidence or zero:**
  - Every score above 0 cites evidence ids with a `source_url` (or a `how_judged` note plus ids).
  - Hard evidence must be fresh: 30 days or less (or live) counts. 31–90 days scores 1 and does not count. Over 90 days is ignored.
  - One posting is one evidence item, even when it is on several boards.
  - The same item never supports both size and soft intent.
- **Before contact**, only pain and timing are scored. Budget, authority, champion and the like are never guessed.
- **KPI:**
  - The P1/P3 positive-reply rate ratio with a Katz 95% interval.
  - pass = RR ≥ 2 and the lower bound > 1. fail = the upper bound < 2, or RR < 1 with 10 or more positives.
  - Otherwise inconclusive. Below 30 contacted per group, or fewer than 10 positives in total, it is insufficient data.
  - Recalibrate only on a trigger, one variable at a time.

## Test-case schema (`testset/cases/ql-tc-NNN_*.yaml`)
```yaml
id: ql-tc-NNN
title: what is being tested
tags: [<industry>, hard_intent|soft_intent|priority|stale|arabic|franchise|attribution|evidence_or_zero|calibration|edge, ...]
rules: [QL-0xx]
input:
  today: YYYY-MM-DD
  campaign: {industry: <id in defaults.size_thresholds>, offer_type: speed_to_lead|booking_assistant|bookkeeping_outsourcing, problem: slow_reply|booking_delay|bookkeeping_errors, do_not_target?: [names]}
  company: {id, name, name_ar?, website?, phones: [E.164], emirate, branches?, group?}
  # or, for a batch:  companies: [{company: {...}, signals: [...]}]
  signals:
    - id: E1                                   # evidence id used in expectations
      signal_type: listings_count|branch_count|store_count|agents_listed|active_listings|practitioners_listed|headcount|review_count|
                   job_post|tender|new_hire|competitor_tool|review|website_observation|expansion|funding|judged
      value?: number                           # for counts
      source_url: str|null                     # null → must not count (QL-004)
      published_at?: YYYY-MM-DD                # used for freshness
      observed_at: ISO-8601 UTC
      language?: en|ar
      title?: str                              # job posts / hires
      excerpt?: str                            # <= 15 words of the source, or a paraphrase
      match_key?: str                          # how it was tied to the company (QL-006)
      via?: places_place_details_api|places_api_userRatingCount   # where the review data came from (QL-021)
  # calibration cases instead: {type: calibration, p1: {contacted, positive_replies}, p3: {...}, signal_lift?: [...]}
expect:
  excluded?: {reason}                           # QL-003
  scores:
    size|hard_intent|soft_intent:
      value: 0-3
      evidence: [ids]              # exact
      evidence_include: [ids]      # superset
      evidence_include_any: [ids]  # at least one
      evidence_count: int
  priority: 1|2|3|null
  order_within_p2?: [company ids]
  flags?: [size_unknown|low_footprint|stale_hard_signal|size_from_proxy_only]
  evidence_not_counted?: [{id, reason: no_source|no_evidence_ids|not_attributable|role_not_replaced|older_than_90_days|does_not_name_problem}]
  evidence_merged?: [[ids]]
  languages_searched_include?: [en, ar]
  buying_unit_present?: bool
  # calibration: rr, rr_ci95_katz, status, recalibration_triggered, triggers_include, proposal, tolerance
```
Examples use the same fields in a looser form, with `why: [rule ids]` and an `explanation`. All companies, URLs (`fixture` ids, `.example` domains) and phones are **fictional**. Board domains (linkedin.com, bayt.com, indeed.com) appear only to show the shape of the URL. Falcons GT appears only as the SOP's own do-not-target example.

## Status
- Week-1 research is complete. What could not be verified is in `playbook/SOURCES.md` under "Not found or not verified".
- Open decisions for a human are in `playbook/CHANGELOG.md`: review scraping vs Google's terms, the KPI's sample size, the complaint threshold, and the size/soft separation.
- Size thresholds are starting values to be recalibrated from results, not researched numbers.
