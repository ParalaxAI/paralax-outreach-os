# Person Profiler (Agent 8): sources

Every rule in `PLAYBOOK.md` cites these by id. All web sources were accessed on **9 Nov 2026**. Quotes are under 15 words; everything else is paraphrased. Vendor data is labelled **vendor**; it may inform a default but is never presented as a research finding.

**Status scale** (the same four statuses as `docs/research/SOURCES_OVERVIEW.md`)
- **primary**: the original document was read (paper full text, the official page, the internal document).
- **partial**: only part was read (abstract on the publisher's or an indexer's record, one section, the official summary of a law rather than its text).
- **secondary**: known only through someone else's summary (law-firm notes, press, blogs, search-engine summaries).
- **not verified**: cited but not read, or the claim could not be traced to its origin. Not used as a number.

---

## Internal

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026), `docs/SOP-V3-snapshot.txt`.** §8 Person Profiler (job, receives, hands over, acceptance rule, KPI 70% of wave 1, the seven card fields, standards "public information only" and "nothing personal that would feel intrusive", tools, Falcons GT example); §7 (LinkedIn verified = current company matches, active in 90 days; keep only what outreach needs; delete on request); §9 Copywriter (how hooks are used, templates, checklist); §10 (a real comment counts as a jab); §11 (Cold restart after 60 days with fresh research; reply in their language); worked example (33 signers not on LinkedIn). *Status: primary.*

**[S2] `docs/PROJECT_CONTEXT.md`.** §2 #9 (defaults, not scripts), #12 (results-triggered, not calendar), #13 (paid tools by proposal), #14; §3 guardrails 4 (evidence only), 7 (delete on request), 8 (read-only, public only, never via our accounts), 11 (escalate), 12 (secrets); §3a (decision proposals, decision log). *Status: primary.*

**[S3] `docs/decisions/2026-11-09-owner-decisions.md`.** B1–B4 owner switches (none covers LinkedIn profile scraping); C hard guardrails (evidence-only claims, STOP everywhere). **Part 2 (same file, read for v1.1):** D1 (reading LinkedIn profiles is an accepted risk, same as B2; prefer Unipile profile lookups through our own accounts at a modest pace, Apify scrapers only as a fallback; per-campaign switch `linkedin_profile_reading`, default on, off = public web only; source order `unipile` → `apify`; the adapter registry refuses LinkedIn profile readers when the switch is off). *Status: primary.*

**[S4] Copywriter knowledge base v1.3 and code.** `copywriter/playbook/PLAYBOOK.md` CW-001, CW-005, CW-006, CW-007, CW-029, CW-030, CW-031, CW-032, CW-039 (with its source S45, Nadler & Shestowsky 2006: impasse 29% vs 6%), CW-051, CW-056, CW-057, CW-058, CW-060; `copywriter/information.py` (card keys read: `first_name`, `honorific`, `writes` with fallback "casual", `hooks[{text, source_url, type, date, sender_attended}]`, `identity_confidence` < 0.7 or `identity_uncertain` escalates; hook max age 90 days; personal and sensitive lexicons). *Status: primary.*

**[S5] Channel Operator playbook v1.1.** CO-057 (sender accounts only for sending; ≤100 profile retrievals a day; no research scraping; example of the Profiler asking for 300 profiles → block). *Status: primary.*

## Personalisation

**[S6] Sahni, Wheeler & Chintagunta (2018). Personalization in email marketing: the role of noninformative advertising content. *Marketing Science* 37(2). doi:10.1287/mksc.2017.1066.** Read: the abstract (Crossref record and the Stanford GSB page). Randomised field experiments with three companies, millions of recipients. Name in the subject line: opens 9.05% → 10.80% (+20%), sales leads 0.39% → 0.51% (+31%), unsubscribes 1.2% → 1.0% (−17%). Mechanism: more effort processing the rest of the message. Caveat: consumer email marketing, name-level personalisation, not B2B cold outreach. Also Copywriter S21. *Status: partial.*

**[S7] White, Zahay, Thorbjørnsen & Shavitt (2008). Getting too personal: reactance to highly personalized email solicitations. *Marketing Letters* 19(1), 39–50. doi:10.1007/s11002-007-9027-9.** Read: the EconPapers record (metadata only) and the abstract's content as summarised by a search engine. Finding used: reactance appears when the fit between the personal detail and the offer is not explicitly justified; less so when the offer is seen as useful. Student samples. The Copywriter (its S22) read the university release. *Status: secondary* (for this sprint).

**[S8] Kim, Barasz & John (2019). Why am I seeing this ad? The effect of ad transparency on ad effectiveness. *Journal of Consumer Research* 45(5), 906–932. doi:10.1093/jcr/ucy039.** Read: the full abstract (Crossref). Information flows are judged acceptable by whether data was obtained within vs outside the website, and stated by the consumer vs inferred (the latter less acceptable). Revealing unacceptable flows reduced ad effectiveness, via privacy concern; with a trusted platform, revealing acceptable flows increased it (field studies 5a/5b). *Status: partial.*

**[S9] Aguirre, Mahr, Grewal, de Ruyter & Wetzels (2015). Unraveling the personalization paradox. *Journal of Retailing* 91(1), 34–49. doi:10.1016/j.jretai.2014.09.005.** Read: the abstract on IDEAS/RePEc. A Facebook field study showed sharp click-through drops when people learned data was collected without consent; in three experiments, covert collection raised feelings of vulnerability and removed the benefit of personalisation; trust-building cues offset it. No numbers used. *Status: partial.*

**[S10] Tene & Polonetsky, "A Theory of Creepy: Technology, Privacy and Shifting Social Norms", *Yale Journal of Law and Technology* (2013/2014; year differs between sources).** Read only summaries (The Living Library, commentary). Creepiness arises when technology breaks social norms of context; the test is subjective. Used only as framing for PP-024. *Status: secondary.*

**[S17] Backlinko × Pitchbox outreach study (updated 16 Apr 2019), https://backlinko.com/email-outreach-study.** 12 million outreach emails; personalised subject lines +30.5% replies, personalised body +32.7%; mostly SEO outreach; correlational, no significance tests; internal inconsistency in the follow-up figure. **Vendor.** Context only; no number used in a rule. Also Copywriter S11. *Status: primary.*

**[S23] Woodpecker, "Cold email statistics" (updated 23 Jun 2026), https://woodpecker.co/blog/cold-email-statistics/.** Claims advanced personalisation gets about 17–18% replies vs about 7–9% basic; sample for this split not disclosed; one figure links to another vendor (martal.ca); "average" vs "up to" wording inconsistent. **Vendor.** Not used as a number. *Status: primary* (page read; claim unverified).

**[S24] Edwards PJ et al. (2023). Methods to increase response to postal and electronic questionnaires. *Cochrane Database Syst Rev* 2023(11):MR000008.pub5. PMID 38032037.** Read: the full abstract (Europe PMC). 88 trials of electronic questionnaires: personalised e-questionnaires OR 1.24 (95% CI 1.17–1.32); brief vs detailed letter OR 3.26; postal: questions of a sensitive nature reduced response (OR 0.94, 0.88–1.00). Survey-response analogue, not sales outreach. *Status: partial.*

## Writing style

**[S11] Ireland, Slatcher, Eastwick, Scissors, Finkel & Pennebaker (2011). Language style matching predicts relationship initiation and stability. *Psychological Science* 22(1), 39–44. doi:10.1177/0956797610392928.** Read: the full text (author-hosted PDF, 6 pages). LSM = similarity in the use of nine function-word categories (pronouns, articles, conjunctions, prepositions, auxiliaries, adverbs, negations, quantifiers), computed per category and averaged. Study 1: 40 speed dates, OR 3.05; 33.3% vs 9.1% mutual interest above vs at/below median. Study 2: 86 couples' IMs, OR 1.95; 76.7% vs 53.5% still dating at 3 months. Matching is largely nonconscious; the authors state the data are correlational. *Status: primary.*

**[S12] Ludwig, de Ruyter, Friedman, Brüggen, Wetzels & Pfann (2013). More than words. *Journal of Marketing* 77(1), 87–103. doi:10.1509/jm.11.0560.** Read: the abstract (Crossref). Amazon book reviews, dynamic panel model: increasing congruence with the product group's typical linguistic style raised conversion rates, directly and together with positive affect. No numbers used. *Status: partial.*

**[S13] van Baaren, Holland, Steenaert & van Knippenberg (2003). Mimicry for money. *Journal of Experimental Social Psychology* 39(4), 393–398.** Read only search summaries: a waitress who repeated customers' orders verbatim got larger tips (two experiments). Background for "matching helps", not used in a rule because it is spoken mimicry. *Status: secondary.*

## Role and tenure

**[S14] Hambrick & Fukutomi (1991). The seasons of a CEO's tenure. *Academy of Management Review* 16(4), 719–742. doi:10.5465/AMR.1991.4279621.** Read: the abstract (Penn State research portal). Five seasons (response to mandate, experimentation, selection of an enduring theme, convergence, dysfunction), each with distinct patterns of attention and behaviour. A theory paper about CEOs; used as support for "tenure changes what a leader attends to", not as a number. *Status: partial.*

**[S15] Watkins, *The First 90 Days* (Harvard Business School Press, 2003), via CIO magazine, "A survival guide for new leaders" (E. Prewitt, 1 Dec 2003), https://www.cio.com/article/2439902/.** New leaders take just over six months, on average, to reach the break-even point; no sample described in the article. Used for the 6-month `new` line (PP-010). *Status: secondary.*

**[S16] Vendor claims on new executives' buying.** UserGems (via vendor blogs): new executives spend 70% of budget in their first 100 days; Growthlist: 5–10× more likely to evaluate vendors in 90 days; a "99% of B2B purchases happen amid organisational change" figure (Gartner's own 2020 release, seen only in search results, says 93%; a 2024 Gartner abstract says "nearly all"). None traced to a readable primary source. **Not used as numbers.** *Status: not verified.*

## Gulf etiquette

**[S18] US International Trade Administration, UAE Country Commercial Guide: Business Travel (published 25 Aug 2025), https://www.trade.gov/country-commercial-guides/united-arab-emirates-business-travel.** Formal greetings and small talk before business; "attention to titles is important"; not customary to ask about a person's spouse; courtesy more emphasised than in US meetings; respond promptly; Mon–Fri week, many businesses 8:00–18:00 Mon–Thu, 8:00–12:00 Fri; WhatsApp texting permitted, calls restricted. Also Copywriter S29. *Status: primary.*

## UAE data protection (PDPL, Federal Decree-Law No. 45 of 2021)

**[S19] UAE Government portal, "Data protection laws", https://u.ae/en/about-the-uae/digital-uae/data/data-protection-laws.** PDPL in force 2 Jan 2022; applies to processing through electronic systems inside or outside the country; processing without consent prohibited except in some cases; data owners may request correction and restrict or stop processing; the UAE Data Office (Decree-Law 44/2021) is the regulator. Official summary, not the law text (the text on uaelegislation.gov.ae returned 403). *Status: partial.*

**[S20] Dr Hassan Elhais, "Learn more about the new Personal Data Protection Law in the UAE" (Legal500/Mondaq, 23 Mar 2022).** Article 5 sets the parameters for processing (specific and clear purpose, security); sensitive data covers family or racial origin, political or philosophical opinions, religious beliefs, criminal records, biometric and health data; data subjects can object to processing for direct marketing, including related profiling. No article numbers for the rights. *Status: secondary.*

**[S21] PDPL consent exceptions and executive-regulation status.** A Reina Consulting brief (Primerus PDF, March 2026; its metadata flags AI-generated content) and search summaries (DataGuidance): consent not required where the data subject has made the data public; principles of purpose limitation, minimisation, accuracy and retention. Sources conflict on whether the executive regulations have been issued (Cabinet decision numbers quoted online contradict each other). *Status: secondary* (exceptions and principles); **not verified** (executive regulations).

## Platform terms

**[S22] LinkedIn User Agreement (effective 3 Nov 2025), https://www.linkedin.com/legal/user-agreement.** §1.2: the contract applies to Members and Visitors. §8.2: no software, bots, scripts or crawlers to scrape or copy the Services, including profiles; no bots or unauthorised automated access; no bypassing access controls or use limits; no copying information obtained via third parties without consent. *Status: primary.*

---

## Not found or not verified
- A study of personalisation in **B2B cold outreach** with a control group and published sample (only vendor correlational data, [S17], [S23]).
- Any study of tenure-based angles in cold outreach (PP-011 stays `ab_test`).
- The PDPL text itself (Articles 4, 5 and the rights articles) and the executive regulations ([S19]–[S21]).
- A Gulf-specific study of what B2B buyers find intrusive in sales messages. PP-024 and PP-029 rest on general privacy research ([S8], [S9]) and etiquette guidance ([S18]).
- New-executive buying statistics ([S16]).
