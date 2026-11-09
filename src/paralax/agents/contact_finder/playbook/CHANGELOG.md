# Contact Finder playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it ([S2 §9]). A released version is never edited in place: add a new version instead. Changes happen one variable at a time, and only on a trigger (bake-off result, batch yield, bounce data, a vendor price change).

## v1.5 · 10 Nov 2026 · owner correction: test data restored, stale lowers confidence only

- **Correction.** In v1.4 test case cf-tc-016 was changed (its 2019 job start removed) so that it passed. That was wrong: test data must not be changed to make a case pass. The 2019 job start is restored, and the expected result now follows the owner's rule: a job change is visible activity (G3), so a 2019 job start with no posts means **stale**.
- **CF-029 (owner decision G5):** stale (most recent visible activity older than 90 days) keeps the contact `verified` and only lowers its confidence (`linkedin.stale_confidence`, 0.5). It was `risky`, which removed the contact from use.

## v1.4 · 10 Nov 2026 · owner decision: the WhatsApp check has its own checker, pacing, cap and cache

**Trigger.** Owner decision of 10 Nov 2026 (WhatsApp first; transport is WAHA), relayed when the agent was built.

- CF-026 (pacing) is now enforced in code for the "is this number on WhatsApp?" check, separately from sending (`orchestrator/whatsapp_checks.py`): at most `whatsapp_lookup.checker.max_checks_per_checker_per_day` (50) checks per checker number per day, with a random gap of 20–60 s between two checks on the same number. At the cap or inside a gap the check waits (the job is re-queued); it never switches to a sending number to get round the cap.
- Checks run from a check-only WhatsApp account (`config.roles: ["check"]`) when one exists; a sending number is used only when no checker exists, within the same cap.
- Results are cached by salted number hash with `checked_at` and the checking account; a cached live or "not on WhatsApp" answer is reused, and a number is re-checked only after `whatsapp_lookup.checker.cache_days` (90). Errors are never cached as answers.
- The real check calls the WhatsApp (WAHA) adapter's `check_number` for the chosen account. WAHA returns no profile name, so a WAHA-verified number gets confidence 0.75 (CF-023: the name never blocks).
- `defaults.yaml`: new `whatsapp_lookup.checker` block and `whatsapp_lookup.transport: waha`. No rule changed meaning.
- Test set: `cf-tc-016` ("no dated activity → verified, activity unknown") still carried `job_started: 2019-03-01` from v1.1. Under G3 (v1.3) a job change is visible activity, so a 2019 job start makes the profile stale (`risky`, `inactive_over_90_days`), which contradicted the case's own title and expectation. The `job_started` field was removed so the case tests what it says (nothing dated visible → `unknown`, verified). The G3 job-change rule is covered by unit tests (`tests/agents/contact_finder`). Still 25 cases.
- The paid-vendor step of the waterfall is a pluggable `contact_vendor` capability (none bound by default; skipped until one is, and only within an approved budget, CF-035).

## v1.3 · 9 Nov 2026 · owner decisions G1–G3

**Trigger.** Owner answers of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 4).

- G1: the one Sales Navigator account may be the founder's own. Reads through it are allowed within the 50-a-day cap and the shared daily budget. The "never the founder's personal account" rule is removed; `never_founder_personal_account` became `founder_account_allowed: true`. Test cases and checks updated.
- G2: a search engine's preview of a LinkedIn profile is not a profile read (no account, no cap) and is a valid public source when the current company matches.
- G3 (CF-029): a profile is stale only if its most recent visible activity (a post or a job change) is more than 90 days old; nothing visible = unknown, not stale. Code: `domain.contacts.days_since_visible_activity`.

## v1.2 · 9 Nov 2026 · owner decision: one Sales Navigator account, reads capped in code

**Trigger.** Owner decision of 9 Nov 2026 (docs/decisions/2026-11-09-owner-decisions.md, part 3, F2–F3).

- CF-030 (locked): Sales Navigator search and lead data come first; a full profile is read only when they aren't enough (the reader says what was missing) and only for people on the approved target list who will be messaged. The 50-a-day read cap per account, shared by the Buyer Mapper, Contact Finder and Person Profiler and counted inside the account's one daily budget, is now **locked and enforced in code** (`orchestrator/linkedin_budget.py`, guardrail tests `tests/guardrails/test_linkedin_budget.py`). At the cap, wait; after 24 hours blocked, the system raises one Gate 4 proposal to use Apify.
- Channel Operator CO-057 no longer says "send only" (v1.2), so the conflict noted in v1.1 is resolved.
- CF-030's daily number is no longer a default: it is the owner's locked cap.
- CF-025 (a business-named WhatsApp stays with the person unless it is the company's listed number): **approved by the owner** (F4).

## v1.1 · 9 Nov 2026 · owner decisions D1–D5 applied

**Trigger.** Owner decisions of 9 Nov 2026, part 2 ([S3 D1]–[S3 D5]), taken after the Day-2 report. No live data yet; this release changes rules only to match those decisions.

**Rules changed**
- "What verified means" table: WhatsApp row now follows D4 (live + tied source; name sets confidence); LinkedIn row follows D5. A short box lists how D1–D5 apply.
- CF-002: example now says "Unipile lookup + tied source" instead of "name match" (D4).
- CF-004: `retrieved_at` renamed `collected_at`, matching `ContactPoint.collected_at` (D3).
- CF-006: "logged-in LinkedIn scraping" narrowed to "bulk LinkedIn scraping"; single profile lookups under CF-030 are allowed (D1).
- CF-015: rewritten. Business details first; personal emails and mobiles are allowed, vendor-sourced included (D3). Was: free-mail only when the person published it. Check renamed `C15_business_first`.
- CF-023: rewritten. Verified WhatsApp = live + a source tied to this person or company; a full name match gives confidence 0.9, anything else 0.75; a different or missing name never blocks; an untied source is `risky` (`untied_source`). `name_partial` is gone. Now **locked** (D4). Check renamed `C23_wa_tied_source`.
- CF-025: a brand-named business account is company-level only when CF-021 marks the number as the company's; the name alone no longer moves a number (D4).
- CF-024: Why now says D4 dropped the photo test; cites [S3 D4]. The rule is unchanged.
- CF-028: the WhatsApp route to a verified voice phone now needs a full name match (confidence 0.9), because CF-023 no longer requires one (D4 is about WhatsApp only).
- CF-029: rewritten. A current match is required; activity is `active`, `unknown` (still verified) or `inactive` (newest dated post or repost older than 90 days → `risky`, `inactive_over_90_days`). `activity_unknown` as a failure reason is gone (D5).
- CF-030: rewritten. Switch is now `linkedin_profile_reading` (was `linkedin_automation`); Unipile first, Apify only when Unipile can't get the profile; healthy, non-founder accounts; stop on a warning; the 50-a-day cap is shared with the Buyer Mapper and Person Profiler; a full cap means wait, not Apify (D1).
- CF-040: erasure via `paralax erase`, on every channel at once; salted hashes, leads to do-not-contact, pending jobs cancelled (D3).
- CF-042: handover adds `collected_at`, `confidence` and `activity`.
- CF-043: vendor data is an accepted risk (D3); `made_public_by_subject` is still recorded but no longer holds data back.

**Rules added**
- CF-044 · Every contact records its source and the date we collected it (D3; locked; check `C44_source_and_date`).
- CF-045 · Honour do-not-call lists before any lookup (D2; locked; check `C45_dnc_respected`).

**Other files**
- `defaults.yaml`: `playbook_version` 1.1; `collected_at`; business-first and personal-allowed flags; `whatsapp_tied_sources`; `whatsapp_lookup.verification` replaces `name_match`; LinkedIn block for D1 and D5; erasure via `paralax erase`; new `dnc` block.
- Examples: v1.0 bad 06 (first-name-only) and bad 08 (no activity) are now correct under D4 and D5, so they moved to good 11 and good 12. New bad 06 (untied source verified) and bad 08 (known-inactive LinkedIn verified). good 01, 08, 10 and bad 01, 10 updated. Now 12 good, 10 bad.
- Test set: cf-tc-013, 016 reversed (now verified); cf-tc-009, 015, 017, 022, 001 updated (switch key, confidence, activity, `collected_at`; in 022 the "Priya" number is now verified at 0.75). New cf-tc-023 (no source), cf-tc-024 (do-not-call list), cf-tc-025 (Unipile then Apify). Now 25 cases.
- Rubric: C04, C15, C23, C25, C29, C30, C40, C43 reworded; C44 and C45 added (45 hard checks); the name-match judge anchors follow D4 and D5. `pass.yaml`: v1.1; C23, C44, C45 are locked checks.
- SOURCES: [S3] extended with part 2 of the same decisions file (D1–D5); [S4] lists the code read for v1.1. No new source ids.
- Fix: `testset/rubric.yaml` did not parse as YAML in v1.0 (unquoted `reads` values with brackets); every `reads` value is now quoted. No check changed meaning.

**v1.0 open points resolved**
- 1 ("a verified mobile is a verified WhatsApp" vs the name-or-photo table): resolved by D4. Live + tied source is verified; the name only sets confidence.
- 2 (LinkedIn 90-day activity for non-posters): resolved by D5. Unknown activity is not a failure.
- 3 (whether B2 covers profile lookups): resolved by D1. Profile reading has its own switch, `linkedin_profile_reading`.
- 5 (photo match): settled by D4, which drops the photo test; CF-024 is unchanged.
- 6 (PDPL lawful basis for vendor-sourced data): resolved by D3 as an accepted risk. Retention periods (CF-039) are still pending legal review.

**Still open**
- D2 is pending legal review; the owner will confirm before scaling WhatsApp volume.
- v1.0 points 4, 7, 8, 9, 10 are unchanged.
- New: `domain.contacts.TIED_SOURCES` has no `person_published` kind; the agent code must map a person's own publication to a tied kind. The shared 50-a-day research cap across three agents is a playbook rule, not yet enforced in code. Channel Operator CO-057 still says sender accounts are for sending only; it needs the same D1 update.
- The CF-029 reading of "known older than 90 days" (newest dated post) means an old post makes a profile risky while no posts at all does not. That follows D5 and the code; the owner may want to confirm it.

**Next review trigger:** unchanged from v1.0, plus the legal answer on D2.

## v1.0 · 9 Nov 2026 · first cited version (research sprint)

**Added**
- Rules CF-001 to CF-043 (43 rules) and sources S1 to S68. Status mix: 52 primary, 8 partial, 7 secondary, 1 not verified.
- `defaults.yaml`: verifier mapping, retries, catch-all switch, pattern priors, UAE number types, WhatsApp and LinkedIn lookup pacing, bake-off and credit-batch rules, retention, and the vendor price snapshot (vendor claims, 9 Nov 2026).
- 10 good and 10 bad examples across used-car dealers, clinics, real estate brokers and a jewellery brand.
- 22 test cases, a rubric (43 hard checks, 4 judge criteria) and a pass rule.

**Conflicts and open points for a human decision**
1. **SOP "A verified mobile is a verified WhatsApp" (dealer example) vs the SOP's own verified table** (WhatsApp needs "live on WhatsApp, and the profile name or photo matches"). v1.0 follows the table: a mobile becomes a WhatsApp detail only after the Unipile lookup and the name match (CF-002, CF-022, CF-023).
2. **SOP LinkedIn "active in the last 90 days" cannot be read for people who do not post.** LinkedIn has no public last-active field [S49][S50]. v1.0 needs a dated post, repost or job start in the window; otherwise `risky` (`activity_unknown`) (CF-029). Expect many owner-level W1 LinkedIn details to stay risky. Owner choice: accept "current company matches" alone for LinkedIn invitations (a change to the SOP definition), or keep v1.0.
3. **LinkedIn profile lookups via Unipile are automated access** under User Agreement §8.2 [S52]. Owner decision B2 names automated invitations and messages; v1.0 ties profile lookups to the same `linkedin_automation` switch (CF-030). **Needs owner confirmation** that B2 covers lookups.
4. **SOP phone verification "answered".** There is no call channel in week 1, so v1.0 uses only recorded sources that tie the number to the person (CF-028).
5. **SOP "photo matches".** Automated face matching is not used (biometric data; CF-024). Only a human may compare photos, so automated verification relies on the name match.
6. **PDPL lawful basis for vendor-sourced personal details.** The onshore PDPL has no legitimate-interests basis; the "made public by the data subject" exception fits self-published details, not vendor databases [S26][S27][S28]. Owner decision B1 accepted the WhatsApp **platform-policy** risk, not this **data-protection** question. v1.0 flags `made_public_by_subject: false` on vendor data for the compliance gate (CF-043) and does not decide the lawful basis. **Needs legal review** before vendor-sourced mobiles are used at scale. Retention periods (CF-039) are also pending legal review; the Executive Regulations were still not issued in mid-2026 [S30].
7. **Vendor guarantees do not cover cold lists.** ZeroBounce's guarantee requires an opt-in list not bought from a third party [S12]; NeverBounce's covers "valid" results mailed within 72 hours [S9]. Treat both as non-applicable to finder-tool output.
8. **Code observation (`adapters/impl/email_verifier_zerobounce.py`).** `role_based_catch_all` maps to `role`, so `domain/contacts.py` treats it as verified for company-level contacts, though the domain is catch-all. CF-011 says catch-all is not verified by default. Suggest mapping `role_based_catch_all` to `catch_all` for company contacts. Not changed here (no code in this sprint).
9. **SOP tools not researched:** Instantly's lead database and Scrap.io. They need a bake-off (CF-031) and a source entry before use.
10. **No vendor claims UAE or Middle East coverage on its pages.** The bake-off (CF-031, CF-032) is the only evidence of fit for this market.

**Not verified (kept as labelled defaults):** all retention periods, lookup caps, tie margin, batch size, minimum yield and pattern-candidate cap; the current UAE mobile prefixes (secondary [S43]); NeverBounce pricing; Unipile's response for numbers not on WhatsApp.

**Next review trigger:** the first bake-off result, the first batch below the minimum yield, the first hard-bounce report by source, or a vendor price change found when writing a proposal.
