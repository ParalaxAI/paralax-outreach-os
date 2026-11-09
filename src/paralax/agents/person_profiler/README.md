# Agent 8: Person Profiler (knowledge base)

This folder is the Person Profiler's training material from the 9 Nov 2026 research sprint: a cited playbook, defaults, worked examples and a test set. The code (built 10 Nov 2026) is described under "Code" at the end.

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

## Code (built 10 Nov 2026, playbook v1.3)
Deterministic: no LLM call in the agent (the LLM judge grades the test set). Files:
- `rules.py`: the source model (`Src`), card and hook field sets, sensitive / personal word matching (English by word and stem, Arabic with clitics, the company's own name masked first), relevance to the campaign problem, the recorded-note parser, LinkedIn profile → sources.
- `engine.py`: `Profiler.build` (one person) and `Profiler.colleagues` (PP-029 flag, PP-033 lead hooks), `delete_card` (PP-008), `judge_request` (PP-002/003/004), `recheck` (PP-035).
- `agent.py`: the registered agent; live path and test-set path. `inline.py`: the test-set shapes. `checks.py`: G01–G08 and P01–P39.
- `persist.py`: the only writer (after-run hook). `acceptance.py`: the Copywriter's handover check and `card_needs_recheck`. `kpis.py`: the wave-1 KPI with its Wilson interval and company-only share.

### Entry point (for the integrator)
Job kind **`agent.person_profiler`**, payload `{"input": {...}}` (add `"mode": "dry_run"` to run without writing or the qualification gate). Live jobs are refused with `agent not qualified` until `paralax eval person_profiler` passes on the configured model.

| input | when | what happens |
|---|---|---|
| `{"campaign_company_id": cc_id}` | after the Buyer Mapper has stored the people of an **approved** company, before drafting | every named lead at the company is profiled in one job (colleagues compared). Optional: `problem` (`slow_reply` \| `booking_delay` \| `bookkeeping_errors`; default read from the approved brief's offer), `sender` `{name}`, `team_confirmation` `{sender, attended}`, `sources_by_person` `{person_id: [source, ...]}`, `force: true` (rebuild cards younger than 14 days) |
| `{"lead_id": id, "first_touch_due"?: "YYYY-MM-DD"}` | before a first touch when `acceptance.card_needs_recheck(person.card, now=...)` is true (PP-035), or when one lead is added | that person only; colleagues' stored cards are compared, never changed. A job change closes the card, escalates `identity` and emits `person_profiler.person_moved` for the Buyer Mapper |
| `{"lead_id": id, "event": {"type": "reply", "channel": ..., "text": ...}}` | a deletion request or objection to profiling | card deleted at once, only `suppression_hash` stays, person suppressed, lead → Do not contact (PP-008) |

**After-run hook** (to add in `orchestrator/pipeline.py`, same pattern as the Contact Finder):
`persist = importlib.import_module("paralax.agents.person_profiler.persist").persist` and
`persist(jctx.session, result, campaign_id=job.campaign_id, clock=jctx.clock)`. If `result.output["deferred"]` is non-empty (the LinkedIn read cap was reached), re-queue the same input the next day (the agent never falls back to Apify on its own). Escalations come back as `human_tasks` (`manual_review`), applied by `apply_result`.

**Output** (`result.output`, live): `{mode: "campaign", decision: "profiled" | "not_on_approved_target_list" | "company_suppressed", cards: {person_id: card}, leads: {person_id: lead_id}, deleted: [person_id], skipped: [{lead_id, reason}], deferred: [{person_id, reason}], notify: [{to_agent, person_id, reason}], actions, run_log, company_moment_rank1_count, version: {playbook, defaults_sha256}}`.

**Where the card lives:** `people.card` (JSON), merged at the top level: the profiler's keys (`rules.CARD_FIELDS`) are replaced on every build; other agents' keys (`channel_plan`, `primary_channel`, `name_ar`, `public_slug`, the Buyer Mapper's `sources`, `left_company`) are kept. `people.language_pref` follows the card when it is `en` or `ar`. Events: `person_profiler.card_built`, `person_profiler.card_deleted`, `person_profiler.person_moved`.

**Sources the live path reads** (free public first, LinkedIn last, at most 8 pages a person): `people.card["sources"]` (the Buyer Mapper's sightings: `{sid|id, type, url, about: person|company, kind?, date|published_at, language?, excerpt (<= 15 words), note?}`; its types `linkedin_profile`, `independent_press`, `company_press_release`, `marketplace_profile`, `google_review_reply_signed` are mapped, `dmcc_business_directory` is refused); `sources_by_person` from the payload; `findings` of the company or person with `kind: hook` (or `public_fact` with `extra.source_type`), a `source_url` and a date (`extra.published_at` or `observed_at`); the person's `profile_url` through the budgeted `linkedin_profile` reader (switch on, `sn_gap` stated, 50 a day per account, Apify only with an approved decision). Measurements (mystery shops) are never hooks.

### Card schema (`card_version: pp-1.0`)
The PLAYBOOK schema plus these documented additions: `identity_confidence` (top level, as the Copywriter reads it), `lead_id`, `angle_tag` (PP-011), `name_sources` / `language_sources` (evidence for names and language, PP-009/PP-016), `activity` `{status: active|stale|unknown, days_since_visible_activity}` (owner decisions G3/G5: stale = most recent visible post or job change older than 90 days; it lowers `identity_confidence` by 0.15, never below 0.7, and never removes the card; nothing visible = unknown), `escalate_reason`, `suggestions` (PP-034 notes), `languages_searched`, `log` (PP-039). Hook keys: `id, text, type, level, date, source_url, source, hook_reason, reason (ok|weak), rank, kind, language, sender, sender_attended`. Hooks are stored in rank order (the Copywriter takes the first usable one). `excluded` items keep a kind, a date, a reason and a one-way `ref`, never the content or the URL; personal, sensitive, cross-context and other-person URLs are not kept in `sources_used` either.

### Eval
`paralax eval person_profiler` on the test model: 20/20 cases, every applicable general check and all 35 rule checks on every case pass (tests/agents/person_profiler/test_eval.py with a fixed judge). Without a real model the judge cannot run, so live jobs stay "not qualified" until the real-model eval (OPENAI_API_KEY). The harness now reads rubrics written with `general_checks` / `rule_checks` (training/hard_checks.py): rule checks run on every case and a bare field in `reads` takes the `expect.` prefix of the first path. This rubric was not edited.

### Notes from the build (no test data changed)
- `defaults.yaml` still says `playbook_version: "1.1"` while PLAYBOOK.md and CHANGELOG are at v1.3; the version stamp comes from the playbook (`1.3`). A one-line defaults fix is for the owner of the knowledge base.
- K2 looks resolved in code: the Copywriter's information skill already falls back to `writes: formal`.
- The test set has no case with the switch off, a used-up cap, a stale profile (G3/G5) or Arabic sensitive words; those are covered by `tests/guardrails/test_person_profiler.py` and the integration tests. Candidates for new cases before the next version bump.
- Hook text is a neutral template (what, where, when + a 15-word excerpt). An LLM paraphrase (English summary of Arabic posts, PP-032) is a later step; it must keep every check in `checks.py` passing.
