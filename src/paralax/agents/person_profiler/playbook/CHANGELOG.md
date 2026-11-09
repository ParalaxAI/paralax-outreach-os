# Person Profiler playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it. A released version is never edited in place; add a new version. Changes happen one variable at a time and only on a trigger (a Copywriter handover rejection, a live KPI reading, a privacy complaint, a new industry), never on a calendar (PROJECT_CONTEXT #12).

## v1.0 · 9 Nov 2026 · first cited version (research sprint)

**Added**
- `PLAYBOOK.md`: 39 rules PP-001 to PP-039 in five groups: sources and scope (8), card fields (11), hooks (9), Gulf and Arabic etiquette (4), process and handover (7). Also the person-card schema, a pre-handover checklist and conflicts K1–K6.
- `SOURCES.md`: 24 sources (S1–S24): 10 primary, 7 partial, 5 secondary, 2 not verified (S21 counts as not verified because its executive-regulation point could not be checked).
- `defaults.yaml`: source lists, identity line (0.7, matching the Copywriter), tenure buckets, style fallback, hook rules, sensitive lexicon (en/ar), retention, pacing, budget.
- `examples/`: 8 good, 10 bad (used-car dealers, clinics, real-estate brokers, jewellery, car rental, logistics).
- `testset/`: 20 cases (12 locked), a rubric (8 general and 35 rule-level hard checks, 5 judge criteria) and a pass rule.

**Locked in v1.0:** public information only; never through our own LinkedIn accounts; refused source types; read-only research; identity before profiling; minimisation; no sensitive data; delete on request, DNC or objection; evidence or "unknown"; `writes` always set (formal when unsure); real shared ground only; no sensitive hooks; no family, lineage or religion; public figures escalate; escalation list; proposals for departures; decision log.

**Conflicts and open points for a human decision** (detail in PLAYBOOK "Conflicts")
1. K1 LinkedIn profile scrapers (an SOP tool) vs LinkedIn's User Agreement, which applies to visitors and bans scraping. Not covered by owner decisions B2/B3.
2. K2 The Copywriter's code falls back to `writes: casual`; it should be `formal`.
3. K3 "A bad review" as a company moment: v1.0 keeps it out of hooks.
4. K4 Whether a usable card needs at least one person-level hook.
5. K5 PDPL: law text and executive-regulation status not verified; legal review before scaling.
6. K6 The 70% target will likely miss in owner-run SME industries (33 DubiCars signers were not on LinkedIn).

**Not verified (kept as labelled defaults):** tenure cut points beyond 6 months, post weights, page and run budgets, the 14-day refresh, 12-month retention, the praise-word list.

**Next review trigger:** the first Copywriter handover rejection, the first live KPI reading on wave 1 (with its Wilson interval), any privacy complaint or data-subject request, or an owner decision on K1 or K5.
