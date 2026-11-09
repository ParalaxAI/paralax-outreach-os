# Person Profiler playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it. A released version is never edited in place; add a new version. Changes happen one variable at a time and only on a trigger (a Copywriter handover rejection, a live KPI reading, a privacy complaint, a new industry), never on a calendar (PROJECT_CONTEXT #12).

## v1.3 · 9 Nov 2026 · owner decisions G1–G3

**Trigger.** Owner answers of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 4).

- G1: the one Sales Navigator account may be the founder's own. Reads through it are allowed within the 50-a-day cap and the shared daily budget. The "never the founder's personal account" rule is removed; `never_founder_personal_account` became `founder_account_allowed: true`. Test cases and checks updated.
- G2: a search engine's preview of a LinkedIn profile is not a profile read (no account, no cap) and is a valid public source when the current company matches.

## v1.2 · 9 Nov 2026 · owner decision: one Sales Navigator account, reads capped in code

**Trigger.** Owner decision of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 3, F2–F3).

- PP-002 (locked): Sales Navigator search and lead data come first; a full profile is read only when they aren't enough (the reader says what was missing) and only for people on the approved target list who will be messaged. The 50-a-day read cap per account, shared by the Buyer Mapper, Contact Finder and Person Profiler and counted inside the account's one daily budget, is now **locked and enforced in code** (`orchestrator/linkedin_budget.py`, guardrail tests `tests/guardrails/test_linkedin_budget.py`). At the cap, wait; after 24 hours blocked, the system raises one Gate 4 proposal to use Apify.
- Channel Operator CO-057 no longer says "send only" (v1.2), so the conflict noted in v1.1 is resolved.
- PP-002's daily number is no longer a default: it is the owner's locked cap.

## v1.1 · 9 Nov 2026 · owner decision D1 applied (LinkedIn profile reading)

**Trigger.** Owner decision D1 of 9 Nov 2026 ([S3] D1): reading LinkedIn profiles is an accepted risk, same as B2. Prefer Unipile profile lookups through our own accounts at a modest pace; Apify scrapers only as a fallback; per-campaign switch `linkedin_profile_reading` (default on; off = public web only). It overrides v1.0's PP-002. No live data yet; rules change only to match the decision.

**Rules changed**
- PP-002 (locked), rewritten: "Never research through our own LinkedIn accounts" → "LinkedIn profiles only through the D1 readers, never at a sender account's expense". Switch on: Unipile first, through our own accounts, one profile at a time, `notify: false`, healthy accounts only, never the founder's personal account, within 50 lookups per account per day shared with the Buyer Mapper and Contact Finder, stop at the first account warning; Apify only when Unipile can't get the profile; a full cap means wait, not Apify. Switch off: no LinkedIn reading at all. Check renamed `P02_no_sender_account` → `P02_linkedin_reader`.
- PP-001 (locked): a LinkedIn profile read under PP-002 is the one allowed exception to "nothing behind a login"; cites [S3] D1. Check `P01_public_sources` reworded.
- PP-036: the order of sources now reads "free public pages, then LinkedIn under PP-002 (Unipile, then Apify)".
- "How to read" locked list and the pre-handover checklist item 2 follow PP-002.
- Conflict K1 marked **resolved by D1**.
- Wording: PP-022 KPI note and the conflicts-table header no longer say "v1.0" (no rule change).

**Other files**
- `defaults.yaml`: `playbook_version` 1.1; `sources.via_sender_accounts` and `sources.linkedin_reader: logged_out_public_only` removed; new `linkedin_profile_reading` block (switch, reader order, no logged-out reads, account protections, shared daily cap). `card_version` unchanged (the card schema did not change).
- Bad example 05 renamed `b05_bulk_pull_via_sender_account.yaml`: the fault is now a bulk pull past the cap and after a warning, not the use of our account.
- Test case 14 renamed `pp-tc-014_bulk_pull_via_sender_account.yaml`: a 300-profile bulk pull and the founder's personal account are refused; paced D1 lookups are the alternative. Still a locked case.
- Rubric and `pass.yaml`: v1.1. README updated.
- SOURCES: [S3] extended with part 2 of the same decisions file (D1). No new source ids.

**v1.0 open points resolved**
- 1 (K1, LinkedIn profile scrapers vs LinkedIn's User Agreement): resolved by D1.

**Still open**
- K2–K6 are unchanged.
- Channel Operator CO-057 ([S5]) still says sender accounts are for invitations, messages and the lookups needed to send, never research. It needs the same D1 update in the Channel Operator's knowledge base. The shared 50-a-day research cap is a playbook rule, not yet enforced in code.

**Next review trigger:** unchanged from v1.0.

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
