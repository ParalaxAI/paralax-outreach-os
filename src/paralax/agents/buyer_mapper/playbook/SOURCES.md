# Buyer Mapper (Agent 3): sources

Every rule in `PLAYBOOK.md` cites one or more of these by id. All web sources were accessed on **9 Nov 2026**. Quotes are kept under 15 words; everything else is paraphrased.

**Status** (the four-level scale of `docs/research/SOURCES_OVERVIEW.md`):
- **primary**: the original page, paper or internal document was read.
- **partial**: only part was read (abstract, teaser, opening, one section), or the page was read but key fields were missing.
- **secondary**: known only through someone else's summary (press, blogs, law-firm notes, search snippets, a syndicated copy).
- **not verified**: cited but could not be read (blocked or gated).

Pages were read through an automated fetcher. gartner.com, hbr.org full text, pwc.com/m1, adgm.com and web.archive.org refused it, which is why every Gartner figure is secondary or not verified.

---

## Internal (source of truth for what the agent does)

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026), `docs/SOP-V3-snapshot.txt`, agent 3 and the worked example.**
What we used:
- Job, receives, hands over, the Agent 7 acceptance rule and the KPI (3+ decision makers per P1 company).
- The buying roles and waves table (W1 signs / runs the function, W2 feels the pain daily, W3 influences).
- Standards: find everyone, message in waves (W2 three days later, W3 only if no one replied); titles decide the role, not seniority tags; generic company names need a second signal; read-only and human-paced, no connection requests or exports.
- Tools: Sales Navigator people search (no seniority filter), team pages, Google Maps owner replies, licence records, asking the front line.
- Dealer example: signer found with high confidence at 36, medium at 22, low at 24; 33 not on LinkedIn; at franchise groups the signer is the national used-car manager. Status line: "Waves 2 and 3 not searched".
- Conversation standards: a reply on any channel stops the sequence for everyone at that company; 60-day cold pause with fresh research.

*Status: primary.*

**[S2] Project context, `docs/PROJECT_CONTEXT.md`.** §2 #9 (defaults, not scripts), #10 (no fixed number of people; reach every relevant person), #12 (results-triggered changes); §3 guardrails 5, 7, 8, 9 and 11; §3a decision log and proposals; §4 Direction Brief; §6 agent table ("people per company, with relevance and confidence"). *Status: primary.*

**[S3] Owner decisions, `docs/decisions/2026-11-09-owner-decisions.md`.** A4 (no recording; no named staff in findings), A5 (role addresses only for company-level contacts), B2 (LinkedIn automation for invitations and messages is an accepted risk; it does not mention research reads). **Part 2 (same file, read for v1.1):** D1 (reading LinkedIn profiles is an accepted risk, same as B2; prefer Unipile profile lookups through our own accounts at a modest pace, Apify scrapers only as a fallback; per-campaign switch `linkedin_profile_reading`, default on, off = public web only; source order `unipile` → `apify`; the adapter registry refuses LinkedIn profile readers when the switch is off). *Status: primary.*

**[S4] Internal code and sibling playbooks.** `src/paralax/db/models/market.py` (`Person`, `Lead.buying_role`, `Lead.wave`, `Lead.relevance`, `is_company_contact`, `erased_at`); Qualifier playbook QL-006 (attribution, generic names), QL-008 (one posting is one item), QL-014 (buying unit); Market Mapper MM-025 and `names.py` (Arabic and Latin scripts never compared directly). *Status: primary.*

## Buying groups (B2B research)

**[S5] Gartner, "The B2B Buying Journey".** https://www.gartner.com/en/sales/insights/b2b-buying-journey. Looked for: "6 to 10 decision makers", the six buying jobs, 17% of purchase time with suppliers. The page returned 403, and the Wayback Machine was blocked. *Status: not verified.*

**[S6] Growth Method, "What is the B2B Buying Journey?"** https://www.growthmethod.com/gartner-b2b-buying-journey/. Attributes to Gartner: 17% of purchase time meeting potential suppliers, 5–6% with any one rep, 6–10 stakeholders. Gives no year, sample or link, and contradicts itself on the per-rep share. Used only to show what is commonly quoted (BM-040). *Status: secondary.*

**[S7] Gartner press release, 25 Jun 2025, "61% of B2B Buyers Prefer a Rep-Free Buying Experience"**, read as the full syndicated wire copy (ENP Newswire on MarketScreener): https://uk.marketscreener.com/quote/stock/GARTNER-INC-40311131/news/Gartner-Sales-Survey-Finds-61-of-B2B-Buyers-Prefer-a-Rep-Free-Buying-Experience-50340554/. What we used: n = 632 B2B buyers, surveyed Aug–Sep 2024; **73%** actively avoid suppliers who send irrelevant outreach; 61% prefer a rep-free experience. *Status: secondary (verbatim copy, not Gartner's own site).*

**[S8] Gartner press release, 9 Mar 2026, "67% of B2B Buyers Prefer a Rep-Free Experience".** https://www.gartner.com/en/newsroom/press-releases/2026-03-09-gartner-sales-survey-finds-67-percent-of-b2b-buyers-prefer-a-rep-free-experience. Seen only in search summaries: 67%, n = 646, surveyed Aug–Sep 2025. Not used in any rule. *Status: secondary.*

**[S9] Adamson, B., Dixon, M. & Toman, N. "The End of Solution Sales." *HBR* 90(7/8), Jul–Aug 2012, pp. 61–68.** https://hbr.org/2012/07/the-end-of-solution-sales. Only the opening paragraphs could be read; the seven stakeholder profiles are not in the readable part. *Status: partial.*

**[S10] Thoreson, K. "The End of Solution Sales." CustomerThink, 3 Aug 2012.** https://customerthink.com/end_of_solution_sales/. Lists the seven profiles (Go-getters, Teachers, Skeptics, Guides, Friends, Climbers, Blockers); star performers target Go-getters, Teachers and Skeptics, the "mobilizers". No definitions or sample. *Status: secondary.*

**[S11] Adamson, B. "The 4 Customer Contacts That Waste Reps' Time." CEB blog, 18 Jan 2012 (author's own post, reposted on Goodreads).** https://www.goodreads.com/author_blog_posts/1985207-the-4-customer-contacts-that-waste-reps-time. What we used: seven profiles split into three mobilisers, three talkers and one blocker; talkers lead reps "on a long path to a dead-end". Not found: the HBR blog claims that talkers are "four to six times less able" to build consensus and that over 30% are senior executives (search snippets only; not used). *Status: primary.*

**[S12] CEB press release, 20 Oct 2015 (*The Challenger Customer*).** https://www.prnewswire.com/news-releases/connecting-with-the-wrong-customer-can-kill-your-biggest-sale-300162516.html. What we used: **5.4** stakeholders on average per B2B purchase decision; purchase likelihood falls to **30%** when more than five are involved. The sample is described only as "thousands of customer stakeholders". *Status: primary.*

**[S13] CEB press release, 21 Nov 2016.** https://www.prnewswire.com/news-releases/leading-b2b-sales-organizations-challenge-align--prescribe-to-get-deals-done-300366247.html. What we used: stakeholders rose from 5.4 (2014) to **6.8** (2016); 57% of the purchase process is done before buyers engage a rep. *Status: primary.*

**[S14] Toman, N., Adamson, B. & Gomez, C. "The New Sales Imperative." *HBR*, Mar–Apr 2017.** https://hbr.org/2017/03/the-new-sales-imperative. Summary only; the 6.8 figure is not in the visible text, so [S13] is cited for it. *Status: partial.*

**[S15] Forrester press release, 4 Dec 2024, "The State of Business Buying, 2024".** https://www.forrester.com/press-newsroom/forrester-the-state-of-business-buying-2024/. What we used: on average **13** people are involved in the buying decision; 89% of purchases involve two or more departments. *Status: primary.*

**[S16] Winters, B. (Forrester) blog, 4 Dec 2024.** https://www.forrester.com/blogs/state-of-business-buying-2024/. What we used: survey of more than **16,000** global business buyers; 13 people per decision. Note: it says 91% of purchases stall, while the press release [S15] says 86%; neither is used. *Status: primary.*

**[S17] Forrester press release, 21 Jan 2026, "The State of Business Buying, 2026".** https://www.forrester.com/press-newsroom/forrester-2026-the-state-of-business-buying/. What we used: "13 internal stakeholders and nine external influencers", more for complex purchases. No sample size given. *Status: primary.*

**[S18] Caplow, B. (Forrester) blog, 14 Apr 2021.** https://www.forrester.com/blogs/three-seismic-shifts-in-buying-behavior-from-forresters-2021-b2b-buying-survey/. What we used: n > 950; **63%** of purchases have more than four people involved, up from 47% in 2017. *Status: primary.*

## Gulf family businesses and dealer groups

**[S19] Dubai Government Media Office, 23 Jul 2023, family business sector.** https://mediaoffice.ae/en/news/2023/July/23-07/Dubai-family-business-sector. What we used: **90%** of UAE private companies are family-owned (attributed to a Ministry of Economy report, which we did not find); family businesses produce over 40% of Dubai's GDP. *Status: primary (the underlying report is not verified).*

**[S20] Clyde & Co, "Synopsis of new UAE Family Business Law", Jan 2023.** https://www.clydeco.com/en/insights/2023/01/synopsis-of-new-uae-family-business-law. What we used: Federal Decree-Law No. 37 of 2022, in force 11 Jan 2023; covers firms majority-owned by one family; opt-in registration. It says nothing about management titles. *Status: primary.*

**[S21] Tharawat Magazine, "Succession planning in GCC family business" (web 2013; cites Issue 4, 2009).** https://www.tharawat-magazine.com/family-business-winning-strategies/succession-planning-gcc-family-business/. What we used: Gulf founders described as "not highly participatory" in decisions; informal succession favouring the eldest son. Old and qualitative. *Status: primary.*

**[S22] Al Tayer Motors, Kia appointment release (undated; page © 2026).** https://www.altayermotors.com/kia/news-events/al-tayer-motors-and-premier-motors-lead-kias-next-era-in-the-uae/. What we used: the title pattern of a Gulf family group: family members as Chairman and Vice-Chairman of the group and MD of the motors company; a non-family CEO of the motors company. One example, not a survey. *Status: primary.*

**[S23] Al-Futtaim, Automall brand page.** https://www.alfuttaim.com/?p=2060. What we used: Automall is a separate used-car business (founded 2001), 5 showrooms in the UAE and Qatar, 800+ employees in the division. *Status: primary.*

**[S24] Al-Futtaim Automall press release, 29 May 2017 (Zawya copy).** https://www.zawya.com/en/press-release/al-futtaim-automall-to-open-uaes-biggest-used-car-site-kauam1o8. What we used: a named "Managing Director of Automall" and an Operations Director for the unit. *Status: primary.*

**[S25] Al-Futtaim Automotive press release, new Abu Dhabi Automall (Zawya copy, undated, page © 2026).** https://www.zawya.com/en/press-release/companies-news/al-futtaim-automotive-strengthens-abu-dhabi-presence-with-new-automall-and-auto-center-exgi0gen. What we used: a current named "Managing Director of Al-Futtaim Automall". With [S24], the unit has had its own MD from 2017 to now (holders change). *Status: primary.*

**[S26] The National, 23 Mar 2011, Arabian Automobiles launches a pre-owned business.** https://thenationalnews.com/business/dealer-launches-uae-s-largest-used-car-business-1.596385. What we used: a franchise dealer (AW Rostamani group) launched a separate pre-owned operation. Later titles ("Director, Certified Pre-Owned", "General Manager NIC CPO") were seen only in search snippets and are used only as title examples in `defaults.yaml`. *Status: secondary.*

**[S27] Hyundai / Juma Al Majid certified pre-owned showroom release, 13 May 2013 (Zawya copy).** https://www.zawya.com/en/press-release/hyundai-opens-certified-pre-owned-showroom-in-dubai-uae-kykymhw0. What we used: the sole distributor opened a dedicated certified pre-owned showroom. No unit head named. *Status: primary.*

## Public sources for people

**[S28] u.ae, "National Economic Register".** https://u.ae/en/information-and-services/business/important-digital-services/national-economic-register. What we used: a federal lookup of licences, activities and trade names. The register itself (ner.economy.ae → growth.gov.ae) failed to load, so whether it shows owner or manager names is **not verified**. *Status: partial.*

**[S29] Dubai Department of Economy and Tourism licence search.** Looked for whether owner or manager names are public. Only blog summaries were found, and they disagree. *Status: not verified.*

**[S30] DMCC Business Directory and terms.** https://dmcc.ae/business-directory. What we used: 26,000+ member businesses; the terms call the directory proprietary and forbid copying it, including for email or telephone marketing. *Status: primary.*

**[S31] ADGM public register.** Looked for whether directors are shown. adgm.com returned 403; third-party sources contradict each other. *Status: not verified.*

**[S32] DIFC public register.** https://www.difc.com/public-register. Only the page title could be read, with no field list. *Status: partial.*

**[S33] Google Business Profile Help, "Read & reply to reviews".** https://support.google.com/business/answer/3474050. What we used: the business must be verified to reply; replies appear as the business, and the replier's personal name is not shown. *Status: primary.*

**[S34] LinkedIn Help, "LinkedIn public profile visibility".** https://www.linkedin.com/help/linkedin/answer/a518980. What we used: members choose which sections are public to non-members and search engines; not all sections can be public; visitors may need to log in to see a full profile. *Status: primary.*

**[S35] LinkedIn User Agreement (effective 3 Nov 2025), §8.2 "Don'ts".** https://www.linkedin.com/legal/user-agreement. What we used: members agree not to use software, scripts or robots to scrape or copy the Services, not to copy or distribute information obtained from the Services without consent, and not to use bots to access the Services or add or download contacts. *Status: primary.*

**[S36] Proskauer (J. Neuburger), "hiQ and LinkedIn Reach Proposed Settlement", 8 Dec 2022.** https://newmedialaw.proskauer.com/2022/12/08/hiq-and-linkedin-reach-proposed-settlement-in-landmark-scraping-case/. What we used: the district court found hiQ breached the User Agreement (scraping and fake accounts); stipulated $500,000 judgment, permanent injunction and deletion of scraped data; the stipulated findings are not precedential. *Status: secondary (law-firm summary of the filings).*

## Arabic names and entity matching

**[S37] IFLA Cataloguing Section, *Names of Persons: Arabic Names* (2018).** https://repository.ifla.org/handle/20.500.14598/3933. What we used: the name elements (khitab honorific, kunya Abu/Umm, ism, nasab ibn/bin + father, laqab, nisba); the laqab and nisba are the most consistently used elements. IFLA says the nasab has largely disappeared in modern use; Gulf full names still use "bin" widely, so BM-025 keeps it as a tie-breaker. *Status: primary.*

**[S38] Kay, M. & Rineer, B. (SAS), "Approaches to Arabic Name Transliteration and Matching in the DataFlux Quality Knowledge Base", AMTA 2012 workshop, pp. 32–38.** https://aclanthology.org/www.mt-archive.info/AMTA-2012-Kay.pdf. What we used: محمد has nine Latin spellings (Mohamad, Mohamed, Muhamad, Muhamed, Muhammet, Mohammad, Mohammed, Muhammad, Muhammed); a lexicon of about 55,000 variants; particles Abdel, Al, El, Abu stripped before matching; variants mapped to one canonical form, because rules alone are insufficient. Their reported error rates are from an internal test and are not used. *Status: primary.*

**[S39] Yousef, A. H. "Cross-Language Personal Name Mapping." *Int. J. Computational Linguistics Research* 4(4), 2013; arXiv:1405.6293.** https://arxiv.org/abs/1405.6293. Abstract only: an Arabic-adapted Soundex plus order-sensitive matching. Supports "phonetic keys plus a lexicon". *Status: partial.*

**[S40] Al Saloom, A. "Ask Ali: Arabic titles…" *The National*, 25 Jan 2012.** https://thenationalnews.com/lifestyle/ask-ali-arabic-titles-and-respect-for-the-quran-1.392640. What we used: "Sheikh" can mean a religious scholar, a respected elder or a tribal leader, and is used for rulers. A column, not research. *Status: primary.*

**[S41] Fellegi, I. P. & Sunter, A. B. "A Theory for Record Linkage." *JASA* 64(328): 1183–1210, 1969. DOI 10.2307/2286061.** Read in a reprint: https://cs.cornell.edu/~shmat/courses/cs6434/fellegi-sunter.pdf. What we used: three decisions (link, possible link, non-link); weights from m- and u-probabilities, compared against two thresholds; agreement on a rarer name gives a larger weight; a missing value gives weight 0; conditional independence of comparisons. *Status: primary (OCR of a reprint).*

**[S42] Winkler, W. E. "Overview of Record Linkage and Current Research Directions." US Census Bureau RRS 2006-02.** https://www.census.gov/content/dam/Census/library/working-papers/2006/adrm/rrs2006-02.pdf. What we used: the Jaro string comparator and Winkler's variant (errors more likely toward the end of a string) remain strong for names; string comparators feed Fellegi–Sunter weights. The prefix parameters were not extracted. *Status: primary.*

## Data protection

**[S43] DLA Piper, Data Protection Laws of the World: UAE (last modified 27 Jan 2025).** https://www.dlapiperdataprotection.com/countries/uae-general/law.html. What we used: PDPL (Federal Decree-Law No. 45 of 2021) Art. 4 (consent and its exceptions, no legitimate-interests basis), Art. 5 (purpose limitation, minimisation, storage limitation), Art. 15 (erasure), Art. 17 (objection to direct marketing); Executive Regulations not published as of January 2025. *Status: primary.*

**[S44] PDPL English text, unofficial reproduction.** https://www.privacyguide.in/UAELaw.html. What we used: article wording for Art. 4 exception (2), data the subject made public, and Art. 5(2), (3) and (7). The official portal returned 403; the Arabic text prevails. Cross-checked with [S43]. *Status: secondary.*

---

### Not found or not verified
- **Gartner's "6 to 10 decision makers", the six buying jobs and 17%.** Gartner's site refused the fetcher; only secondary copies [S6]. Not used as a number in any rule.
- **CEB "talkers are four to six times less able" and "over 30% of talkers are senior executives".** Search snippets only. Not used.
- **A Forrester "% of purchases with 10+ people" figure.** Not found.
- **PwC Middle East Family Business Survey 2023.** pwc.com/m1 returned 403. Not used.
- **Whether UAE licence registers (NER, Dubai DET, ADGM, DIFC) show owner, manager or director names.** Not verified, so BM-017 says to record what a register actually showed.
- **Current heads of the pre-owned units at Arabian Automobiles, Al Tayer and Juma Al Majid.** Search snippets only; the titles appear in `defaults.yaml` as title patterns, never as people.
- **The UK "Guide to Names and Naming Practices" (2006)** and Winkler (1990) prefix parameters. Not read.
- **All point values, thresholds and the 24-month press window, the 10% error trigger and the W3 timing** are our starting values, not researched numbers (BM-028, BM-031, BM-013).
- **A source on family-member titles in Gulf SMEs.** None found beyond the single group example [S22] and the qualitative [S21].
