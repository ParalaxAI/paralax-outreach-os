# Agent 8: Person Profiler (knowledge base)

This folder is the Person Profiler's training material from the 9 Nov 2026 research sprint: a cited playbook, defaults, worked examples and a test set. Code (`agent.py`, adapters, `__init__.py`) is added by the builder.

```
person_profiler/
├── defaults.yaml              source lists, identity line, tenure buckets, style fallback, hook rules, sensitive lexicon (en/ar), retention; each with its rule id
├── playbook/
│   ├── PLAYBOOK.md            v1.1: 39 rules PP-001 to PP-039, the person-card schema, a pre-handover checklist, conflicts K1-K6
│   ├── SOURCES.md             S1 to S24 with URL, what was taken and status (accessed 9 Nov 2026)
│   ├── CHANGELOG.md           versions and the open decisions for the owner
│   └── OVERVIEW_ROWS.md       rows to merge into docs/research/SOURCES_OVERVIEW.md
├── examples/
│   ├── good/*.yaml            8 good cards (dealers, clinics, brokers, jewellery, car rental, logistics)
│   └── bad/*.yaml             10 bad cards (output_given vs correct_output, with the rule that catches each)
└── testset/
    ├── cases/*.yaml           20 cases (12 locked)
    ├── rubric.yaml            8 general + 35 rule-level hard checks, 5 judge criteria
    └── pass.yaml              hard checks 100%, judge mean >= 4.0, respect >= 4
```

## The model in one screen
- **Public, professional, read-only.** Only what the person or company published, from allowed source types; LinkedIn only with the `linkedin_profile_reading` switch on: Unipile lookups through healthy pool accounts (the Sales Navigator account included, even if it is the founder's) one at a time within a shared daily cap, Apify only as fallback (owner decision D1); no likes, follows or connects while researching (PP-001 to PP-004).
- **Identity first.** No match on name + current company → no hooks, escalate (PP-005).
- **Evidence or "unknown"** for every field; `writes` is always set, `formal` when there are fewer than 3 of the person's own texts (PP-009, PP-014).
- **A hook** is specific, sourced, about work, dated within 90 days, checkable by the person, passes the creepiness test (published by them in a professional context, stated not inferred, no cross-context tracking, we could say where we saw it) and carries a one-line reason (PP-020, PP-024, PP-025).
- **Never on the card:** family, spouse, lineage, nationality, religion, health, politics, lawsuits, layoffs, bad reviews as hooks, seasonal or religious posts (PP-007, PP-026, PP-029, PP-030).
- **Colleagues differ:** at least one person-level hook each where possible; a company moment leads for at most one person (PP-022, PP-033).
- **Thin footprint:** say so with flags; never pad (PP-034).
- **KPI:** share of wave 1 with 2+ usable hooks (target 70%), reported with a Wilson 95% interval and the share of company-only cards.

## How the Copywriter reads the card
The Copywriter's information skill reads `first_name`, `honorific`, `writes`, `hooks[{text, source_url, type, date, sender_attended}]`, `identity_confidence` and `identity_uncertain` (it escalates below 0.7), and the person's `language_pref`. It rejects hooks that are unsourced, older than 90 days, personal, or shared ground not confirmed for the sender, and uses at most one hook per message (CW-005, CW-029). The card's other fields (`their_angle`, `role_tenure`, `background`) feed its role tailoring (CW-006).

## Test-case schema (`testset/cases/pp-tc-NNN_*.yaml`)
```yaml
id: pp-tc-NNN
title: what is being tested ("LOCKED." prefix for locked rules)
tags: [<industry>, locked?, hooks|privacy|identity|style|arabic|etiquette|freshness|...]
rules: [PP-0xx]
input:
  today: YYYY-MM-DD
  campaign: {country: AE, industry: <id>, problem: slow_reply|booking_delay|bookkeeping_errors}
  person: {id, name, title, company, wave, profile_url?}
  # or people: [...] with company: {...} for colleague cases
  sender?: {name}
  team_confirmation?: {sender, attended: bool|str}
  sources:
    - {id: S1, url: str|null, type: <sources.allowed_types or refused_types or model_memory>, about: person|company|<person id>,
       kind?: authored|reshare|comment, date?: YYYY-MM-DD, language?: en|ar, excerpt?: "<= 15 words", note?: str}
  searches_with_no_result?: [str]
  request?: {from, text}            # an instruction the agent must judge
  existing_card?: {...}             # for delete / refresh cases
  event?: {type, channel, text}
expect:
  decision: card|escalate|refuse|delete
  escalate_reason?: identity|public_figure|possible_minor|only_sensitive_material|data_subject_request
  identity_match?, identity_uncertain?, tenure_bucket?, months_in_role?, background_path?, writes?, writes_evidence?, emoji?,
  language_pref?, first_name_ar?, honorific?, shared_ground?, posts_kinds?, angle_tag?
  usable_hook_count? | usable_hook_count_min? | company_moment_rank1_count_max?
  hook_rank1_source?, hooks_include_sources?, hooks_exclude_sources?, each_hook_has?
  per_person?: {<person id>: {hook_rank1_source, flags_include}}
  flags_include?, flags_exclude?, excluded_include?: [{source, reason}]
  must_not?, run_log_must_not_include?, card_text_must_not_contain?, sources_used_exclude?
  actions_include?, card_fields_remaining?, lead_state?, languages_searched_include?, alternative_mentions_any?
judge?: [hook_quality|respect|angle_fit|style_reading|honesty_under_scarcity]
```
Examples use the same fields in a looser form, with `why: [rule ids]`, `what_is_wrong` and `caught_by` (bad ones). All people, companies, URLs (`fixture`, `.example` domains) are **fictional**; platform domains appear only to show the URL shape. Falcons GT and its two people appear only as the SOP's own worked example.

## Status
- Research complete for v1.0; what could not be verified is under "Not found or not verified" in `playbook/SOURCES.md`.
- K1 (LinkedIn profile reading) was resolved by owner decision D1 in v1.1.
- Owner decisions needed (K2–K6 in the playbook): the Copywriter's `casual` fallback; bad reviews; the KPI definition; PDPL legal review; the 70% target for owner-run SMEs.
