# Contact Finder playbook: changelog

Every change gets a version, a date, what changed, and the result or evidence that triggered it ([S2 §9]). A released version is never edited in place: add a new version instead. Changes happen one variable at a time, and only on a trigger (bake-off result, batch yield, bounce data, a vendor price change).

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
