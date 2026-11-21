# Qualifier playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it ([S2 §9]). A released version is never edited in place: add a new version instead. Changes happen one variable at a time, and only on a QL-035 trigger.

## v1.1 · 21 Nov 2026 · ranking criteria per campaign (owner instruction)

**Added**
- **QL-039** ranking criteria: must-haves (a clear fail excludes as `not_a_fit`) and preferences (more met ranks higher inside a priority), drafted once per campaign from the approved brief plus the owner's own words (brief box "What makes a good target?"), editable by the owner on the campaign page. Each criterion is judged per company as meets, fails or unknown from cited evidence only; unknown is never a fail.
- **Still-trading check** on the live path: a page saying the business closed excludes it as `closed`; no sign of activity, a website that does not answer or a "temporarily closed" listing sets the new flag `may_have_closed`, which sorts the company last in its group.
- **Ordering inside a priority** (QL-025 extended): the locked P2 order first, then `may_have_closed` last, then preferences met, then the QL-025 tie-break.
- The Qualifier explains the criteria once in its chat and posts one plain line per company scored or dropped.
- **Industries:** `hotels` (rooms, properties, headcount) and `interior_designers` (projects shown, team size, studios/showrooms) size thresholds and model-dependence examples, and the size signals `room_count` and `project_count`. Starting values, not validated (QL-035).

**Unchanged:** the locked P1/P2/P3 rules (QL-022, QL-023), the P2 order (QL-024) and evidence or zero (QL-004). The test set is unchanged; this version needs a new eval run before the agent runs live.

## v1.0 · 8 Nov 2026 · first cited version (research sprint)

**Added**
- Rules QL-001 to QL-038 (38 rules), sources S1 to S19, and `defaults.yaml` (thresholds, duty and keyword lists in English and Arabic, priority function, calibration). Also 10 good and 10 bad examples, and 24 test cases (20 scoring, 4 calibration) with a rubric (18 hard checks, 5 judge criteria) and a pass rule.
- **0–3 scales** for size, hard intent and soft intent, with "counts" thresholds at 2. The priority function is exactly the SOP's.
- **Calibration:** KPI status (pass, fail, inconclusive, insufficient_data) from a Katz 95% interval on the P1/P3 rate ratio.

**Conflicts and open points for a human decision**
1. **"Google reviews via a scraper" (week-1 data plan) vs Google's Places policies.** The policies forbid scraping or exporting Google Maps content and copying user reviews [S12]. v1.0 allows only the Places API Place Details reviews (up to 5 per place). Any reviews scraper (Apify, Outscraper) needs a ToS-cleared Gate 4 approval (QL-009, QL-021). **Needs a decision**, because the Proxy Researcher's plan also relies on review scraping.
2. **The SOP KPI "2× or better" versus sample size.** To show that P1 converts at 2× P3 with 80% power needs roughly 199 contacted companies **per group** at a 10% P3 rate (435 at 5%) [S19, computed]. The first campaign (115 dealers in total in the DubiCars run) cannot settle it. v1.0 reports `inconclusive` instead of pass or fail until the interval decides (QL-033, QL-034). The starting target stays as the SOP says. Only the decision rule is added.
3. **SOP "public complaints about the problem" are listed as hard intent.** v1.0 counts complaints as hard (score 2) only when there are at least 3 within 90 days. 1–2 complaints score hard 1, which does not count, so a single angry review cannot make a company hard intent. This is an interpretation of the SOP, flagged for review.
4. **SOP "every Friday the Analyst …" vs decision #12 (results-triggered, no calendar).** PROJECT_CONTEXT is newer and explicit, so v1.0 follows it (QL-035). This is noted rather than treated as a new conflict.
5. **Soft intent from "their model depends on what the problem hurts" correlates with size.** v1.0 forbids using the same evidence item for size and soft intent (QL-020). Otherwise every big company would be P2 by construction.

**Not verified (kept as labelled defaults):** all size thresholds per industry, the duty and keyword lists, Indeed/Bayt expiry windows (LinkedIn's 30-day rule is used), `min_outcomes_for_model`, and expansion triggers as soft intent (`ab_test`). See SOURCES "Not found or not verified".

**Next review trigger:** the first live KPI computation (QL-033) with at least 30 contacted per group, the first handover rejection by Agent 3 or 4, or a new industry (QL-027).
