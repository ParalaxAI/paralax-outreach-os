# Buyer Mapper playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it ([S2 §9]). A released version is never edited in place: add a new version instead. Changes happen one variable at a time, and only on a trigger (BM-014, BM-031).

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
