# Buyer Mapper playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it ([S2 §9]). A released version is never edited in place: add a new version instead. Changes happen one variable at a time, and only on a trigger (BM-014, BM-031).

## v1.7 · 14 Nov 2026 · owner list seeds people; more dealer titles; marketplace fallback

**Trigger.** Owner review of the Buyer Mapper (14 Nov 2026): the owner's dealer list carries a LinkedIn link and a designation per row that nothing read; small dealers often have no team page or website; real UAE dealer titles were falling out as "irrelevant".

- Sales function title maps widened (English and Arabic): showroom / branch / sales in-charge, sales head, operations head, business head, branch head, team lead, sales lead, customer relations manager, online / digital sales manager, business development manager, and Arabic equivalents. "in-charge" / "incharge" are manager terms (BM-009). No rule changed; only the lists.
- Code (no rule change): a row of the owner's list with a LinkedIn /in/ link seeds one person (title = the owner's designation). The name is read from the link only, so that person is held for a human to confirm (flag `name_from_profile_link`, decision escalate); nothing is invented from a title alone.
- Code: a company with no website of its own is looked up on its known marketplace page (`marketplace_profile`, BM-017), read at the same human pace.
- Output: `dropped_titles` lists the titles that cost a person their place (irrelevant_role / individual_contributor), so a missed real title can be added.

## v1.6 · 10 Nov 2026 · owner rule L3 + Copywriter CW-064: waves count working days

**Trigger.** Owner rules of 10 Nov 2026 (L3: no messages of any kind on Saturday or Sunday, recipient's local date) and the Copywriter's wave timing (CW-064, `agents/copywriter/waves.py`), so the Buyer Mapper's `wave_schedule` and the pipeline agree.

- BM-013: W2 starts `waves.wave2_delay_days` (3) **working** days after the company's first W1 touch (Dubai date; Saturday/Sunday not counted). Was: calendar days.
- W3 eligibility stays `waves.wave3_after_days_from_w2_start` (8) days after W2 starts (`w3_eligible_from`), and a new field `w3_first_send_day` gives the next working day on or after it: the date the Copywriter/pipeline actually start W3 (their `wave_dates`). A reply before that day holds W3.
- Code: `engine.wave_schedule` reuses `copywriter/waves.py` (`add_working_days`, `next_working_day`, `local_date`) with the Buyer Mapper's own delay values; check `B13_wave_schedule` counts working days and refuses a weekend W3 send day. Tests in `tests/agents/buyer_mapper/test_units.py`.
- bm-tc-014 is unchanged and still passes: W1 Tue 10 Nov → W2 Fri 13 Nov (same in calendar and working days); W3 eligible Sat 21 Nov, first send day Mon 23 Nov; the reply on 15 Nov holds W3. If the owner wants `w3_eligible_from` itself rolled to the working day (as the Copywriter's `wave_dates` does), bm-tc-014's expected 21 Nov would have to become 23 Nov, which is a test-data change for the owner to make.

## v1.5 · 10 Nov 2026 · owner decision: senior individual contributors and BM-009 (every function)

**Trigger.** Owner decision of 10 Nov 2026 on the v1.4 open point ("senior accountant" / "محاسب أول" listed as W2 without a manager term), first given for finance and the same day extended to every function. Recorded here as one decision.

- **BM-009 stands.** A title without a manager term (senior accountant, senior sales executive, ...) is NOT wave 2 by default: it is an individual contributor.
- **Exception (owner decision, 10 Nov 2026, every function).** If nobody manager-level is found for the campaign's function at that company (nobody mapped as `runs_function` or `feels_pain`, i.e. no manager, supervisor or head of that function per the role map), the most senior person in that function may be mapped as `feels_pain` (W2) with `role_confidence: uncertain` and a `how_judged` note naming this decision. Candidates, in order of title seniority: a W2 title from the role map that lacks a manager term (e.g. "senior accountant", "محاسب أول"), then a function individual contributor with a seniority word (`senior`, `sr`, `principal`, `أول`, `أقدم`; e.g. "senior sales executive"); ties go to the one with more identity evidence. Only one per company; the others stay individual contributors. A plain IC without a seniority word is never mapped.
- Code: `engine.py` (`SENIOR_FALLBACK_NOTE`), `roles.has_seniority_word`; check `B09_w2_is_manager` accepts the exception only when nobody manager-level is mapped. Tests: `tests/agents/buyer_mapper/test_units.py`, finance and sales, each with a manager present (stays IC) and absent (W2 uncertain). No test case changed.
- The v1.4 open point on "senior accountant" is closed by this decision.

## v1.4 · 10 Nov 2026 · build fixes (knowledge-base errors found while building the agent)

**Trigger.** Building the agent's code (Day 5) against this knowledge base. No test case was changed; no owner decision was changed.

- **BM-009 vs the finance role map (fixed).** `role_maps.functions.finance.feels_pain` lists "chief accountant", and BM-009's own rule text names the chief accountant as W2, but `role_maps.manager_terms` had no word that "Chief Accountant" contains, so check `B09_w2_is_manager` could never pass for it (bm-tc-005, P3). `chief` is added to `manager_terms.en`. No other title changes role.
- **Version stamps (fixed).** `defaults.yaml playbook_version` still said "1.1" and BM-038 / the output schema stamped `"1.1"` after v1.2 and v1.3. `playbook_version` is now "1.4"; BM-038 stamps the CHANGELOG version (the code reads it from this file), the schema example says "1.4".
- **Still open for a human (not changed):**
  - `finance.feels_pain` also lists "senior accountant" / "محاسب أول", which contain no manager term. Under BM-009 (check `B09_w2_is_manager`) the code maps them as individual contributors, not W2. Either BM-009 or the list should change; that is a role decision, not a build fix.
  - `testset/rubric.yaml` and `testset/pass.yaml` still carry "v1.1" in their header and `playbook_version` labels. They are test-set files, so they were left as they are; the labels are not read by the harness.
  - "senior" titles and the `sayed` spelling: `names.variants` puts "sayed" in the سعيد (said) group but its comment says never to merge it with سيد (sayyid) unless the Arabic confirms. The code follows the comment: "sayed" maps to `said` only when the Arabic name contains سعيد (bm-tc-008 expects `muhammad sayed`).

**How the code reads three rules that the text leaves open** (documented here so a reviewer can change them):
- A Google review reply is posted by the business on its own listing, so a signed reply ties the person to the company (`company_page` match key); whether it names a person is BM-018's test (a signature with only an initial, "Dr. S.", is not a name: 0 points).
- Order of exclusions per person: do-not-contact/erased → forbidden source → another current employer with nothing tying them to the target (`wrong_company`) → not current → generic name without a second signal → below threshold → role (surname only / no function / individual contributor / outside the function) → no company match key (`wrong_company`).
- A person with no title is mapped only when the source ties them to the function (e.g. "looks after our numbers" for finance): `feels_pain`, `role_confidence: uncertain`, never W1 (BM-030), and held back from the handover (no title) until a second source or Agent 8's profile.

## v1.3 · 9 Nov 2026 · owner decisions G1–G3

**Trigger.** Owner answers of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 4).

- G1: the one Sales Navigator account may be the founder's own. Reads through it are allowed within the 50-a-day cap and the shared daily budget. The "never the founder's personal account" rule is removed; `never_founder_personal_account` became `founder_account_allowed: true`. Test cases and checks updated.
- G2: a search engine's preview of a LinkedIn profile is not a profile read (no account, no cap) and is a valid public source when the current company matches.

## v1.2 · 9 Nov 2026 · owner decision: one Sales Navigator account, reads capped in code

**Trigger.** Owner decision of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 3, F2–F3).

- BM-015, BM-016 (locked): Sales Navigator search and lead data come first; a full profile is read only when they aren't enough (the reader says what was missing) and only for people on the approved target list who will be messaged. The 50-a-day read cap per account, shared by the Buyer Mapper, Contact Finder and Person Profiler and counted inside the account's one daily budget, is now **locked and enforced in code** (`orchestrator/linkedin_budget.py`, guardrail tests `tests/guardrails/test_linkedin_budget.py`). At the cap, wait; after 24 hours blocked, the system raises one Gate 4 proposal to use Apify.
- Channel Operator CO-057 no longer says "send only" (v1.2), so the conflict noted in v1.1 is resolved.
- BM-015 allows budgeted Sales Navigator searches (was: no searches through any account). Check `B15_read_only` reworded.

## v1.1 · 9 Nov 2026 · owner decision D1 applied (LinkedIn profile reading)

**Trigger.** Owner decision D1 of 9 Nov 2026 ([S3 D1]): reading LinkedIn profiles is an accepted risk, same as B2. Prefer Unipile profile lookups through our own accounts at a modest pace; Apify scrapers only as a fallback; per-campaign switch `linkedin_profile_reading` (default on; off = public web only). No live data yet; rules change only to match the decision.

**Rules changed**
- BM-015 (locked): research still never writes, exports or triggers a visible view, but a quiet Unipile profile lookup through a pool account is now allowed: one profile at a time, `notify: false`, healthy accounts only, never the founder's personal account, within the shared daily cap, stop at the first account warning, no searches or exports through any account. Was: never log in through a sender account. Check `B15_read_only` reworded.
- BM-016 (locked): the LinkedIn bullet now follows D1. Switch on: Unipile first, Apify only when Unipile can't get the profile; a full cap means wait, not Apify. Switch off: no LinkedIn reading at all; a published LinkedIn URL may be kept as an unread link. Check `B16_source_allowed` reworded.
- **Logged-out page reading removed.** v1.0 read single LinkedIn public pages logged out. v1.1 drops it as a third reader because D1 names only Unipile and Apify, in that order; a plain fetch of linkedin.com would bypass the adapter registry's switch check; it carries the same terms risk; and logged-out visitors often can't see the full profile [S34].
- BM-017, BM-018, BM-028, BM-033: wording only ("LinkedIn public profile" → "LinkedIn profile", read under BM-016). Points and thresholds unchanged.
- BM-038 and the output schema: version stamp `"1.1"`.

**Other files**
- `defaults.yaml`: `playbook_version` 1.1; source type `linkedin_public_page` renamed `linkedin_profile`; forbidden list replaces `logged_in_scraping` and `sender_account_lookups` with `bulk_scraping_through_any_account`, `linkedin_search_or_export_via_accounts` and `direct_linkedin_page_fetch`; new `linkedin_profile_reading` block (switch, reader order, account protections, 50 research lookups per account per day shared with the Person Profiler and Contact Finder); `pacing.no_login` → `no_login_except_d1_profile_lookups`; `max_linkedin_public_pages_per_hour` → `max_linkedin_profile_reads_per_hour` (still 20); confidence keys `linkedin_public_*` → `linkedin_profile_*` (same points).
- Examples and test cases: source type renamed in 26 places (no expectation changed). Bad example 05 now expects a quiet Unipile lookup instead of a logged-out read. bm-tc-015 rewritten for both switch settings (on: Unipile lookup, `high`, LinkedIn as profile link; off: no LinkedIn calls, `medium`, team page as profile link).
- Rubric and `pass.yaml`: v1.1. README conduct and schema updated.
- SOURCES: [S3] extended with part 2 of the same decisions file (D1). No new source ids.

**v1.0 open points resolved**
- 6 (LinkedIn public pages and the User Agreement): resolved by D1. The owner accepted the risk; the readers and their order are set by D1.

**Still open**
- 1 (Sales Navigator people search): only partly addressed. D1 allows profile lookups through our accounts, not searches; v1.1 still does no LinkedIn searches through any account.
- 2, 3, 4, 5, 7, 8 are unchanged.
- The shared 50-a-day research cap across the Buyer Mapper, Person Profiler and Contact Finder is a playbook rule, not yet enforced in code. Channel Operator CO-057 still says sender accounts are for sending only; it needs the same D1 update.

**Next review trigger:** unchanged from v1.0.

## v1.0 · 9 Nov 2026 · first cited version (research sprint)

**Added**
- Rules BM-001 to BM-040 (40 rules) and sources S1 to S44. Status mix: 29 primary, 5 partial, 7 secondary, 3 not verified.
- `defaults.yaml`: role maps per function in English and Arabic, name variants and honorifics, confidence points, wave timings and pacing.
- 10 good and 10 bad examples across used-car dealers (incl. a franchise group), clinics, real estate brokers, a jewellery brand and a car-rental company.
- 20 test cases, a rubric (36 hard checks, 5 judge criteria) and a pass rule.

**Conflicts and open points for a human decision**
1. **SOP tool "Sales Navigator people search" vs read-only research without sender accounts.** Sales Navigator needs a logged-in seat. v1.0 researches LinkedIn through public pages only (BM-015, BM-016). Owner choice: provide a dedicated, never-sending research seat (still under LinkedIn §8.2 risk), or keep public pages only.
2. **SOP tool "asking the company's front line who decides" vs guardrail 8 (read-only) and owner decision A4.** v1.0 makes it a Gate 4 proposal, under our true identity, and never inside a customer persona (BM-020).
3. **SOP KPI "3+ decision makers per P1 company" vs owner decision #10 (no fixed number).** v1.0 treats 3+ as a reported starting target and never pads (BM-003, BM-037). No change to either document is proposed.
4. **SOP acceptance rule "a profile link" vs dealers with nobody on LinkedIn (33 of 115).** v1.0 accepts the best public page (team page, press, directory) as the profile link and flags `no_linkedin` (BM-033). Agent 7 must accept this; if it should not, these people drop out.
5. **Group-level executives at dealer groups.** The SOP says the signer is the national used-car manager. v1.0 records group chairmen and group CEOs as `group_level`, not waved, and needs a Gate 4 proposal to wave one when no unit head is found (BM-008).
6. **LinkedIn public pages and the User Agreement.** §8.2 forbids scraping and copying information from the Services, and a court found hiQ in breach of contract [S35][S36]. Owner decision B2 accepts the risk for automated invitations and messages, not for research reads. v1.0 reads single public pages at human pace and stores only name, title, company and URL. **Needs an owner decision** on whether this risk is accepted.
7. **The DMCC Business Directory cannot be used.** Its terms forbid copying it for email or telephone marketing [S30]. Agent 1 and Agent 7 should check whether they use it.
8. **"Sheikh" honorific.** v1.0 escalates these people to a human before Agent 7 hands them over (BM-026, BM-039). This is our caution, not an SOP rule.

**Not verified (kept as labelled defaults):** all confidence points and thresholds, the 24-month press window, W3 timing (8 days after W2 starts), the 10% calibration trigger, the common-name lists, and every Arabic spelling variant beyond the nine for محمد in [S38]. See SOURCES "Not found or not verified".

**Next review trigger:** the first batch of ≥ 30 `high` people checked by Agent 7 (BM-031), the first handover rejection by Agent 7, or a new industry.
