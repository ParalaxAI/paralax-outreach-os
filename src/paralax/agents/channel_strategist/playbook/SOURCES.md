# Channel Strategist (Agent 6): sources

Every rule in `PLAYBOOK.md` cites these by id. All web sources were accessed on **9 Nov 2026** unless marked as reused from another agent's sprint (8 Nov 2026). Quotes are under 15 words; everything else is paraphrased. Channel prices and per-account limits are **not repeated here**: they are in the Channel Operator's `pricing/providers.md` and `playbook/SOURCES.md` ([S4]).

**Status scale** (the same four statuses as `docs/research/SOURCES_OVERVIEW.md`)
- **primary**: the original document was read (the vendor's own report page, the official page, the internal document, a computation we ran).
- **partial**: only part was read (an abstract; an official summary of a law rather than its text).
- **secondary**: known only through someone else's summary (law firms, press, blogs, search-engine summaries).
- **not verified**: cited but could not be traced to a readable origin. Not used as a number.

**Vendor data** is labelled. Vendors sell the channel they report on, samples are often undisclosed, results are correlational, and none of the datasets below is UAE data. They set priors only (CS-027).

---

## Internal

**[S1] Paralax Outreach OS SOP V3, `docs/SOP-V3-snapshot.txt`.** §6 Channel Strategist (job, receives, hands over, acceptance rule, KPI ±25% and the 200-send re-plan, channel table, standards, dealer example); §3 waves; §7 Contact Finder (verified definitions, 80% KPI); §10 channel playbooks (calling for hard intent and high value; forms and tenders); §11 cadence (7 touches over 19 days, wave 2 three days later, any reply pauses the company, one owner per company); §12 (≥30 sends per version, one change); worked example (WhatsApp first, LinkedIn, then email for groups; 33 signers not on LinkedIn). *Status: primary.*

**[S2] `docs/PROJECT_CONTEXT.md`.** §2 #2 (approvals), #9, #12 (results-triggered timing), #13 (scale capacity; paid options by proposal), #14 (adaptive per-account defaults; platform limits hard), #16 (UAE law); §3 guardrails 5, 6, 7, 10; §3a; §4 brief. *Status: primary.*

**[S3] `docs/decisions/2026-11-09-owner-decisions.md`.** A2 hours Mon–Fri 09:00–18:00 Asia/Dubai (provisional); A4 no recording; A5 role addresses only for company contacts; B1 `whatsapp_cold_first_touch`, B2 `linkedin_automation` (switches, never proposable); C hard guardrails. *Status: primary.*

**[S4] Channel Operator knowledge base v1.1.** `channel_operator/playbook/PLAYBOOK.md` (CO-001 to CO-058, conflicts K1–K12), `defaults.yaml`, `pricing/providers.md` (mailbox and domain prices, worked +75/day comparison, unverified items) and its `SOURCES.md` (WhatsApp policy S25, Meta limits S27, LinkedIn help S39–S42, Unipile limits S34, TDRA spam policy S44, VoIP S46). Reused, not duplicated. *Status: primary.*

**[S5] Copywriter knowledge base v1.3.** CW-008 (company contacts ask for a hand-off), CW-017 (WhatsApp two unanswered), CW-018 (reply pauses everyone), conflict C4 (touch counts across vendors). *Status: primary.*

**[S22] Paralax computations (9 Nov 2026), reproducible.** Wilson 95% intervals at n = 200: 1% → 0.27%–3.57%; 2% → 0.78%–5.03%; 3% → 1.38%–6.39%; 5% → 2.74%–8.96%; 10% → 6.57%–14.94%; 15% → 10.71%–20.61%; 20% → 15.05%–26.09%. Sends needed for a ±25% relative 95% margin on a rate p: n = 1.96²(1−p)/(0.25²p): 6,085 at 1%, 1,168 at 5%, 554 at 10%. Exact Poisson (Garwood) 95% intervals on meeting counts: 10 → 4.80–18.39; 20 → 12.22–30.89; 62 → 47.5–79.5 (≈ −23%/+28%); about 62 meetings for ±25% (1.96/√k ≤ 0.25). Two-proportion sample sizes (α 0.05 two-sided, power 0.80): 5% vs 7% → 2,213 per arm; 5% vs 10% → 435; 10% vs 15% → 686; with 30 per arm from 5%, only a rise to about 33% is detectable. Cost per send from [S4] and [S27]: email $0.0355 (2 × $9 pre-warmed mailboxes + $18/year domain per month ÷ 550 sends); Unipile $55 ÷ 6 accounts = $9.17 per account ÷ 440 first touches = $0.0208. *Status: primary (our own arithmetic; inputs cited).*

**[S30] Qualifier knowledge base v1.0.** QL-033/QL-034: KPI status pass / fail / inconclusive / insufficient_data from an interval, not the point estimate. *Status: primary.*

**[S31] DubiCars prototype results (`docs/PROJECT_CONTEXT.md` §1; SOP worked example).** ~1,223 UAE dealers on DubiCars; mystery-shop through DubiCars' own WhatsApp buttons; median first human reply 126 minutes across 115 dealers. Used as level-2 evidence that dealers' enquiry channel is WhatsApp; not a cold-outreach reply rate. *Status: primary.*

## Channel response data (vendor)

**[S6] Instantly, Cold Email Benchmark Report 2026, https://instantly.ai/cold-email-benchmark-report-2026 (updated 12 Jan 2026; data 1 Jan–18 Dec 2025).** Average reply 3.43%; top 25% ≥5.5%; top 10% ≥10.7%; 58% of replies from step 1, 42% from follow-ups; 4–7 touches. Sample: "billions" of interactions, undisclosed; no positive-reply or meeting rates; no industry or country split. **Vendor.** Also Copywriter S17. *Status: primary.*

**[S7] Belkins, "B2B sales follow-up statistics", https://belkins.io/blog/sales-follow-up-statistics (updated 26 Jun 2026).** 7,530,489 emails (2025); 112,005 LinkedIn sequences across 33 client projects (Expandi); 46,000+ call records across 8 projects. Email step-1 reply 0.59%; 41.4% of replies from step 1; LinkedIn reply 7%+ overall, Messenger campaigns 12.22%; connection requests with a note: acceptance 25.31% vs 27.56% without, reply among accepted 8.18% vs 5.28%; prospects reached: calling 18.6%, LinkedIn 5.04%, email 0.45%; share of appointments: email 50%, calling 33.6% (LinkedIn implied ~16.4%). Page dates inconsistent (schema shows 2023). **Vendor.** Also Copywriter S19. *Status: primary.*

**[S8] Belkins, "B2B cold calling statistics 2026", https://belkins.io/blog/cold-calling-benchmarks (published 26 Jun 2026).** 175,000+ dials in 2025 (Nooks dialer data plus 5 client exports); connect 9.9% per dial; 24.5% of prospects reached with ~3 attempts; connect→conversation 58%; conversation→meeting 4.6%; ~370 dials per meeting; C-level positives were all follow-up requests; directors booked the most meetings; US, UK, Europe, Canada; **no Middle East data**. **Vendor.** *Status: primary.*

**[S9] Cognism, "State of Cold Calling 2025" (WHAM data), https://www.cognism.com/cold-calling-report-2025.** 41,936 connected calls and 27,513 conversations worldwide; conversation→meeting 4.82% in 2024, 2025 "almost half" (no number stated); three calls capture 93% of conversations, five 98.6%. Dial count only in a chart. **Vendor.** *Status: primary* (text read; chart values not read).

**[S10] Expandi, "LinkedIn outreach benchmarks 2026", https://expandi.io/blog/linkedin-outreach-benchmarks (19 May 2026).** 13,218,869 connection requests, 6,730,447 messages, 13,302 accounts, 1 May 2025–30 Apr 2026: acceptance 28.5% (25–30% by month), reply to the request note 3.0% (falling 3.5% → 2.2%), message reply 10.4%; no region split; no note-vs-no-note comparison. **Vendor** (sells LinkedIn automation). *Status: primary.*

**[S11] LinkedIn Sales Solutions, InMail "3× higher response than email" (2018 pages).** Seen only through search results; the 2018 post also says 10–25% response and "300% higher", which is inconsistent. Not used as a number. *Status: secondary.*

**[S12] Gong, "Do execs really reply to cold email?" (D. Morgese, 29 Jan 2026), https://www.gong.io/blog/do-execs-really-reply-to-cold-email-here-s-what-the-data-says.** 1M+ executive sales cycles; C-level 30.2% less likely to reply than non-executives. Reused from Copywriter S14 (read 8 Nov 2026), not re-read. **Vendor.** *Status: primary.*

**[S13] Backlinko × Pitchbox (updated 16 Apr 2019), https://backlinko.com/email-outreach-study.** 12M outreach emails: messages to several contacts at a site +93% responses; a 3-message sequence to several contacts +160% vs one email to one contact; mostly SEO outreach; correlational. **Vendor.** Context only. *Status: primary.*

**[S15] Multichannel lift claims.** "Up to 287% more responses" with email + LinkedIn + phone (many vendor pages, no traceable study); Smartlead Q4 2024 "email + LinkedIn 8.7% vs email-only 2.3%" (seen via a summary, no method); a ColdIQ single-campaign case (1.8% → 4.3% after re-ordering LinkedIn first). Not used as numbers. *Status: not verified.*

**[S16] RAIN Group, *Top Performance in Sales Prospecting*.** Buyer channel preferences (email ~80% open to it; phone figures inconsistent across summaries). Only third-party summaries read. Not used. *Status: secondary.*

## Controlled evidence on multi-contact, multi-mode outreach

**[S14] Edwards PJ, Roberts I, Clarke MJ et al. (2023). Methods to increase response to postal and electronic questionnaires. *Cochrane Database Syst Rev* 2023(11):MR000008.pub5. PMID 38032037.** Read: the full abstract (Europe PMC). 670 postal and 88 electronic randomised trials. Postal: telephone reminder OR 1.96 (95% CI 1.03–3.74); pre-contact OR 1.36 (1.23–1.51); electronic reminders OR 1.60 (1.10–2.33); personalised SMS reminders OR 1.53 (0.97–2.42); intensive follow-up OR 1.69 (0.93–3.06). Electronic: brief vs detailed letter OR 3.26; offering a choice of response mode OR 1.76 (1.67–1.85). Survey response, not sales; used as the best controlled analogue for multi-mode follow-up. *Status: partial.*

## UAE market

**[S17] DataReportal (Kepios), "Digital 2026: The United Arab Emirates", https://datareportal.com/reports/digital-2026-united-arab-emirates.** 11.3 million internet users (99.0% penetration, late 2025); 23.0 million mobile connections (202% of population, GSMA Intelligence); 12.5 million social media user identities; LinkedIn 10.0 million "members" (87.6% of population; based on registered members, not active users; DataReportal flags the 18+ figure above 100%). No WhatsApp figure in the page text (the 2024 and 2025 pages have none either). *Status: primary.*

**[S18] Khaleej Times, "UAE: Human or chatbot? Here's what 90% of residents prefer for customer support" (6 Feb 2024).** Zbooni survey of 1,000 UAE residents (end-2023): 85% want businesses to offer support on WhatsApp; citing Zbooni's previous-year poll, nearly two-thirds had used WhatsApp to contact businesses vs 55% call centre and 48% email. Consumer (B2C) survey, reported by press; fieldwork firm not named in the article (other write-ups say YouGov). *Status: secondary.*

**[S19] WhatsApp penetration claims for the UAE (85.8%, 87.4%, ~90%).** Vendor blogs (Infobip, aundigital, Global Media Insight) with no traceable primary source; a 2016 Northwestern University in Qatar survey reported near-universal WhatsApp use among UAE respondents (seen via search only). Not used as numbers. *Status: not verified.*

**[S20] US ITA, UAE Country Commercial Guide: Business Travel (25 Aug 2025), https://www.trade.gov/country-commercial-guides/united-arab-emirates-business-travel.** WhatsApp texting permitted; voice/video calls on some apps restricted; respond promptly; Mon–Fri week. Also Copywriter S29. *Status: primary.*

## Statistics

**[S21] Brown, Cai & DasGupta (2001). Interval estimation for a binomial proportion. *Statistical Science* 16(2), 101–133. doi:10.1214/ss/1009213286.** Read: the abstract (Crossref). The Wald interval's coverage is erratic and textbook safety rules cannot be trusted; recommend Wilson or Jeffreys for small n, Agresti–Coull for larger n. *Status: partial.*

## UAE calling rules

**[S23] UAE Ministry of Economy, news item on Cabinet Resolutions No. 56 and 57 of 2024 (29 Aug 2024), moet.gov.ae.** Calls 9 am to 6 pm; no re-contact of a consumer who refused, did not answer or ended the call more than once a day and twice a week; avoid DNCR-registered numbers (TDRA manages the register); local numbers registered under the licensed company; individuals may not telemarket from personal numbers; 18 violation types, company fines about AED 10,000–150,000; individuals AED 5,000 first, escalating. Covers phone calls; consumer scope; B2B not addressed. Official summary; the resolution text (uaelegislation.gov.ae) returned 403. *Status: partial.*

**[S24] Clyde & Co, "UAE tightens telemarketing regulations: what you need to know" (18 Jul 2024).** Effective 27 Aug 2024; licensed companies including free zones; no personal numbers; 9:00–18:00; once a day, twice a week if unanswered; no call after a rejection; DNCR; TDRA prior approval; call records and reports; Resolution 57 DNCR fines AED 50,000 / 75,000 / 150,000. *Status: secondary.*

**[S25] Middle East Briefing, "UAE unveils new telemarketing rules" (9 Sep 2024).** Adds: identify the company and purpose at the start and confirm the person wants to continue; disclose recording; disclose the source of the contact data on request; and states the rules also cover marketing texts and promotional messages via social media (single source; not in the Ministry summary). *Status: secondary.*

**[S26] Press on the Do Not Call Registry (Gulf News; Khaleej Times, 5 Aug 2026).** TDRA runs the national DNCR; registration by SMS "DNCR" (short code reported as 1012 in older guides, 2211 in 2026); telemarketers must not call listed numbers; does not stop scam calls. Short code conflicting. *Status: secondary.*

## Costs

**[S27] Unipile API pricing, https://www.unipile.com/pricing-api/.** Per connected account, all providers (LinkedIn, WhatsApp, Gmail, Outlook…) at one rate: up to 10 accounts $55/month minimum (€49); 11–50 $5.50 per account (€5.00); 51–200 $5.00; tier rate applies to all accounts; no usage fees; 7-day trial; post-paid on peak accounts; ex VAT. *Status: primary.*

**[S28] LinkedIn Sales Navigator Core price.** Third-party guides: about $119.99/month monthly, $89.99/month billed annually; some list $99.99; LinkedIn's own page not reached; regional pricing and VAT vary. *Status: secondary.*

## Platform terms

**[S29] LinkedIn User Agreement (effective 3 Nov 2025), https://www.linkedin.com/legal/user-agreement.** §8.2: no bots or unauthorised automated access, including adding contacts and sending messages; no scraping or copying profiles; no bypassing use limits. Also Channel Operator S37. *Status: primary.*

---

## Not found or not verified
- A credible, sample-disclosed **cold B2B WhatsApp** reply or meeting rate, anywhere; WhatsApp penetration of UAE business users ([S19]).
- Any **UAE or GCC** channel-performance dataset for B2B first contact (all vendor data is US/Europe or unspecified).
- A controlled study of **sales** multichannel cadences; the multichannel lift numbers in circulation ([S15]).
- **Positive-reply share** and **reply-to-meeting** rates by channel (no vendor publishes them with a sample); the funnel uses SOP targets and labelled Paralax starting values.
- The text of **Cabinet Resolution 56 of 2024**, its definition of "consumer" (B2B scope), and whether it covers messaging apps ([S23]–[S25]).
- Costs: UAE SIM/eSIM per WhatsApp number, contact-data and verification credits (NeverBounce/ZeroBounce), caller time per dial, telephony; LinkedIn's own Sales Navigator page ([S28]).
