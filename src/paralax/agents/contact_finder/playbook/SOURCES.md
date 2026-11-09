# Contact Finder (Agent 7): sources

Every rule in `PLAYBOOK.md` cites one or more of these by id. All web sources were accessed on **9 Nov 2026**. Quotes are kept under 15 words; everything else is paraphrased. **Vendor figures (database size, accuracy, guarantees, prices) are vendor claims.**

**Status** (the four-level scale of `docs/research/SOURCES_OVERVIEW.md`):
- **primary**: the original page, RFC, document or internal file was read.
- **partial**: only part was read, or the official page was read but was inconsistent or incomplete (for example a JS-rendered price table, or a page that contradicts itself).
- **secondary**: known only through someone else's summary (third-party blogs, search snippets, Wikipedia, unofficial reproductions).
- **not verified**: cited but could not be read.

Pages were read through an automated fetcher. neverbounce.com (all pages) and uaelegislation.gov.ae returned 403. ZeroBounce docs were fetched with plain HTTP after the fetcher failed. Check any price in a browser before it goes into a proposal (CF-035).

---

## Internal

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026), `docs/SOP-V3-snapshot.txt`, agent 7, agent 6 example, worked example.** What we used:
- Job, receives, hands over ("the detail, its source, and Verified or Not verified"), the Agent 10 acceptance rule and the KPI (80% of wave 1).
- The "what counts as verified" table.
- Standards: test two tools on the same 20 names; capped credit batches; keep only what outreach needs and delete on request.
- Tools: Instantly's lead database and Apollo for emails; SignalHire, ContactOut, Lusha or Kaspr for mobiles; Scrap.io for company-level details; Clay to chain them; NeverBounce to verify.
- Dealer example: "A verified mobile is a verified WhatsApp"; the 112 mystery-shop numbers reach salespeople; worked-example status "Finder test on 20 signers: not started".

*Status: primary.*

**[S2] Project context, `docs/PROJECT_CONTEXT.md`.** §2 #9, #10, #13 (the agent finds the best plan and proposes paid tools), #14; §3 guardrails 6, 7, 8, 10, 12; §3a (paid tools and new methods are decision proposals; unverified contacts are blocked in code); §6 (WhatsApp never from the founder's personal line). *Status: primary.*

**[S3] Owner decisions, `docs/decisions/2026-11-09-owner-decisions.md`.** A5 (role addresses only for company-level contacts); B1 (cold WhatsApp first touch to any verified number, switch `whatsapp_cold_first_touch`; when off, only publicly listed numbers); B2 (LinkedIn automation, switch `linkedin_automation`); agents can never propose changing `campaign.` switches. **Part 2 (same file, read for v1.1):** D1 (LinkedIn profile reading is an accepted risk; Unipile lookups first, Apify only as fallback; switch `linkedin_profile_reading`); D2 (cold WhatsApp kept, UAE Cabinet Resolution 56/2024 rules applied as if they apply: hours, opt-out, do-not-call lists via `paralax import-dnc`; pending legal review); D3 (vendor contact data under PDPL an accepted risk; business details preferred, personal allowed; source and date stored for every contact; erasure on every channel at once); D4 (verified WhatsApp = live + a source tied to the person or company; the name only raises confidence); D5 (LinkedIn activity that can't be checked is unknown, not failed). *Status: primary.*

**[S4] Internal code and sibling playbooks.** `src/paralax/domain/contacts.py` (role local parts, `contact_verification`), `adapters/capabilities/email_verifier.py` (statuses, `is_verified`), `adapters/impl/email_verifier_neverbounce.py` and `email_verifier_zerobounce.py` (`map_status`, $39/2,000 per ZeroBounce check), `adapters/impl/unipile.py` (WhatsApp attendee id), `domain/normalize.py` (`normalize_phone`, AE default), `db/models/market.py` (`ContactPoint` fields, `publicly_listed`, `erased_at`; from v1.1 `source` and `collected_at`); read for v1.1: `domain/contacts.py` (`whatsapp_verification`, `linkedin_verification`, `TIED_SOURCES`), `services/erasure.py`, `services/dnc_import.py`, `domain/suppression.py` (salted hashes), `orchestrator/gates/target.py` (`target:contact_point_no_source`), `adapters/registry.py` (`linkedin_profile` capability gated by `linkedin_profile_reading`); Buyer Mapper BM-024 and its sources (name variants; DMCC terms). *Status: primary.*

## Email: protocol

**[S5] Klensin, J. RFC 5321, Simple Mail Transfer Protocol (Oct 2008).** https://www.rfc-editor.org/rfc/rfc5321.html. What we used:
- §3.3: some servers do not verify recipients until after the message text is received.
- §3.5 and §7.3: VRFY and EXPN may be disabled for security reasons; a disabled server returns 252.
- §4.2: reply codes 250, 251, 252, 450, 451, 452, 550, 551, 552, 553. 4yz is temporary; with 5yz the client should not repeat the request.
- §4.5.4.1: retry interval at least 30 minutes; give up after 4–5 days.

*Status: primary.*

**[S6] Kucherawy, M. & Crocker, D. RFC 6647, Email Greylisting (June 2012).** https://www.rfc-editor.org/rfc/rfc6647.html. What we used: greylisting returns a temporary failure to unknown senders; legitimate MTAs retry; default retry window one minute to 24 hours; reply 450 (or 421). *Status: primary.*

## Email: verifier vendors

**[S7] NeverBounce Developer Docs, "Verifying an Email".** https://developers.neverbounce.com/docs/verifying-an-email. What we used: catchall is described as "accept all / unverifiable"; suggested timeout ~10 s, treated as unknown. Its advice to let catchall and unknown through applies to signup forms, not to cold outbound. *Status: primary.*

**[S8] NeverBounce API reference, single check.** https://developers.neverbounce.com/reference/single-check. What we used: results valid, invalid, disposable, catchall, unknown and their meanings; flags `role_account`, `accepts_all`, `free_email_host`, `disposable_email`, `spamtrap_network`, `smtp_connectable`. *Status: primary.*

**[S9] NeverBounce Help, "Our Guarantee".** https://neverbounce.com/help/getting-started/our-guarantee. Seen only in search snippets (the site returned 403): refund if more than 3% bounce, for "valid" results only, mailed within 72 hours, lists of 500+. Vendor claim. *Status: secondary.*

**[S10] HubSpot Marketplace, NeverBounce listing (updated 8 Aug 2025).** https://ecosystem.hubspot.com/marketplace/listing/neverbounce. What we used: "Bounce more than 3%, we'll refund the difference"; "$0.01 per email" pay-as-you-go. Vendor claim. *Status: primary.*

**[S11] ZeroBounce Docs, "Status Codes (v2)".** https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-status-codes. What we used:
- statuses valid, invalid, catch-all, unknown, spamtrap, abuse, do_not_mail;
- do_not_mail sub-statuses role_based, disposable, role_based_catch_all, mx_forward, global_suppression, possible_trap, toxic;
- role addresses "strongly correlate" with spam reports (vendor statement);
- catch-all cannot be validated without a real send;
- unknown sub-statuses (greylisted, timeout …);
- vendor claim that 80% of unknowns are bad; `catchall_domain` field.

*Status: primary.*

**[S12] ZeroBounce Docs, "The ZB Guarantee".** https://www.zerobounce.net/docs/email-list-validation/the-zb-guarantee. What we used: "99.6% accuracy" guarantee (96%+ for AOL, Yahoo, Office 365); valid file only, mailed within 72 hours, 1,000+ emails; the list must be opt-in and not purchased from a third party. Vendor claim. *Status: primary.*

**[S13] ZeroBounce pricing.** https://www.zerobounce.net/email-validation-pricing. What we used: pay-as-you-go from $39 for 2,000 checks (~$0.0195 each); ZeroBounce ONE $99/month (credits not confirmed); 100 free checks a month; unknowns free. The volume table was not readable. *Status: partial.*

**[S14] ZeroBounce FAQ, "What are catch-all domains?"** https://www.zerobounce.net/docs/frequently-asked-questions/questions-about-our-services/what-are-catch-all-domains. What we used: many catch-all addresses on Google Workspace, Microsoft 365 and secure gateways are now resolved to valid or invalid; unresolved ones should be sent as a separate segment. *Status: primary.*

**[S15] ZeroBounce Docs, "Greylisting Technologies".** https://www.zerobounce.net/docs/email-list-validation/greylisting-technologies. What we used: greylist delays usually 1–20 minutes (vendor statement); retries after 20 minutes; unknowns not charged. *Status: primary.*

**[S16] ZeroBounce Docs, "A.I. Scoring API".** https://www.zerobounce.net/docs/ai-scoring-api. What we used: scoring rates address quality and does not decide valid or invalid; its terms restrict use inside a third-party product without approval. Not used for verification. *Status: primary.*

## Email: catch-all, role, disposable, patterns, thresholds

**[S17] Hunter, "Accept-all (Catch-all) Email Addresses" (4 Nov 2025).** https://hunter.io/email-verification-guide/accept-all-catch-all. What we used (vendor data): 38% of domains accept-all (2,572 addresses); in a test, 100 accept-all addresses bounced 27% vs 1% for 100 valid; advice to keep accept-all to 2–5% of a list when confidence is low. *Status: primary.*

**[S18] BounceZero, "Inbox Infrastructure Report 2026".** https://bouncezero.io/inbox-infrastructure-report-2026. What we used (vendor data): 20.0% of 239,431 probed domains are catch-all (Feb–Aug 2026, B2B over-represented); Google Workspace 33.2%, Microsoft 365 17.6%. *Status: primary.*

**[S19] Mailchimp, "Limits on role-based addresses".** https://mailchimp.com/help/limits-on-role-based-addresses/. What we used: role addresses are limited because they are associated with high bounce rates and spam complaints. *Status: primary.*

**[S20] disposable-email-domains (GitHub, CC0).** https://github.com/disposable-email-domains/disposable-email-domains. What we used: the blocklist file; match the domain and its parent domains under public-suffix rules; entries were disposable at some point in time. *Status: primary.*

**[S21] Interseller, "Top email address patterns by company size" (2019, 5M+ companies), via Prospeo.** https://prospeo.io/s/email-permutation. What we used: first@ 71% at 1–10 employees; flast@ 42% and first.last@ 30% at 51–200; first.last@ 48% at 1,001–5,000 and 56% at 10,001+. The original post was not opened; Prospeo's own pages differ slightly. *Status: secondary.*

**[S22] VCbacked, "How startup founders format email addresses" (4 Nov 2026).** https://www.vcbacked.co/blog/how-startup-founders-format-email-addresses. What we used (vendor data): 38,151 founder emails: first@ 66.2%, first.last@ 17.9%, flast@ 8.7%; the method for checking deliverability is not stated. *Status: primary.*

**[S23] Google, "Email sender guidelines".** https://support.google.com/a/answer/81126. What we used: spam rate below 0.3% (aim for 0.1%); no bounce-rate number; unsubscribe addresses that bounce repeatedly; don't purchase addresses. *Status: primary.*

**[S24] Yahoo Sender Hub, "Best practices".** https://senders.yahooinc.com/best-practices/. What we used: spam rate below 0.3%; remove invalid recipients promptly; no bounce number. *Status: primary.*

**[S25] Amazon SES, "Sending review process FAQs".** https://docs.aws.amazon.com/ses/latest/dg/faqs-enforcement.html. What we used: keep the bounce rate below 2%; review at 5%; possible pause at 10%; hard bounces only; don't buy, rent or share addresses. *Status: primary.*

## Data protection (UAE)

**[S26] PDPL (Federal Decree-Law No. 45 of 2021), English text, unofficial reproduction.** https://www.privacyguide.in/UAELaw.html. What we used:
- Art. 2(2): exclusions, including free zones with their own data-protection law.
- Art. 4: consent and its exceptions; exception (2) is data the person made public; there is no legitimate-interests basis.
- Art. 5(2), (3) and (7): purpose, minimisation, storage limitation.
- Arts. 15 and 17: erasure; objection to direct marketing.
- Art. 1 (definitions): biometric data among the sensitive categories. **Not re-checked in this sprint**; taken from the definitions as commonly summarised, so CF-024 does not depend on it alone.

The official portal returned 403; the Arabic text prevails. Cross-checked with [S27] and [S28]. *Status: secondary.*

**[S27] DLA Piper, Data Protection Laws of the World: UAE (last modified 27 Jan 2025).** https://www.dlapiperdataprotection.com/countries/uae-general/law.html. What we used: Arts. 4, 5, 9, 10, 15, 17 and 18 as above; Executive Regulations not yet published as of 6 Jan 2025; Data Office not yet established; penalties to be set by Cabinet decision. *Status: primary.*

**[S28] Clyde & Co, "UAE issues landmark personal data protection law" (30 Nov 2021).** https://www.clydeco.com/en/insights/2021/11/uae-issues-landmark-personal-data-protection-law. What we used: no legitimate-interests basis; consent must be specific, clear and unambiguous; marketing needs consent and an opt-out. *Status: primary.*

**[S29] u.ae, "Data protection laws" (updated 4 Dec 2025).** https://u.ae/en/about-the-uae/digital-uae/data/data-protection-laws. What we used: PDPL in force from 2 Jan 2022; the Data Office "will act" as regulator; DIFC Law No. 5 of 2020 listed. *Status: primary.*

**[S30] Morgan Lewis, "UAE Establishes Federal Authority for Artificial Intelligence and Data" (15 Jun 2026).** https://www.morganlewis.com/pubs/2026/06/uae-establishes-federal-authority-for-artificial-intelligence-and-data. What we used: the new authority absorbs the Emirates Data Office, which never became fully operational; the PDPL Implementing Regulations "have still not been issued". *Status: primary.*

**[S31] DLA Piper, Data Protection Laws of the World: UAE – Dubai (DIFC).** https://www.dlapiperdataprotection.com/countries/uae-dubai-difc/law.html. What we used: DIFC Data Protection Law No. 5 of 2020; legitimate interests is a lawful basis (Art. 10); right to object to direct marketing at any time (Art. 34). *Status: primary.*

**[S32] ADGM, "Overview of the ADGM Data Protection Regulations 2021" (brochure, May 2025).** https://assets.adgm.com/download/assets/Overview+of+the+ADGM+Data+Protection+Regulations+2021+Brochure.pdf/b131764858a111efb6605e7c57113ad4. What we used: ADGM has its own regulations and Commissioner of Data Protection. The legitimate-interests basis was seen only in snippets of ADGM guidance. *Status: primary.*

## Unipile

**[S33] Unipile, "Users overview".** https://developer.unipile.com/docs/users-overview. What we used: the WhatsApp id is the number plus `@s.whatsapp.net`; "test if a number has WhatsApp" with `GET /users/{identifier}`; no separate check endpoint. *Status: primary.*

**[S34] Unipile API reference, "Retrieve a profile".** https://developer.unipile.com/reference/userscontroller_getprofilebyidentifier.md. What we used:
- `GET /api/v1/users/{identifier}?account_id=`, with `notify` defaulting to false.
- LinkedIn fields: `work_experience[]` with `current`, `company_id`, `start`; `public_profile_url`; `is_open_to_work`.
- WhatsApp fields: `name`, `phone_number`, `profile_picture_url` (temporary), `is_business`.
- LinkedIn may throttle heavy full-section requests; 429 comes with `retry_after`.

*Status: primary.*

**[S35] Unipile API reference, "List all posts".** https://developer.unipile.com/reference/userscontroller_listallposts.md. What we used: `GET /api/v1/users/{provider_id}/posts`; each post has `date` / `parsed_datetime`, and reposts carry `repost_parsed_datetime`; limit 1–100 with a cursor. The date format is not documented. *Status: primary.*

**[S36] Unipile API reference, "Start a new chat".** https://developer.unipile.com/reference/chatscontroller_startnewchat.md. What we used: the WhatsApp attendee id format; 422 errors `invalid_recipient`, `user_unreachable`, `cant_send_message`, with no WhatsApp-specific meaning documented. *Status: primary.*

**[S37] Unipile, "Provider limits and restrictions".** https://developer.unipile.com/docs/provider-limits-and-restrictions. What we used: LinkedIn profile retrieval about 100 per account per day (recommended, not enforced); WhatsApp has no numeric cap; 10–20 s between messages; fresh accounts can be blocked after 2–3 new chats; wait up to 24 h after connecting. Vendor advice. *Status: primary.*

**[S38] Unipile pricing.** https://www.unipile.com/pricing/. What we used: minimum €49 / $55 a month for up to 10 accounts; then €5.00 / $5.50 per account (11–50), down to €3.00 / $3.50 (5,001+); post-paid on the peak number of active accounts; excluding VAT; 7-day trial. *Status: primary.*

**[S39] Unipile, WhatsApp guide.** https://developer.unipile.com/docs/whatsapp. What we used: phone numbers as E.164 digits only (country code then number). *Status: primary.*

## Phone numbers and WhatsApp

**[S40] ITU-T Recommendation E.164 page.** https://www.itu.int/rec/T-REC-E.164/en. What we used: E.164 (02/26) is in force. The 15-digit rule is not in the page text. *Status: partial.*

**[S41] Wikipedia, "E.164".** https://en.wikipedia.org/wiki/E.164. What we used: maximum of fifteen digits; country code 1–3 digits; "+" prefix per E.123. *Status: secondary.*

**[S42] ITU, UAE numbering plan communication (7 Sep 2006).** https://www.itu.int/itudoc/itu-t/number/u/are/74497_ww9.doc. What we used: geographic codes 2, 3, 4, 6, 7, 9; geographic numbers 8 digits and mobile 9 digits after +971; trunk prefix 0. It lists only mobile codes 50 and 55 (dated). *Status: primary.*

**[S43] Wikipedia, "Telephone numbers in the United Arab Emirates".** https://en.wikipedia.org/wiki/Telephone_numbers_in_the_United_Arab_Emirates. What we used: current mobile prefixes 050, 052, 053, 054, 055, 056, 057, 058; 600 shared cost; 800 toll free; portability means a prefix no longer shows the carrier. The article needs citations; the TDRA plan was not found on tdra.gov.ae. *Status: secondary.*

**[S44] google/libphonenumber README.** https://github.com/google/libphonenumber. What we used: parsing, formatting and validation; `isValidNumber` uses length and prefix; `getNumberType` returns FIXED_LINE, MOBILE, TOLL_FREE, SHARED_COST …; no carrier data. *Status: primary.*

**[S45] google/libphonenumber FAQ.** https://github.com/google/libphonenumber/blob/master/FAQ.md. What we used: do not rely on it to tell whether a number is assigned to a user and reachable. *Status: primary.*

**[S46] WhatsApp Help, connecting with businesses.** https://faq.whatsapp.com/643460927283235. What we used: Business-app accounts show a "WhatsApp Business" label and default "Business account" status; a blue tick means Meta verified the business. *Status: primary.*

**[S47] WhatsApp Help, verified business accounts.** https://faq.whatsapp.com/794517045178057. What we used: verification is of the business; nothing ties a number to a particular person. *Status: primary.*

## LinkedIn

**[S48] LinkedIn Sales Navigator Help, Glossary.** https://www.linkedin.com/help/sales-navigator/answer/a122541. What we used: Spotlights "Changed jobs in the last 90 days" and "Posted on LinkedIn in 30 days". *Status: primary.*

**[S49] LinkedIn Help, "Active status in LinkedIn Messaging".** https://www.linkedin.com/help/linkedin/answer/a553072. What we used: the green dot and last-active timestamp appear inside Messaging only, shown to connections by default. *Status: primary.*

**[S50] LinkedIn Help, "Change your active status".** https://www.linkedin.com/help/linkedin/answer/a553076. What we used: visibility options connections only, all members, or no one, so there is no public last-active field. *Status: primary.*

**[S51] LinkedIn Help, profile Activity section.** https://www.linkedin.com/help/linkedin/answer/a1342513. What we used: the Activity section is hidden after 360 days with no activity; content up to two years old is viewable. *Status: primary.*

**[S52] LinkedIn User Agreement (effective 3 Nov 2025), §8.2.** https://www.linkedin.com/legal/user-agreement. What we used: no scraping or copying via software, scripts or robots; no bots or unauthorised automated methods to access the Services or add or download contacts. *Status: primary.*

## Contact-data vendors (all figures are vendor claims; prices as read on 9 Nov 2026)

**[S53] Apollo.io pricing page.** https://www.apollo.io/pricing. What we used: plan names (Free, Basic, Professional, Custom); credits pooled across the team and not rolled over; export of up to 10,000 leads where a plan allows; "GDPR Compliant" badge. Prices were not readable (JS-rendered). *Status: partial.*

**[S54] Apollo.io homepage.** https://www.apollo.io/. What we used: "240M+ contacts and 30M+ accounts"; compliance badges; no accuracy figure; no UAE claim. *Status: primary.*

**[S55] Apollo API pricing and credits.** https://docs.apollo.io/docs/api-pricing. What we used: 1 credit for demographics/email; +8 credits if a mobile is returned; waterfall enrichment typically 1–4 credits per email and 8–25 per phone; charged only when data is returned (some waterfall vendors charge regardless). *Status: primary.*

**[S56] Docket, "Apollo pricing" (as of Apr 2026).** https://docket.io/resources/research/apollo-pricing. What we used: per user per month, annual billing (monthly in brackets): Basic $49 ($60), Professional $79 ($94), Organization $119 ($149); free tier 1,200 email credits a year and 5 mobile credits a month; overage $0.20 per credit, 250-credit minimum. Other blogs disagree. *Status: secondary.*

**[S57] SignalHire pricing.** https://www.signalhire.com/pricing. What we used: free 5 credits (+10 a month with the extension); Emails, Phones and Emails & Phones plans at $69/month (monthly) or $57/month (annual); Phones 435 credits a month (monthly) or 5,400 a year; a credit is charged if at least one email or phone is returned; unlimited users and exports; "900M+ profiles". The credit layout is ambiguous. *Status: partial.*

**[S58] ContactOut pricing.** https://contactout.com/pricing. What we used: an "Exclude US/UK Data 50% off" toggle; Team plan "700million+ profiles"; dollar amounts rendered blank. *Status: partial.*

**[S59] ContactOut prices via third parties (search results, 28 Sep 2026 capture).** What we used: Email $25/month and Email+Phone $49/month with US/UK excluded ($49 / $99 included); free tier reportedly about 5 a day. Pages not opened. *Status: secondary.*

**[S60] ContactOut Terms, §10.** https://contactout.com/terms. What we used: "unlimited" plans are capped at 2,000 email credits and 1,000 phone credits per account per month under fair use. *Status: primary.*

**[S61] ContactOut homepage.** https://contactout.com/. What we used: "350M professionals"; "Triple-verified with 99% Confidence"; CCPA, GDPR and SOC 2 claims; no UAE claim. Database figures differ from the pricing page. *Status: primary.*

**[S62] Lusha pricing.** https://www.lusha.com/pricing/. What we used:
- Free 40 credits/month.
- Starter $49.90/month (monthly) or $37.45 (annual), 400 credits.
- Pro $69.90 or $52.45, 600 credits.
- Premium $399.90 or $299.95, 3,400 credits.
- Email reveal 1 credit, phone 5 credits.
- Monthly plans roll over up to 2× the plan; annual plans reset.
- More than 5 users needs sales.

*Status: primary.*

**[S63] Lusha homepage.** https://www.lusha.com/. What we used: "515M+ verified contacts"; "98% email accuracy and 85% US / 86% global phone accuracy"; GDPR (ePrivacyseal) and CCPA claims. Certification lists differ between page sections. *Status: primary.*

**[S64] Kaspr pricing.** https://www.kaspr.io/pricing. What we used:
- Free: 15 B2B email, 5 phone and 5 direct-email credits a month.
- Starter €45/$49 or €59/$65 per user a month, 100 phone credits a month.
- Business €79/$79 or €99/$99, 200 phone credits.
- "GDPR & CCPA aligned".
- The page does not say which price is monthly or annual, and its export limits contradict each other.

*Status: partial.*

**[S65] Kaspr homepage.** https://www.kaspr.io/. What we used: "200m+ profiles"; positioned on European contact data; no accuracy figure; no UAE claim. *Status: primary.*

**[S66] Clay pricing.** https://www.clay.com/pricing. What we used:
- Free: 100 data credits a month, no phone enrichment.
- Launch $167/month, 3K data credits.
- Growth $446/month, 6K data credits.
- The FAQ contradicts the table (Launch from $185 with 2,500 credits; Growth $495).
- Data credits from $0.05.
- No per-email or per-phone credit cost; 150+ providers.

*Status: partial.*

**[S67] NeverBounce pricing.** https://neverbounce.com/pricing. Returned 403. Third-party sites quote about $0.008 per check at entry level and disagree on volume tiers. *Status: not verified.*

## Statistics

**[S68] Brown, L. D., Cai, T. T. & DasGupta, A. (2001). "Interval Estimation for a Binomial Proportion." *Statistical Science* 16(2): 101–133.** Inherited from Qualifier [S16] (not re-read). What we used: use the Wilson interval, not Wald, for small n. The bake-off intervals in CF-033 were computed by us. *Status: partial.*

---

### Not found or not verified
- **An independent (non-vendor) share of catch-all B2B domains**, or any UAE-specific figure. Only vendor data (20%, 38%; other vendor claims of 22.8% and 40–67% were not verified).
- **A peer-reviewed error rate for email-pattern guessing.** None exists that we could find; the original Interseller 2019 post was not opened.
- **NeverBounce's pricing, numeric result codes and full guarantee text** (403). Only the HubSpot listing's "$0.01 per email" and "3% refund" were read.
- **What Unipile returns for a number not on WhatsApp**, and whether lookups (not chats) carry ban risk. CF-022 fails closed; CF-026 paces lookups like messages.
- **A public LinkedIn last-active date.** It does not exist [S49][S50]; activity is read from dated posts.
- **Any UAE or Middle East coverage claim** by Apollo, SignalHire, ContactOut, Lusha, Kaspr or Clay. None on their pages.
- **Apollo's own prices** (JS-rendered), ContactOut's list prices, Kaspr's monthly vs annual labels, Clay's per-email/phone cost.
- **TDRA's current numbering plan** on tdra.gov.ae; current mobile prefixes rest on [S43].
- **PDPL official text and the Executive Regulations** (not issued as of mid-2026 [S30]).
- **Not researched in this sprint:** Instantly's lead database and Scrap.io (both SOP tools); they need a bake-off and a source entry before use.
- **Our own values** (not sourced): 30-day re-verify, 30/180-day retention, 50 lookups per account per day, tie margin 2, batch size 50, minimum yield 30%, 4 pattern candidates.
