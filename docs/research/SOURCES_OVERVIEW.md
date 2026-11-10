# Research sources overview

One place to see every source behind the twelve research-built knowledge bases, and how far each one was verified. The detail (page numbers, exact figures, caveats) stays in each agent's `playbook/SOURCES.md`; this file is the index and the honesty check.

**Last updated: 10 Nov 2026** (Analyst v1.0 added; earlier that day Conversation Manager v1.0; on 9 Nov, Person Profiler v1.0 and Channel Strategist v1.0; Buyer Mapper v1.0 and Contact Finder v1.0 before that; before that, Copywriter v1.3: second source pass on the key books). Built from:
- `src/paralax/agents/copywriter/playbook/SOURCES.md` (v1.3)
- `src/paralax/agents/market_mapper/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/qualifier/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/buyer_mapper/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/proxy_researcher/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/report_builder/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/contact_finder/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/channel_strategist/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/person_profiler/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/channel_operator/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/conversation_manager/playbook/SOURCES.md` (v1.0)
- `src/paralax/agents/analyst/playbook/SOURCES.md` (v1.0)

## Status scale

Each source gets exactly one of four statuses:
- **primary**: the original document was read (the paper, the official page, the dataset owner's page, the internal document, or the cited pages of a scanned paper).
- **partial**: the document was read only in part (abstract, teaser, opening, one section), or only through the author's or publisher's own pages (e.g. a book known only from the author's company site).
- **secondary**: known only through someone else's summary (press, law firms, blogs, search-engine summaries, course notes, another site quoting the abstract).
- **not verified**: cited but not read, or gated.

**How the agents' own labels were mapped.** Each SOURCES.md uses its own wording.
- Copywriter and Channel Operator use "primary read / partial / secondary".
- Market Mapper and Qualifier use "verified (primary, read) / verified (primary, partial) / secondary / unverified".
- Buyer Mapper, Contact Finder, Conversation Manager and Analyst use this file's four-level scale directly (primary / partial / secondary / not verified), so no mapping was needed.
- Proxy Researcher and Report Builder use "Primary-verified / Abstract-verified / Secondary-verified / Secondary-only / Internal / Not verifiable".

These were mapped as follows; where the wording was unclear, the weaker status was taken:
- Internal Paralax documents are **primary**, since they were read in full.
- "Abstract-verified" is **partial** when the abstract was read on the publisher's or an indexer's record. It is **secondary** when the abstract was seen only via a search index or quoted on a third-party page.
- "Secondary-verified" (two or more secondary sources agree) is still **secondary**.
- A Channel Operator "partial" means the official page was read but was inconsistent or incomplete. It is kept as **partial**.
- A source marked primary for one point and secondary for another takes the weaker status.

Every row where this file's status differs from the agent's own label says so in the "What was taken" column.

## Totals

| Agent | primary | partial | secondary | not verified | Total |
|---|---:|---:|---:|---:|---:|
| Copywriter (v1.3) | 32 | 11 | 8 | 0 | 51 |
| Market Mapper | 19 | 2 | 5 | 0 | 26 |
| Qualifier | 7 | 6 | 4 | 2 | 19 |
| Buyer Mapper | 29 | 5 | 7 | 3 | 44 |
| Proxy Researcher | 10 | 11 | 13 | 1 | 35 |
| Report Builder | 8 | 5 | 5 | 0 | 18 |
| Channel Strategist | 19 | 3 | 7 | 2 | 31 |
| Contact Finder | 52 | 8 | 7 | 1 | 68 |
| Person Profiler | 10 | 7 | 5 | 2 | 24 |
| Channel Operator | 34 | 9 | 5 | 0 | 48 |
| Conversation Manager | 17 | 5 | 5 | 1 | 28 |
| Analyst | 15 | 13 | 1 | 6 | 35 |
| **All agents** | **252** | **85** | **72** | **18** | **427** |

Notes on the totals:
- Ids are per agent. The same work cited by two agents counts once for each: the HBR "Short Life of Online Sales Leads" is Copywriter S6, Proxy S5 and Report Builder S15. The WhatsApp Business Messaging Policy is Copywriter S30 and Channel Operator S25.
- Buyer Mapper and Contact Finder share works with other agents. The LinkedIn User Agreement is Buyer Mapper S35, Contact Finder S52 and Channel Operator S37. DLA Piper's UAE PDPL page is Buyer Mapper S43 and Contact Finder S27. Unipile's provider limits are Contact Finder S37 and Channel Operator S34, and Unipile's WhatsApp guide is Contact Finder S39 and Channel Operator S33. Google's sender guidelines are Contact Finder S23 and Channel Operator S1; Yahoo's best practices are Contact Finder S24 and Channel Operator S5. Brown, Cai & DasGupta is Contact Finder S68 and Qualifier S16. The u.ae National Economic Register page is Buyer Mapper S28 (partial: the register itself did not load) and Market Mapper S23 (primary for its narrower claim).
- The Conversation Manager shares works with others: the HBR "Short Life" article is also its S15 (teaser only; banned from messages, A3); the WhatsApp Business Messaging Policy is its S8; Google's and Yahoo's sender pages are its S10 and S11 (Channel Operator S1, S5); Huthwaite's SPIN whitepaper is its S16 (Copywriter S40); Voss 2019 "No" and 2025 "Magic Label" are its S18 and S19 (Copywriter S50, S51); Keenan's Gap Selling page is its S20 (Copywriter S41). DLA Piper's UAE PDPL page is its S12 and is labelled **secondary** there (a law firm's summary; the law text was not read), while Buyer Mapper S43 and Contact Finder S27 label the same page primary.
- The Analyst shares works with others: Brown, Cai & DasGupta is its S9 (also Channel Strategist S21 and Qualifier S16, all partial). Its S7 (our own computations) reproduces Channel Strategist S22's Garwood and sample-size figures and adds the small-sample, peeking, O'Brien–Fleming and exaggeration numbers. Six classic statistics papers (Wilson 1927, Garwood 1936, Pocock 1977, Lan & DeMets 1983, Armitage et al. 1969, Wald 1945) are **not verified**: only their Crossref records were matched, and no number rests on them.
- Before v1.1 the Copywriter had 34 sources: 17 primary, 9 partial, 8 secondary. v1.1 brought it to 43 (24 primary). v1.3 added 8 primary sources (S44–S51); no existing status changed.

## The key sales and persuasion books

All six books are cited only by the Copywriter. No other agent cites them; Report Builder S8 has Cialdini as a co-author but is a different paper. No book text was read, so every book entry stays **partial**, or moves up to it. What v1.1 and v1.3 changed is that the specific claims the playbook uses now also rest on the authors' own complete texts (articles, a deck, a Q&A, transcripts, testimony) or on the original studies.

| Book (Copywriter id) | Book status | What now backs the claims (status) |
|---|---|---|
| Cialdini, *Influence* (S2) | partial | Reciprocity: S37 (primary). Commitment: S36 (primary). Social proof: S35 (primary, Cialdini co-author); S44 Cialdini's own testimony (primary). Liking: direction verified by S45 (primary), but the 90% vs 55% figure was not found. Authority, Unity: author's page only. |
| Dixon & Adamson, *The Challenger Sale* (S3) | partial | S38 CEB launch release (primary); challengerinc.com (partial); S39 HBR 2011 (secondary, body unreadable). Nothing new found in v1.3. |
| Rackham, *SPIN Selling* (S4) | partial | S40 Huthwaite whitepaper (primary; the firm's text, not Rackham's). No complete Rackham text found in v1.3. |
| Keenan, *Gap Selling* (S5) | **secondary → partial** (v1.1) | S41 author's company pages (primary); S48 Keenan full podcast transcript (primary); S49 Keenan article (primary) |
| Dixon & McKenna, *The JOLT Effect* (S7) | partial | S46 Dixon's JOLT deck (primary: 84%, 31% vs 6%, 56% vs 44%); S47 authors' Q&A (primary); S42 HBR 2022 (partial, opening only); author interview (in S7) |
| Voss, *Never Split the Difference* (S10) | partial | Voss's own 2019 article (in S10); S43 Voss 2022, S50 Voss 2019, S51 Voss 2025 (primary) |

Verified in v1.3 from the authors' own texts:
- JOLT 84% (re-making the case for change backfires with indecisive buyers) and 31% vs 6% (JOLT sellers vs core performers with highly indecisive buyers): S46. The playbook's CW-043 wording was corrected ("high performers" became JOLT sellers vs core performers).
- Gap Selling current state: environment ("physical and literal"), problem, impact, root cause: S48.
- Liking, direction only (a brief personal exchange cuts impasses: 6% vs 29%; about 9% vs nearly 40%): S45.

Still unverified (would need the book texts):
- JOLT 87% (opportunities with moderate or high indecision): only in an interview's summary bullets; secondary sources disagree on what the 87% refers to. Not used in any rule.
- Rackham: "implication questions are the strongest predictor". No Rackham text found; Keenan's "four times more" attribution (S49) is secondary. Not used as a number.
- Cialdini: liking 90% vs 55% (not matched; S45 gives different numbers), authority (estate agency +20% / +15%), and Unity in his own complete words.
- Gap Selling: "emotion" as a fifth current-state element (Keenan does not name it in S48 or S49).
- Challenger: no new Dixon & Adamson text; the HBR article bodies are paywalled.

---

## Copywriter (agent 9) · `src/paralax/agents/copywriter/playbook/SOURCES.md` (v1.3)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Loewenstein 1994, curiosity, *Psych. Bulletin* · [CMU copy](https://www.andrew.cmu.edu/user/gl20/GeorgeLoewenstein/Papers_files/pdf/PsychofCuriosity.pdf) | Information-gap theory; five curiosity triggers, incl. someone else holding information about you (pp. 75, 87–89, 91) | **primary** |
| S2 | Cialdini, *Influence* (2021) · [Influence at Work](https://www.influenceatwork.com/7-principles-of-persuasion/), [ASU](https://blogs.wpcarey.asu.edu/20250422-gentle-science-persuasion-part-seven-unity) | Seven principles and the example studies; v1.1 checks the mint, sign and towel studies against S35–S37 | **partial** |
| S3 | Dixon & Adamson, *The Challenger Sale* (2011) · [challengerinc.com](https://challengerinc.com/what-is-challenger-sales-methodology/), [HBR 2012 intro](https://hbr.org/2012/07/the-end-of-solution-sales) | Rep profiles; teach, tailor, take control; commercial teaching sequence; 6,000 reps now confirmed by S38 | **partial** |
| S4 | Rackham, *SPIN Selling* (1988) · [Routledge](https://www.routledge.com/SPIN-Selling-1st-Edition/Rackham/p/book/9780566076893), [Huthwaite](https://www.huthwaiteinternational.com/blog/neil-rackham-research-spin) | Research scale (publisher); question types; Rackham on the coaching process (transcript) | **partial** |
| S5 | Keenan, *Gap Selling* (2018) · [Built In](https://builtin.com/articles/gap-selling); author pages S41 | Current state, future state, gap; product after the gap. Upgraded from secondary in v1.1. | **partial** |
| S6 | Oldroyd et al. 2011, "Short Life of Online Sales Leads", *HBR* · [HBR](https://hbr.org/2011/03/the-short-life-of-online-sales-leads) | Teaser only; the widely quoted numbers are secondary and banned from messages | **partial** |
| S7 | Dixon & McKenna, *The JOLT Effect* (2022) · [Penguin](https://www.penguin.com.au/books/the-jolt-effect-9780593538104), [interview](https://customerthink.com/the-problem-of-customer-indecision-and-how-to-get-over-it-interview-with-matt-dixon/) | 2.5M conversations; no-decision losses; 87%, 84%, 31% vs 6% (interview); JOLT steps | **partial** |
| S8 | Kahneman & Tversky 1979, prospect theory · [MIT copy](https://web.mit.edu/curhan/www/docs/Articles/15341_Readings/Behavioral_Decision_Theory/Kahneman_Tversky_1979_Prospect_theory.pdf) | Losses loom larger than gains (p. 279) | **primary** |
| S9 | Tversky & Kahneman 1981, framing, *Science* · [transcription](https://rangevoting.org/TverskyK81.html) | Same choice, different frame, preference reversed (full-text transcription) | **primary** |
| S10 | Voss, *Never Split the Difference* (2016) · [Black Swan: labels](https://www.blackswanltd.com/the-edge/labels-vs.-questions-the-key-to-unlocking-the-floodgates-of-truth-talk), [no-oriented](https://blackswanltd.com/newsletter/4-experts-1-game-changing-strategy-mastering-no-oriented-questions-in-negotiations) | Labels, then calibrated question (Voss 2019); no-oriented questions and overuse warning (instructors 2025) | **partial** |
| S11 | Backlinko × Pitchbox outreach study (2019) · [link](https://backlinko.com/email-outreach-study) | 12M emails; follow-up and personalisation lifts (vendor, correlational) | **primary** |
| S12 | Gong Labs CTA study (2020) · [link](https://www.gong.io/resources/labs/this-surprising-cold-email-cta-will-help-you-book-a-lot-more-meetings/) | Interest CTA best cold; time-slot ask best at deal stage (chart values not read) | **primary** |
| S13 | Gong × Outbound Squad, 28M cold emails (2025) · [link](https://www.gong.io/blog/does-cold-email-even-work-any-more-heres-what-the-data-says) | Pitching cuts replies; ≤100 words; subject-line advice | **primary** |
| S14 | Gong, executives and cold email (2026) · [link](https://www.gong.io/blog/do-execs-really-reply-to-cold-email-here-s-what-the-data-says) | Execs reply less; 50–100 words; benchmarks over meetings | **primary** |
| S15 | Lavender Cold Email Benchmark (2026) · [link](https://www.lavender.ai/blog/the-cold-email-benchmark-report) | Persona lifts readable; content tables unreadable; reading-level claim secondary | **partial** |
| S16 | Hunter, 34M cold emails, word count (2024) · [link](https://hunter.io/blog/cold-email-word-count) | 20–39 words best; word count a weak lever | **primary** |
| S17 | Instantly Cold Email Benchmark 2026 · [link](https://instantly.ai/cold-email-benchmark-report-2026) | Reply-rate tiers; share of replies from follow-ups; sample undisclosed | **primary** |
| S18 | Woodpecker follow-up statistics (2025) · [link](https://woodpecker.co/blog/follow-up-statistics/) | Replies with vs without follow-up; sample undisclosed | **primary** |
| S19 | Belkins B2B follow-up statistics (2025 data) · [link](https://belkins.io/blog/sales-follow-up-statistics) | Step-by-step reply and meeting shares | **primary** |
| S20 | Boomerang, 40M emails (2016) · [link](https://blog.boomerangapp.com/2016/02/7-tips-for-getting-more-responses-to-your-emails-with-data/) | Reading level, length, questions vs response (non-cold) | **primary** |
| S21 | Sahni, Wheeler & Chintagunta 2018, *Marketing Science* · [Stanford](https://www.gsb.stanford.edu/faculty-research/publications/personalization-email-marketing-role-non-informative-advertising) | Name in subject line raised opens and leads (official abstract page) | **partial** |
| S22 | White et al. 2008, personalisation reactance, *Marketing Letters* · [Illinois release](https://news.illinois.edu/personal-information-in-e-mail-marketing-can-backfire-study-indicates/) | Unjustified personal detail triggers reactance (university release) | **partial** |
| S23 | Jakesch et al. 2019, AI-mediated communication, CHI · [author copy](https://s.tech.cornell.edu/assets/papers/aimc.pdf) | Suspected-AI text trusted less; folk tells of AI text | **primary** |
| S24 | Kobak et al. 2024/25, LLM excess vocabulary · [arXiv](https://arxiv.org/html/2406.07016v5) | AI-tell word list with frequency ratios | **primary** |
| S25 | Oppenheimer 2006, needless complexity · [EurekAlert listing](https://www.eurekalert.org/news-releases/808085) | Complex wording makes authors seem less intelligent (abstract via search) | **secondary** |
| S26 | Huang et al. 2017, question-asking and liking, *JPSP* | Follow-up questions increase liking (abstract via search) | **secondary** |
| S27 | Glikson et al. 2018 + Lai & Mayiwar 2023, smileys · [FORRT atlas](https://forrt.org/flora-replication-atlas/doi/10.1177/1948550617720269/) | Smileys lower competence, raise warmth. SOURCES.md says partial; mapped to secondary because only a third-party replication summary was read. | **secondary** |
| S28 | Cacioppo & Petty 1979, message repetition, *JPSP* | Agreement rises then falls with repetition (abstract via search) | **secondary** |
| S29 | US ITA, UAE Country Commercial Guide: business travel · [trade.gov](https://www.trade.gov/country-commercial-guides/united-arab-emirates-business-travel) | Greetings, titles, prompt replies, working week | **primary** |
| S30 | WhatsApp Business Messaging Policy · [link](https://whatsappbusiness.com/hi/policy/) | Opt-in, opt-out, no spam, honest identity | **primary** |
| S31 | MoHRE, Ramadan working hours (2026) · [MoHRE](https://www.mohre.gov.ae/en/media-center/news/12/2/2026/reduction-of-working-hours-for-private-sector-employees-by-two-hours-daily-during-the-holy-month-of) | Two hours less a day in Ramadan. SOURCES.md says partial; mapped to secondary because the text was seen only via the search index. | **secondary** |
| S32 | UAE weekend change, Dec 2021 · [The National](https://www.thenationalnews.com/uae/government/2021/12/07/breaking-uae-makes-major-changes-to-working-week) | Mon–Fri noon federal week from 2022 (news via search) | **secondary** |
| S33 | LinkedIn invitation notes · [LinkedIn help](https://www.linkedin.com/help/linkedin/answer/46662) + vendor help pages | "Add a note" read; character and monthly limits from vendors | **secondary** |
| S34 | Paralax internal: `docs/SOP-V3-snapshot.txt`, `docs/PROJECT_CONTEXT.md`, `docs/specs/2026-11-08-week1-design.md` | SOP §8–11, guardrails, gates, UAE compliance pack | **primary** |
| S35 | Goldstein, Cialdini & Griskevicius 2008, towel norms, *JCR* · [UMN copy](https://carlsonschool-d8.prd.umn.edu/sites/carlsonschool.umn.edu/files/2018-10/118359.pdf) | Same-room norm 49.3% vs standard card 37.2%; other norms did not differ (new v1.1) | **primary** |
| S36 | Freedman & Fraser 1966, foot-in-the-door, *JPSP* · [MIT copy](https://web.mit.edu/curhan/www/docs/Articles/15341_Readings/Influence_Compliance/Freedman_Fraser_Foot-in-the-door.pdf) | 76% vs 16.7% agreed to the big sign; counts everyone asked first (pp. 200–201; new v1.1) | **primary** |
| S37 | Strohmetz et al. 2002, sweets and tipping, *JASP* · [Cornell eCommons](https://ecommons.cornell.edu/entities/publication/49ee9efd-b182-49af-8346-a3c63391a552) | Mean tips by condition; unexpected second sweet highest (new v1.1) | **primary** |
| S38 | CEB launch release for *The Challenger Sale* (14 Nov 2011) · [PR Newswire](https://prnewswire.com/news-releases/the-rise-of-the-challenger-sale-corporate-executive-board-research-confirms-the-demise-of-relationship-selling-133831648.html) | 6,000+ reps; Challenger defined by teach, tailor, take control; promotional (new v1.1) | **primary** |
| S39 | Dixon & Adamson 2011, "Selling Is Not About Relationships", *HBR* · [HBR](https://hbr.org/2011/09/selling-is-not-about-relatio) | Body unreadable; figures only via a search-engine summary; none used (new v1.1) | **secondary** |
| S40 | Huthwaite, "The science behind SPIN Selling" (2025) · [PDF](https://www.huthwaiteinternational.com/hubfs/Whitepapers%20-%202025/Whitepaper%20PDFs/The%20Science%20behind%20SPIN%20Selling.pdf) | Explicit vs implied needs in major sales; implication questions; closing hurts (new v1.1) | **primary** |
| S41 | A Sales Growth Company (Keenan), Gap Selling pages · [method](https://salesgrowth.com/gap-selling-method/), [book](https://salesgrowth.com/gap-selling-book/) | Current state, future state, gap; diagnose before solution; resistance to change (new v1.1) | **primary** |
| S42 | Dixon & McKenna 2022, "Stop Losing Sales to Customer Indecision", *HBR* · [HBR](https://hbr.org/2022/06/stop-losing-sales-to-customer-indecision) | 2.5M+ conversations; 40–60% lost to no decision (opening only; new v1.1) | **partial** |
| S43 | Voss 2022, "Negotiator Concepts That Have Evolved…", Black Swan · [link](https://www.blackswanltd.com/newsletter/expert-negotiator-concepts-that-have-evolved-since-never-split-the-difference-was-published) | Labels can replace questions; accusation-audit phrasing (new v1.1) | **primary** |
| S44 | Cialdini 2007, US House testimony on social norms · [House Science](https://science.house.gov/sites/republicans.science.house.gov/files/documents/hearings/092507_cialdini.pdf) | Descriptive norms; calling a bad habit common spreads it (Petrified Forest); its towel +34% is from a manuscript, so S35 figures are quoted instead (new v1.3) | **primary** |
| S45 | Nadler & Shestowsky 2006, e-negotiation chapter · [Northwestern PDF](https://wwws.law.northwestern.edu/faculty/fulltime/nadler/nadler_shestowsky.pdf) | Rapport studies behind Cialdini's liking example: impasse 6% vs 29%, about 9% vs nearly 40%; 90%/55% not found (new v1.3) | **primary** |
| S46 | Dixon 2023, JOLT webinar deck · [PDF](https://typo9demo.canto.com/fileadmin/canto/2.2.23_WBD_Jolt%20Webinar_Deck.pdf) | 2.5M calls; 84% backfire; 56% vs 44%; 31% vs 6% (JOLT vs core sellers); third-party file host (new v1.3) | **primary** |
| S47 | Dixon & McKenna 2022, Tethr Q&A · [Tethr (archived)](https://www.tethr.com/blog/jolt-effect-qa-with-matt-dixon-and-ted-mckenna) | 8,300+ factors tagged; indecision is fear of personal blame; JOLT steps (new v1.3) | **primary** |
| S48 | Keenan 2023, RevPartners podcast transcript · [link](https://blog.revpartners.io/en/revops-articles/podcast-pit-stop-keenan-on-close-the-gap-close-the-deal) | Current state: environment, problem, impact, root cause; buyers "buy the gap"; diagnose before recommending (new v1.3) | **primary** |
| S49 | Keenan 2026, "Gap Selling vs. SPIN Selling" · [link](https://salesgrowth.com/gap-selling-vs-spin-selling/) | Root cause and cost of inaction before the future state; its SPIN figure is secondary and unused (new v1.3) | **primary** |
| S50 | Voss 2019, "How Expert Negotiators Use 'No' to Close" · [link](https://www.blackswanltd.com/newsletter/how-expert-negotiators-use-no-to-close) | No-oriented question swaps; a "no" feels safe (new v1.3) | **primary** |
| S51 | Voss 2025, "The Magic Label: Have You Given Up On ___?" · [link](https://www.blackswanltd.com/newsletter/the-magic-label-have-you-given-up-on-_____) | Follow-up for silence; loss-aversion rationale; no data (new v1.3) | **primary** |

## Market Mapper (agent 1) · `src/paralax/agents/market_mapper/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3, `docs/SOP-V3-snapshot.txt` | Agent 1 job, acceptance rules, KPI, standards, worked example | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | Decisions #9, #12–14; guardrail 8; §3a, §4, §9, §10 | **primary** |
| S3 | Week-1 design spec + `brief_validation.py`, `normalize.py` | WhatsApp first-touch rule; agent contract; brief checks | **primary** |
| S4 | Google, Text Search (New) · [docs](https://developers.google.com/maps/documentation/places/web-service/text-search) | 60-result cap; paging; bias vs restriction; field mask | **primary** |
| S5 | Google, Nearby Search (New) · [docs](https://developers.google.com/maps/documentation/places/web-service/nearby-search) | 20 results, no paging, circle only | **primary** |
| S6 | Google, Place Data Fields (New) · [docs](https://developers.google.com/maps/documentation/places/web-service/data-fields) | Which fields trigger which SKU | **primary** |
| S7 | Google Maps Platform pricing · [docs](https://developers.google.com/maps/billing-and-pricing/pricing) | Free caps and price per 1,000 per SKU | **primary** |
| S8 | Google, Places API policies · [docs](https://developers.google.com/maps/documentation/places/web-service/policies) | Caching limits; Place IDs storable; no scraping (service terms truncated) | **primary** |
| S9 | Google, Place IDs · [docs](https://developers.google.com/maps/documentation/places/web-service/place-id) | IDs change; refresh after 12 months | **primary** |
| S10 | Google, Place Types (New) · [docs](https://developers.google.com/maps/documentation/places/web-service/place-types) | Table A types; no `used_car_dealer` | **primary** |
| S11 | Google, Place Details (New) · [docs](https://developers.google.com/maps/documentation/places/web-service/place-details) | Up to five reviews; language fallback | **primary** |
| S12 | Google, Places usage and billing · [docs](https://developers.google.com/maps/documentation/places/web-service/usage-and-billing) | Billed at the highest SKU the field mask triggers | **primary** |
| S13 | Brittain & Böhning 2009, capture–recapture · [PDF](http://www.personal.soton.ac.uk/dab1f10/Brittain_Boehning.pdf) | Lincoln–Petersen, Chapman, Chao; dependence bias | **primary** |
| S14 | Ardilly & Koumarianos 2025, Insee · [Insee](https://www.insee.fr/fr/statistiques/8328888) | Capture–recapture assumptions (landing page and summary) | **partial** |
| S15 | Sun et al. (arXiv 2008.00127) and *AJE* 2024 | Positive dependence underestimates N (abstracts via search) | **secondary** |
| S16 | Brown, Cai & DasGupta 2001, binomial intervals, *Stat. Science* | Use Wilson or Jeffreys, not Wald (abstract and record) | **partial** |
| S17 | Stripe, "TAM, SAM, and SOM" · [Stripe](https://stripe.com/resources/more/tam-sam-and-som) | Bottom-up vs top-down sizing (industry source) | **primary** |
| S18 | Levitt 1960, "Marketing Myopia", *HBR* | Define the business by the customer need (summaries) | **secondary** |
| S19 | Bonoma & Shapiro 1983/84, nested segmentation · [MSI](https://www.msi.org/working-papers/industrial-market-segmentation-a-nested-approach/) | Outer-to-inner segmentation layers (listing and summaries) | **secondary** |
| S20 | Elmagarmid et al. 2007, duplicate detection · [author draft](http://www.cs.purdue.edu/homes/ake/pub/survey2.pdf) | Standardise first; Jaro–Winkler; tf-idf; blocking | **primary** |
| S21 | UK MoJ Splink docs · [Fellegi–Sunter](https://moj-analytical-services.github.io/splink/topic_guides/theory/fellegi_sunter.html), [blocking](https://moj-analytical-services.github.io/splink/topic_guides/blocking/blocking_rules.html) | m/u probabilities; match weights; strict blocking rules | **primary** |
| S22 | UAE MOFA, "The Emirates" · [MOFA](https://www.mofa.gov.ae/en/The-UAE/The-Emirates) | The seven emirates | **primary** |
| S23 | u.ae, National Economic Register · [u.ae](https://u.ae/en/information-and-services/business/important-digital-services/national-economic-register) | Federal licence lookup exists (access and coverage unverified) | **primary** |
| S24 | Khaleej Times 2024, trade-name rules · [link](https://khaleejtimes.com/life-and-living/uae-how-to-register-trade-name-for-businesses-fees-guidelines-explained) | Arabic/English trade names; transliteration. SOURCES.md says press source read; mapped to secondary because the regulators' own rules were not read. | **secondary** |
| S25 | Free zones and entity suffixes (Wikipedia, Gulf News, consultants) | 40+ free zones; FZE/FZCO/FZ-LLC suffixes | **secondary** |
| S26 | Restatement of S8 + S1 §3 + S2 guardrail 8 | Read-only, human-paced research; no Maps scraping | **primary** |

## Qualifier (agent 2) · `src/paralax/agents/qualifier/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3 §2 Qualifier | Three scores, priority rules, standards, KPI, dealer example | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | Defaults, guardrails 4/5/8, decision proposals, training method | **primary** |
| S3 | Week-1 spec Gate 3 + `evidence.py`, `market.py` | Evidence fields; scores and priority storage | **primary** |
| S4 | HubSpot, ICP vs buyer persona · [HubSpot](https://blog.hubspot.com/customers/ideal-customer-profiles-and-buyer-personas-are-they-different) | ICP is company-level; persona is individual (industry source) | **primary** |
| S5 | Bonoma & Shapiro 1983/84 · [MSI](https://www.msi.org/working-papers/industrial-market-segmentation-a-nested-approach/) | Nested segmentation layers (summaries) | **secondary** |
| S6 | Wu, Andreev & Benyoucef 2024, lead scoring review | 44 studies; predictive vs rule-based (abstract) | **partial** |
| S7 | D'Haen & Van den Poel 2013, *IMM* | Iterative prospect prediction (abstract) | **partial** |
| S8 | Dawes 1979, improper linear models · [CMU PDF](https://www.cmu.edu/dietrich/sds/docs/dawes/the-robust-beauty-of-improper-linear-models-in-decision-making.pdf) | Unit weights beat intuition (abstract and summaries; PDF located, not read) | **partial** |
| S9 | Grove et al. 2000, clinical vs mechanical prediction | Mechanical about 10% more accurate (abstract) | **partial** |
| S10 | Acemoglu et al. 2022, AI and online vacancies, *JOLE* | Postings reveal current spending priorities (abstract and excerpts) | **partial** |
| S11 | LinkedIn Help, free job post · [link](https://www.linkedin.com/help/linkedin/answer/a517777) | 14 days active; closes after 30 days | **primary** |
| S12 | Google Place Details + Places policies · [details](https://developers.google.com/maps/documentation/places/web-service/place-details), [policies](https://developers.google.com/maps/documentation/places/web-service/policies) | Five reviews; no scraping or storing reviews | **primary** |
| S13 | G2 Glossary, "Intent data" · [G2](https://www.g2.com/glossary/intent-data-definition) | Vendor definition of intent data (via search summary) | **secondary** |
| S14 | MEDDICC, "Who created MEDDIC?" · [link](https://meddicc.com/resources/who-created-meddic) | Origin (PTC, 1996) and letters | **primary** |
| S15 | BANT / CHAMP vendor and training blogs | Letter definitions only | **secondary** |
| S16 | Brown, Cai & DasGupta 2001 | Wilson or Jeffreys for small n (abstract and record) | **partial** |
| S17 | Newcombe 1998, difference of proportions | Hybrid-score interval. SOURCES.md says primary, partial; mapped to secondary because it was known via the R `Epi::ci.pd` documentation, not the paper. | **secondary** |
| S18 | Katz et al. 1978, risk-ratio interval | Standard log-method formula (cited, not read) | **not verified** |
| S19 | Fleiss, Levin & Paik 2003, two-proportion sample size | Standard formula; values computed in-house (cited, not read) | **not verified** |

## Buyer Mapper (agent 3) · `src/paralax/agents/buyer_mapper/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3 agent 3 + worked example | Roles and waves, standards, tools, acceptance rule, KPI 3+; dealer run 36/22/24, 33 not on LinkedIn | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | #9, #10 (no fixed number), #12; guardrails 5, 7, 8, 9, 11; §3a | **primary** |
| S3 | Owner decisions 2026-11-09 | A4, A5, B2 (B2 does not mention research reads) | **primary** |
| S4 | Internal code + Qualifier/Market Mapper rules | `Person`/`Lead` fields; QL-006, QL-008, QL-014; MM-025 | **primary** |
| S5 | Gartner, B2B Buying Journey · [link](https://www.gartner.com/en/sales/insights/b2b-buying-journey) | "6 to 10 decision makers", six jobs, 17% (site returned 403) | **not verified** |
| S6 | Growth Method summary of Gartner · [link](https://www.growthmethod.com/gartner-b2b-buying-journey/) | 17% / 5–6% / 6–10 as commonly quoted; no year or sample | **secondary** |
| S7 | Gartner release 25 Jun 2025 (wire copy) · [MarketScreener](https://uk.marketscreener.com/quote/stock/GARTNER-INC-40311131/news/Gartner-Sales-Survey-Finds-61-of-B2B-Buyers-Prefer-a-Rep-Free-Buying-Experience-50340554/) | n = 632; 73% avoid suppliers sending irrelevant outreach | **secondary** |
| S8 | Gartner release 9 Mar 2026 · [link](https://www.gartner.com/en/newsroom/press-releases/2026-03-09-gartner-sales-survey-finds-67-percent-of-b2b-buyers-prefer-a-rep-free-experience) | 67%, n = 646 (search summaries only; not used in rules) | **secondary** |
| S9 | Adamson, Dixon & Toman 2012, *HBR* · [HBR](https://hbr.org/2012/07/the-end-of-solution-sales) | Opening only; profiles not in the readable part | **partial** |
| S10 | Thoreson 2012 summary · [CustomerThink](https://customerthink.com/end_of_solution_sales/) | Seven stakeholder profiles; mobilisers | **secondary** |
| S11 | Adamson 2012, CEB blog (author's post) · [Goodreads](https://www.goodreads.com/author_blog_posts/1985207-the-4-customer-contacts-that-waste-reps-time) | 3 mobilisers, 3 talkers, 1 blocker; talkers lead to dead ends | **primary** |
| S12 | CEB release 20 Oct 2015 · [PR Newswire](https://www.prnewswire.com/news-releases/connecting-with-the-wrong-customer-can-kill-your-biggest-sale-300162516.html) | 5.4 stakeholders; likelihood 30% above five | **primary** |
| S13 | CEB release 21 Nov 2016 · [PR Newswire](https://www.prnewswire.com/news-releases/leading-b2b-sales-organizations-challenge-align--prescribe-to-get-deals-done-300366247.html) | 5.4 (2014) → 6.8 (2016); 57% before engaging a rep | **primary** |
| S14 | Toman, Adamson & Gomez 2017, *HBR* · [HBR](https://hbr.org/2017/03/the-new-sales-imperative) | Summary only; 6.8 cited from S13 | **partial** |
| S15 | Forrester release 4 Dec 2024 · [link](https://www.forrester.com/press-newsroom/forrester-the-state-of-business-buying-2024/) | 13 people per decision; 89% cross-department | **primary** |
| S16 | Forrester blog 4 Dec 2024 · [link](https://www.forrester.com/blogs/state-of-business-buying-2024/) | 16,000+ buyers; 13 people (stall figure conflicts with S15) | **primary** |
| S17 | Forrester release 21 Jan 2026 · [link](https://www.forrester.com/press-newsroom/forrester-2026-the-state-of-business-buying/) | 13 internal + 9 external influencers | **primary** |
| S18 | Forrester blog 14 Apr 2021 · [link](https://www.forrester.com/blogs/three-seismic-shifts-in-buying-behavior-from-forresters-2021-b2b-buying-survey/) | n > 950; 63% of purchases > 4 people (47% in 2017) | **primary** |
| S19 | Dubai Media Office 2023, family business · [link](https://mediaoffice.ae/en/news/2023/July/23-07/Dubai-family-business-sector) | 90% of UAE private companies family-owned (underlying MoE report not found) | **primary** |
| S20 | Clyde & Co 2023, Family Business Law · [link](https://www.clydeco.com/en/insights/2023/01/synopsis-of-new-uae-family-business-law) | Decree-Law 37/2022, in force 11 Jan 2023; opt-in | **primary** |
| S21 | Tharawat, GCC succession · [link](https://www.tharawat-magazine.com/family-business-winning-strategies/succession-planning-gcc-family-business/) | Founders "not highly participatory"; eldest-son succession (qualitative) | **primary** |
| S22 | Al Tayer Motors Kia release · [link](https://www.altayermotors.com/kia/news-events/al-tayer-motors-and-premier-motors-lead-kias-next-era-in-the-uae/) | Family Chairman/Vice-Chairman/MD + professional CEO (one example) | **primary** |
| S23 | Al-Futtaim Automall brand page · [link](https://www.alfuttaim.com/?p=2060) | Separate used-car unit; 5 showrooms; 800+ staff | **primary** |
| S24 | Automall release 2017 (Zawya) · [link](https://www.zawya.com/en/press-release/al-futtaim-automall-to-open-uaes-biggest-used-car-site-kauam1o8) | Unit has its own MD and Operations Director | **primary** |
| S25 | Al-Futtaim Abu Dhabi Automall release (Zawya) · [link](https://www.zawya.com/en/press-release/companies-news/al-futtaim-automotive-strengthens-abu-dhabi-presence-with-new-automall-and-auto-center-exgi0gen) | Current named MD of Automall | **primary** |
| S26 | The National 2011, Arabian Automobiles pre-owned · [link](https://thenationalnews.com/business/dealer-launches-uae-s-largest-used-car-business-1.596385) | Separate pre-owned operation; later CPO titles via snippets only | **secondary** |
| S27 | Hyundai / Juma Al Majid CPO release 2013 (Zawya) · [link](https://www.zawya.com/en/press-release/hyundai-opens-certified-pre-owned-showroom-in-dubai-uae-kykymhw0) | Dedicated certified pre-owned showroom | **primary** |
| S28 | u.ae, National Economic Register · [u.ae](https://u.ae/en/information-and-services/business/important-digital-services/national-economic-register) | Federal licence lookup; register did not load, so name fields unverified | **partial** |
| S29 | Dubai DET licence search | Whether owner/manager names are public (blogs only, conflicting) | **not verified** |
| S30 | DMCC Business Directory terms · [link](https://dmcc.ae/business-directory) | No copying, incl. for email or telephone marketing | **primary** |
| S31 | ADGM public register | Whether directors are shown (403; third parties conflict) | **not verified** |
| S32 | DIFC public register · [link](https://www.difc.com/public-register) | Title only; no field list | **partial** |
| S33 | Google Business Profile Help, replies · [link](https://support.google.com/business/answer/3474050) | Replies show as the business; personal name not shown | **primary** |
| S34 | LinkedIn Help, public profile visibility · [link](https://www.linkedin.com/help/linkedin/answer/a518980) | Member chooses public sections; full profile may need login | **primary** |
| S35 | LinkedIn User Agreement §8.2 · [link](https://www.linkedin.com/legal/user-agreement) | No scraping, copying or bots | **primary** |
| S36 | Proskauer 2022, hiQ v LinkedIn · [link](https://newmedialaw.proskauer.com/2022/12/08/hiq-and-linkedin-reach-proposed-settlement-in-landmark-scraping-case/) | Breach of User Agreement; $500k judgment; injunction (law-firm summary) | **secondary** |
| S37 | IFLA 2018, Arabic names · [IFLA](https://repository.ifla.org/handle/20.500.14598/3933) | ism, nasab (bin), laqab, nisba, honorifics | **primary** |
| S38 | Kay & Rineer 2012 (SAS), AMTA · [PDF](https://aclanthology.org/www.mt-archive.info/AMTA-2012-Kay.pdf) | 9 Latin spellings of محمد; strip Al/El/Abdel/Abu; canonical forms | **primary** |
| S39 | Yousef 2013, cross-language name mapping · [arXiv](https://arxiv.org/abs/1405.6293) | Arabic Soundex + proximity matching (abstract) | **partial** |
| S40 | Al Saloom 2012, *The National* · [link](https://thenationalnews.com/lifestyle/ask-ali-arabic-titles-and-respect-for-the-quran-1.392640) | Meanings of "Sheikh" (column) | **primary** |
| S41 | Fellegi & Sunter 1969, *JASA* · [reprint](https://cs.cornell.edu/~shmat/courses/cs6434/fellegi-sunter.pdf) | Link / possible / non-link; m/u weights; rarer names weigh more | **primary** |
| S42 | Winkler 2006, Census RRS 2006-02 · [PDF](https://www.census.gov/content/dam/Census/library/working-papers/2006/adrm/rrs2006-02.pdf) | Jaro / Jaro-Winkler for names | **primary** |
| S43 | DLA Piper, UAE PDPL · [link](https://www.dlapiperdataprotection.com/countries/uae-general/law.html) | Arts. 4, 5, 15, 17; Executive Regulations unpublished (Jan 2025) | **primary** |
| S44 | PDPL English text, unofficial · [link](https://www.privacyguide.in/UAELaw.html) | Art. 4(2) made public by the subject; Art. 5 wording | **secondary** |

## Proxy Researcher (agent 4) · `src/paralax/agents/proxy_researcher/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3 §4, §5, §9, worked example | Job, acceptance rule, four steps, standards, DubiCars figures | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | DubiCars results; decisions; guardrails; lessons | **primary** |
| S3 | Week-1 design spec §2, §4, §6 | UTC storage; evidence gate; day-2 and day-6 methods | **primary** |
| S4 | DubiCars analyser code (`analysis.py`, read-only) | Working clock; message kinds; human-vs-bot order | **primary** |
| S5 | Oldroyd et al. 2011, *HBR* · [HBR](https://hbr.org/2011/03/the-short-life-of-online-sales-leads) | 2,241 firms audited; within-hour odds (secondary-verified; paywalled) | **secondary** |
| S6 | InsideSales/MIT Lead Response study 2007 · [PDF](https://www.mortech.com/hs-fs/hub/25649/file-13535879-pdf/docs/mit_study.pdf) | 100× / 21× odds at 30 vs 5 minutes (vendor-run summary) | **primary** |
| S7 | Drift lead-response test 2017 · [Medium](https://medium.com/marketing-102/we-tested-the-response-times-of-433-sales-teams-here-are-the-results-ef2fd005072e) | ~7% replied in 5 minutes (403 on fetch; search summaries) | **secondary** |
| S8 | ESOMAR, *Mystery Shopping Studies* · [ESOMAR](https://ana.esomar.org/documents/mystery-shopping-studies) | Definition; limits on competitors' time; "project" vs "research" | **primary** |
| S9 | MRS, *Guidelines for Mystery Shopping Research* · [PDF](https://www.mrs.org.uk/pdf/2013-01-14%20Mystery%20Shopping%20Research%20Guidelines.pdf) | Scenario design; timing; rule B44; competitor guidance | **primary** |
| S10 | MSPA Americas Code of Ethics · [link](https://www.mspa-americas.org/code-of-ethics/) | Detailed code behind a member login | **not verified** |
| S11 | Wilson 1998, *Managing Service Quality* · [Strathprints](https://strathprints.strath.ac.uk/45596/) | Mystery shopping as participant observation (abstract) | **partial** |
| S12 | Finn & Kayandé 1999, *J. Retailing* | Outlet scores need several visits. SOURCES.md says abstract-verified; mapped to secondary because the abstract was seen via the search index. | **secondary** |
| S13 | Blessing & Natter 2019, *J. Retailing* · [RePEc](https://ideas.repec.org/a/eee/jouret/v95y2019i3p47-62.html) | Shopper ratings weakly predict satisfaction and sales (abstract) | **partial** |
| S14 | Duurland 2017, Twente thesis · [record](https://essay.utwente.nl/71703) | "Nine visits" (search summary only) | **secondary** |
| S15 | Proserpio & Zervas 2017, *Marketing Science* · [BU](https://open.bu.edu/handle/2144/40312) | +0.12 stars, +12% reviews after responding (abstract) | **partial** |
| S16 | Chevalier, Dover & Mayzlin 2018 · [NBER](https://www.nber.org/papers/w23299) | Responses stimulate negative reviewing (abstract) | **partial** |
| S17 | Wang & Chaudhry 2018, *JMR* · [record](https://econbiz.de/Record/when-and-how-managers-responses-to-online-reviews-affect-subsequent-reviews-wang-yang/10011844978) | Responses to negative vs positive reviews (abstract) | **partial** |
| S18 | Luca & Zervas 2016, *Mgmt Science* · [DASH](https://dash.harvard.edu/handle/1/22836596) | ~16% of Yelp reviews filtered (abstract) | **partial** |
| S19 | FTC rule on reviews, 16 CFR 465 · [Federal Register mirror](https://open-gov.usebase.io/federal-register/2024-18519) | Categories of review abuse (summary and law-firm briefs) | **secondary** |
| S20 | BrightLocal, Local Consumer Review Survey 2026 · [BrightLocal](https://www.brightlocal.com/research/local-consumer-review-survey/) | Recency and reply-preference figures (read in a PinMeTo summary) | **secondary** |
| S21 | Pontiki et al. 2014, SemEval aspect sentiment · [ACL](https://aclanthology.org/S14-2004/) | Aspect categories and polarity labels (abstract) | **partial** |
| S22 | Tirunillai & Tellis 2014, *JMR* | Latent quality dimensions shift over time (abstract) | **partial** |
| S23 | Apify Google Maps Reviews Scraper README · [Apify](https://apify.com/compass/google-maps-reviews-scraper) | Review field names; date filter needs "Newest" | **primary** |
| S24 | Outscraper SDK examples · [PyPI](https://pypi.org/project/outscraper/) | Review field names (example payloads) | **secondary** |
| S25 | WhatsApp Help, click to chat · [FAQ](https://faq.whatsapp.com/5913398998672934) | wa.me link format; `?text=` pre-fills only | **primary** |
| S26 | WhatsApp Business greeting/away messages (third-party guides) · [Rasayel](https://learn.rasayel.io/en/books/whatsapp/whatsapp-business-app/greeting-and-away-messages) | Greeting, away and quick-reply behaviour | **secondary** |
| S27 | Palin et al. 2019, mobile typing, MobileHCI · [Aalto](https://userinterfaces.aalto.fi/typing37k) | 36.2 wpm mean (abstract) | **partial** |
| S28 | Luo et al. 2019, chatbot disclosure, *Marketing Science* | Disclosure cut purchases sharply (abstract) | **partial** |
| S29 | EU AI Act Art. 50 | Duty to tell people they talk to AI (law-firm and vendor summaries) | **secondary** |
| S30 | u.ae, public-sector working hours · [u.ae](https://u.ae/en/information-and-services/jobs/Sector-of-employment/working-in-uae-government-sector/working-hours-in-the-public-sector) | Federal and emirate government hours; nothing on private sector | **primary** |
| S31 | Private-sector working week (Ius Laboris; Mercer via The National) · [Ius Laboris](https://iuslaboris.com/insights/a-new-working-week-in-the-uae-from-1-january-2022/) | Private sector not mandated; most moved to Mon–Fri | **secondary** |
| S32 | Friday prayer time (Gulf Today 2026; The National 2021) · [Gulf Today](https://www.gulftoday.ae/news/2026/01/01/worshippers-urged-to-adhere-to-the-new-friday-prayers-time) | 12:45 from 2 Jan 2026 | **secondary** |
| S33 | MoHRE, private-sector hours and Ramadan · [MoHRE](https://mohre.gov.ae/en/media-center/news/4/3/2024/mohre-reduction-of-2-working-hours-during-ramadan-for-private-sector-employees) | 8 h/day, 48 h/week; −2 h in Ramadan (via search, not fetched) | **secondary** |
| S34 | Federal Decree-Law 34/2021 Art. 44 (summaries) | Recording without consent is a privacy offence; needs legal review | **secondary** |
| S35 | Hershbein & Kahn 2018, *AER* | Vacancy postings as a firm-level signal (abstract) | **partial** |

## Report Builder (agent 5) · `src/paralax/agents/report_builder/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3 §5, §9, §11, worked example | Job, acceptance rule, standards, Falcons GT example, jab 2 | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | Example message; guardrail 4; time zones; never delete history | **primary** |
| S3 | Week-1 design spec §2, §4 | Gate 3 numbers; Gate 6 no other company named; UTC | **primary** |
| S4 | Proxy Researcher playbook v1.0 | Finding schema; measured vs estimate; censoring; working clock | **primary** |
| S5 | Goldstein & Spiegelhalter 1996, league tables, *JRSS A* · [RePEc](https://ideas.repec.org/a/bla/jorssa/v159y1996i3p385-409.html) | Ranks carry wide uncertainty (abstract) | **partial** |
| S6 | Spiegelhalter 2005, funnel plots, *Stat. Med.* · [FunnelPlotR README](https://cran.uni-muenster.de/web/packages/FunnelPlotR/readme/README.html) | Plot estimate vs precision. SOURCES.md says abstract-verified; mapped to secondary because the abstract was read as quoted in third-party package docs. | **secondary** |
| S7 | Kluger & DeNisi 1996, feedback interventions · [SWOV](https://swov.nl/nl/publicatie/effects-feedback-interventions-performance-historical-review-meta-analysis-and) | d = 0.41; over a third of interventions hurt (catalogue abstract + summary) | **secondary** |
| S8 | Schultz et al. 2007, social norms (Cialdini co-author) · [2018 reprise](https://www.scranton.edu/faculty/nolan/pdfs/social-norms-reprise_perspectives_schultz-et-al2018.pdf) | Boomerang for low users; approval cue removes it (abstract) | **partial** |
| S9 | Allcott 2011, Opower norms · [MIT CEEPR](https://ceepr.mit.edu/workingpaper/social-norms-and-energy-conservation) | −2.0% average; bigger for heavy users (abstract) | **partial** |
| S10 | Bradley et al. 2009, positive deviance · [PDF](https://implementationscience.biomedcentral.com/track/pdf/10.1186/1748-5908-4-25) | Four-step positive-deviance method (abstract) | **partial** |
| S11 | Gigerenzer & Edwards 2003, *BMJ* · [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC200816) | Natural frequencies beat probabilities. SOURCES.md says abstract-verified; mapped to secondary because the key example was confirmed via a summary. | **secondary** |
| S12 | Mastrandrea et al. 2010, IPCC uncertainty note · [PDF](https://www.ipcc.ch/site/assets/uploads/2017/08/AR5_Uncertainty_Guidance_Note.pdf) | Calibrated likelihood language; ranges over words (table image unread) | **primary** |
| S13 | Cleveland & McGill 1984, graphical perception, *JASA* | Ranking of perceptual tasks. SOURCES.md says abstract-verified; mapped to secondary because only course summaries were read. | **secondary** |
| S14 | UK Analysis Function, charts guidance · [link](https://analysisfunction.civilservice.gov.uk/policy-store/data-visualisation-charts/) | Message titles; sorted bars; direct labels; sources under charts | **primary** |
| S15 | Oldroyd et al. 2011 (= Proxy S5) | Within-hour qualification odds (secondary-verified) | **secondary** |
| S16 | InsideSales/MIT 2007 (= Proxy S6) | 100× / 21× odds (summary PDF) | **primary** |
| S17 | Proserpio & Zervas 2017; Chevalier et al. 2018 (= Proxy S15, S16) | Mixed evidence on responding to reviews (abstracts) | **partial** |
| S18 | ESOMAR 2005; MRS 2011 (= Proxy S8, S9) | No disadvantaging individuals; not "research" when used to approach | **primary** |

## Channel Strategist (agent 6) · `src/paralax/agents/channel_strategist/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3, `docs/SOP-V3-snapshot.txt` | §6 job, acceptance rule, KPI ±25% and 200-send re-plan, channel table, standards; §3, §7, §10, §11, §12; dealer example | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | #2, #9, #12, #13, #14, #16; guardrails 5, 6, 7, 10; §3a; §4 brief | **primary** |
| S3 | Owner decisions 2026-11-09 | A2 hours, A4 no recording, A5 role addresses; B1/B2 switches; C guardrails | **primary** |
| S4 | Channel Operator KB v1.1 (playbook, defaults, `pricing/providers.md`, sources) | Per-account limits, caps, health rules, prices; reused, not duplicated | **primary** |
| S5 | Copywriter KB v1.3 | CW-008, CW-017, CW-018; C4 touch counts | **primary** |
| S6 | Instantly Cold Email Benchmark 2026 · [link](https://instantly.ai/cold-email-benchmark-report-2026) | Avg reply 3.43%, top 25% ≥5.5%, top 10% ≥10.7%; 42% of replies from follow-ups; sample undisclosed; vendor | **primary** |
| S7 | Belkins follow-up statistics (2025 data) · [link](https://belkins.io/blog/sales-follow-up-statistics) | 7.53M emails, 112k LinkedIn sequences, 46k calls: reach 18.6% call / 5.04% LinkedIn / 0.45% email; appointments 50% email, 33.6% calling; note vs no note; vendor | **primary** |
| S8 | Belkins cold-calling benchmarks (26 Jun 2026) · [link](https://belkins.io/blog/cold-calling-benchmarks) | 175k+ dials: connect 9.9%, conversation→meeting 4.6%, ~370 dials per meeting; no Middle East data; vendor | **primary** |
| S9 | Cognism/WHAM State of Cold Calling 2025 · [link](https://www.cognism.com/cold-calling-report-2025) | 4.82% conversation→meeting (2024), 2025 "almost half"; 3 calls capture 93% of conversations; vendor | **primary** |
| S10 | Expandi LinkedIn benchmarks (19 May 2026) · [link](https://expandi.io/blog/linkedin-outreach-benchmarks) | 13.2M requests: acceptance 28.5%, message reply 10.4%, note reply 3.0%; vendor | **primary** |
| S11 | LinkedIn Sales Solutions InMail "3×" (2018) | Search results only; internally inconsistent; not used | **secondary** |
| S12 | Gong, executives and cold email (29 Jan 2026) · [link](https://www.gong.io/blog/do-execs-really-reply-to-cold-email-here-s-what-the-data-says) | C-level 30.2% less likely to reply; reused from Copywriter S14; vendor | **primary** |
| S13 | Backlinko × Pitchbox 2019 · [link](https://backlinko.com/email-outreach-study) | Multi-contact +93%, 3-step to several contacts +160%; vendor, SEO outreach | **primary** |
| S14 | Edwards et al. 2023, Cochrane MR000008.pub5 · [doi](https://doi.org/10.1002/14651858.MR000008.pub5) | Telephone reminder OR 1.96; electronic reminders OR 1.60; choice of mode OR 1.76 (abstract via Europe PMC) | **partial** |
| S15 | Multichannel lift claims ("287%", Smartlead 8.7% vs 2.3%, ColdIQ case) | No traceable study; not used | **not verified** |
| S16 | RAIN Group, *Top Performance in Sales Prospecting* | Buyer channel preferences via third-party summaries; not used | **secondary** |
| S17 | DataReportal, Digital 2026: UAE · [link](https://datareportal.com/reports/digital-2026-united-arab-emirates) | 11.3M internet users (99.0%); 23.0M mobile connections; LinkedIn 10.0M registered members (not active users); no WhatsApp figure | **primary** |
| S18 | Khaleej Times on the Zbooni survey (6 Feb 2024) | 1,000 UAE residents: 85% want WhatsApp support; ~two-thirds used WhatsApp to contact businesses vs 48% email (B2C) | **secondary** |
| S19 | UAE WhatsApp penetration claims (85–90%) | Vendor blogs without a traceable source; not used | **not verified** |
| S20 | US ITA, UAE guide: Business Travel (25 Aug 2025) · [trade.gov](https://www.trade.gov/country-commercial-guides/united-arab-emirates-business-travel) | WhatsApp texting permitted, calls restricted; prompt replies; Mon–Fri week | **primary** |
| S21 | Brown, Cai & DasGupta 2001, *Statistical Science* · [doi](https://doi.org/10.1214/ss/1009213286) | Wald unreliable; Wilson/Jeffreys for small n (abstract) | **partial** |
| S22 | Paralax computations (9 Nov 2026) | Wilson intervals at n = 200; ~62 meetings for ±25%; sample sizes per arm; cost per send from S4 and S27 | **primary** |
| S23 | UAE Ministry of Economy on Resolutions 56/57 of 2024 (29 Aug 2024) | 9 am–6 pm; ≤1 a day, ≤2 a week after refusal or no answer; DNCR; company-registered numbers; fines AED 10k–150k. Official summary, not the resolution text | **partial** |
| S24 | Clyde & Co, UAE telemarketing (18 Jul 2024) | Effective 27 Aug 2024; TDRA prior approval; no call after rejection; DNCR fines 50k/75k/150k | **secondary** |
| S25 | Middle East Briefing (9 Sep 2024) | Identify and ask to continue; disclose recording and data source; claim that social-media marketing messages are covered (single source) | **secondary** |
| S26 | Press on the DNCR (Gulf News; Khaleej Times 2026) | TDRA registry; SMS registration; short code conflicting | **secondary** |
| S27 | Unipile API pricing · [link](https://www.unipile.com/pricing-api/) | $55/month for ≤10 accounts; $5.50/account at 11–50; all providers one rate | **primary** |
| S28 | Sales Navigator Core price (third-party guides) | ~$119.99/month monthly; LinkedIn's page not reached | **secondary** |
| S29 | LinkedIn User Agreement (3 Nov 2025) · [link](https://www.linkedin.com/legal/user-agreement) | §8.2 bans bots, automated messaging, scraping, bypassing limits | **primary** |
| S30 | Qualifier KB v1.0 | KPI status from intervals (pass/fail/inconclusive/insufficient) | **primary** |
| S31 | DubiCars prototype results (PROJECT_CONTEXT §1; SOP example) | Dealers' enquiry channel is WhatsApp (115 measured); not a cold reply rate | **primary** |

Verified in v1.0 from primary text: vendor channel benchmarks with their samples (S6–S10); the Ministry's summary of the UAE call rules (S23, partial); Unipile's price; DataReportal's UAE LinkedIn and internet figures.

Still unverified: any cold B2B WhatsApp reply rate; UAE-specific channel data; sales multichannel lift figures; positive-reply and reply-to-meeting rates by channel; the text and B2B scope of Resolution 56/2024; SIM and verification-credit costs.

## Contact Finder (agent 7) · `src/paralax/agents/contact_finder/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3 agent 7 + examples | Verified table, standards (20-name test, capped batches), tools, KPI 80% | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | #13, #14; guardrails 6, 7, 8; §3a paid tools as proposals | **primary** |
| S3 | Owner decisions 2026-11-09 | A5, B1, B2; switches cannot be proposed | **primary** |
| S4 | Internal code + Buyer Mapper rules | `contacts.py`, verifier adapters, `unipile.py`, `normalize_phone`, `ContactPoint` | **primary** |
| S5 | RFC 5321 · [RFC](https://www.rfc-editor.org/rfc/rfc5321.html) | RCPT can accept then bounce; VRFY may be disabled; 4xx vs 5xx; retry ≥ 30 min | **primary** |
| S6 | RFC 6647, greylisting · [RFC](https://www.rfc-editor.org/rfc/rfc6647.html) | Temporary failure; retry window 1 min–24 h | **primary** |
| S7 | NeverBounce docs, verifying an email · [link](https://developers.neverbounce.com/docs/verifying-an-email) | Catchall "unverifiable"; signup-form advice not for outbound | **primary** |
| S8 | NeverBounce API, single check · [link](https://developers.neverbounce.com/reference/single-check) | Five results; role, accept-all, free-host flags | **primary** |
| S9 | NeverBounce guarantee · [link](https://neverbounce.com/help/getting-started/our-guarantee) | 3% bounce refund, valid only, 72 h (snippets; site 403) | **secondary** |
| S10 | HubSpot NeverBounce listing · [link](https://ecosystem.hubspot.com/marketplace/listing/neverbounce) | "$0.01 per email"; 3% refund (vendor claims) | **primary** |
| S11 | ZeroBounce status codes v2 · [link](https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-status-codes) | Statuses and sub-statuses; role addresses do-not-mail; 80% of unknowns bad (vendor claim) | **primary** |
| S12 | ZeroBounce guarantee · [link](https://www.zerobounce.net/docs/email-list-validation/the-zb-guarantee) | 99.6% claim; excludes purchased lists; 72 h | **primary** |
| S13 | ZeroBounce pricing · [link](https://www.zerobounce.net/email-validation-pricing) | $39 / 2,000; ONE $99; unknowns free (volume table unreadable) | **partial** |
| S14 | ZeroBounce catch-all FAQ · [link](https://www.zerobounce.net/docs/frequently-asked-questions/questions-about-our-services/what-are-catch-all-domains) | Many catch-alls now resolved; segment the rest | **primary** |
| S15 | ZeroBounce greylisting · [link](https://www.zerobounce.net/docs/email-list-validation/greylisting-technologies) | Retries after 20 min; unknowns not charged | **primary** |
| S16 | ZeroBounce AI Scoring · [link](https://www.zerobounce.net/docs/ai-scoring-api) | Not a validity check; third-party-use restriction | **primary** |
| S17 | Hunter, accept-all guide (2025) · [link](https://hunter.io/email-verification-guide/accept-all-catch-all) | 38% accept-all; 27% vs 1% bounce in a 100 vs 100 test (vendor data) | **primary** |
| S18 | BounceZero 2026 report · [link](https://bouncezero.io/inbox-infrastructure-report-2026) | 20.0% of 239,431 domains catch-all (vendor data) | **primary** |
| S19 | Mailchimp, role-based addresses · [link](https://mailchimp.com/help/limits-on-role-based-addresses/) | Role addresses linked to bounces and complaints | **primary** |
| S20 | disposable-email-domains (GitHub) · [link](https://github.com/disposable-email-domains/disposable-email-domains) | Blocklist; match parent domains | **primary** |
| S21 | Interseller 2019 via Prospeo · [link](https://prospeo.io/s/email-permutation) | Pattern shares by company size (original not opened) | **secondary** |
| S22 | VCbacked 2026, founder email formats · [link](https://www.vcbacked.co/blog/how-startup-founders-format-email-addresses) | 38,151 founders: first@ 66.2% (vendor data) | **primary** |
| S23 | Google, email sender guidelines · [link](https://support.google.com/a/answer/81126) | Spam rate < 0.3%; no bounce number; don't buy addresses | **primary** |
| S24 | Yahoo Sender Hub best practices · [link](https://senders.yahooinc.com/best-practices/) | Spam rate < 0.3%; remove invalid recipients | **primary** |
| S25 | Amazon SES enforcement FAQ · [link](https://docs.aws.amazon.com/ses/latest/dg/faqs-enforcement.html) | Bounce < 2%; review 5%; pause 10% | **primary** |
| S26 | PDPL English text, unofficial · [link](https://www.privacyguide.in/UAELaw.html) | Arts. 2, 4, 5, 15, 17; biometric-as-sensitive not re-checked | **secondary** |
| S27 | DLA Piper, UAE PDPL · [link](https://www.dlapiperdataprotection.com/countries/uae-general/law.html) | No legitimate interests; Art. 5; Regulations unpublished (Jan 2025) | **primary** |
| S28 | Clyde & Co 2021, PDPL · [link](https://www.clydeco.com/en/insights/2021/11/uae-issues-landmark-personal-data-protection-law) | Consent specific and clear; marketing needs consent + opt-out | **primary** |
| S29 | u.ae, data protection laws · [link](https://u.ae/en/about-the-uae/digital-uae/data/data-protection-laws) | PDPL in force 2 Jan 2022; Data Office future tense | **primary** |
| S30 | Morgan Lewis 2026, AI and Data authority · [link](https://www.morganlewis.com/pubs/2026/06/uae-establishes-federal-authority-for-artificial-intelligence-and-data) | Implementing Regulations still not issued (Jun 2026) | **primary** |
| S31 | DLA Piper, DIFC · [link](https://www.dlapiperdataprotection.com/countries/uae-dubai-difc/law.html) | DP Law 2020; legitimate interests (Art. 10); objection (Art. 34) | **primary** |
| S32 | ADGM DPR 2021 brochure · [PDF](https://assets.adgm.com/download/assets/Overview+of+the+ADGM+Data+Protection+Regulations+2021+Brochure.pdf/b131764858a111efb6605e7c57113ad4) | Separate ADGM regime and Commissioner | **primary** |
| S33 | Unipile users overview · [link](https://developer.unipile.com/docs/users-overview) | Test WhatsApp with GET /users/{id}; no check endpoint | **primary** |
| S34 | Unipile retrieve a profile · [link](https://developer.unipile.com/reference/userscontroller_getprofilebyidentifier.md) | WhatsApp name, photo (temporary), is_business; LinkedIn work_experience.current; notify | **primary** |
| S35 | Unipile list posts · [link](https://developer.unipile.com/reference/userscontroller_listallposts.md) | Dated posts and reposts for the 90-day check | **primary** |
| S36 | Unipile start a chat · [link](https://developer.unipile.com/reference/chatscontroller_startnewchat.md) | Attendee id; 422 error types | **primary** |
| S37 | Unipile provider limits · [link](https://developer.unipile.com/docs/provider-limits-and-restrictions) | ~100 LinkedIn profiles/day; 10–20 s spacing; fresh accounts at risk (vendor advice) | **primary** |
| S38 | Unipile pricing · [link](https://www.unipile.com/pricing/) | €49/$55 for ≤ 10 accounts; per-account tiers | **primary** |
| S39 | Unipile WhatsApp guide · [link](https://developer.unipile.com/docs/whatsapp) | E.164 digits only | **primary** |
| S40 | ITU-T E.164 page · [link](https://www.itu.int/rec/T-REC-E.164/en) | Version in force; 15-digit rule not in page text | **partial** |
| S41 | Wikipedia, E.164 · [link](https://en.wikipedia.org/wiki/E.164) | Max 15 digits; "+" prefix | **secondary** |
| S42 | ITU UAE numbering plan 2006 · [doc](https://www.itu.int/itudoc/itu-t/number/u/are/74497_ww9.doc) | Area codes; 8-digit geographic, 9-digit mobile | **primary** |
| S43 | Wikipedia, UAE telephone numbers · [link](https://en.wikipedia.org/wiki/Telephone_numbers_in_the_United_Arab_Emirates) | Mobile prefixes 050–058; 600; 800; portability | **secondary** |
| S44 | libphonenumber README · [link](https://github.com/google/libphonenumber) | Validation by length and prefix; number types | **primary** |
| S45 | libphonenumber FAQ · [link](https://github.com/google/libphonenumber/blob/master/FAQ.md) | Valid ≠ assigned or reachable | **primary** |
| S46 | WhatsApp Help, businesses · [link](https://faq.whatsapp.com/643460927283235) | Business accounts labelled | **primary** |
| S47 | WhatsApp Help, verified business · [link](https://faq.whatsapp.com/794517045178057) | Verifies the business, not a person's number | **primary** |
| S48 | Sales Navigator glossary · [link](https://www.linkedin.com/help/sales-navigator/answer/a122541) | 90-day job-change and 30-day posting filters | **primary** |
| S49 | LinkedIn Help, active status · [link](https://www.linkedin.com/help/linkedin/answer/a553072) | Last-active only inside Messaging | **primary** |
| S50 | LinkedIn Help, change active status · [link](https://www.linkedin.com/help/linkedin/answer/a553076) | No public last-active field | **primary** |
| S51 | LinkedIn Help, Activity section · [link](https://www.linkedin.com/help/linkedin/answer/a1342513) | Hidden after 360 days inactive | **primary** |
| S52 | LinkedIn User Agreement §8.2 · [link](https://www.linkedin.com/legal/user-agreement) | Automated access and scraping banned | **primary** |
| S53 | Apollo pricing page · [link](https://www.apollo.io/pricing) | Plan names; credits pooled; prices unreadable (JS) | **partial** |
| S54 | Apollo homepage · [link](https://www.apollo.io/) | "240M+ contacts" (vendor claim); no UAE claim | **primary** |
| S55 | Apollo API credits · [link](https://docs.apollo.io/docs/api-pricing) | Email 1 credit; mobile +8 | **primary** |
| S56 | Docket, Apollo pricing (Apr 2026) · [link](https://docket.io/resources/research/apollo-pricing) | $49/$79/$119 annual; overage $0.20 (third party) | **secondary** |
| S57 | SignalHire pricing · [link](https://www.signalhire.com/pricing) | $69/$57; 435 phone credits; credit per person returned (layout ambiguous) | **partial** |
| S58 | ContactOut pricing · [link](https://contactout.com/pricing) | US/UK-exclusion toggle; prices blank | **partial** |
| S59 | ContactOut prices via third parties | $25 / $49 (US/UK excluded) (search results) | **secondary** |
| S60 | ContactOut Terms §10 · [link](https://contactout.com/terms) | "Unlimited" = 2,000 email + 1,000 phone credits/month | **primary** |
| S61 | ContactOut homepage · [link](https://contactout.com/) | "99% confidence"; database figures (vendor claims) | **primary** |
| S62 | Lusha pricing · [link](https://www.lusha.com/pricing/) | Plans and credits; email 1, phone 5 credits | **primary** |
| S63 | Lusha homepage · [link](https://www.lusha.com/) | "98% email accuracy" (vendor claim) | **primary** |
| S64 | Kaspr pricing · [link](https://www.kaspr.io/pricing) | Plans and phone credits; billing labels and export limits conflict | **partial** |
| S65 | Kaspr homepage · [link](https://www.kaspr.io/) | "200m+ profiles"; European focus | **primary** |
| S66 | Clay pricing · [link](https://www.clay.com/pricing) | Launch/Growth prices and credits; page contradicts itself | **partial** |
| S67 | NeverBounce pricing · [link](https://neverbounce.com/pricing) | Page returned 403 | **not verified** |
| S68 | Brown, Cai & DasGupta 2001 (= Qualifier S16) | Wilson interval for small n (inherited, not re-read) | **partial** |

## Person Profiler (agent 8) · `src/paralax/agents/person_profiler/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3, `docs/SOP-V3-snapshot.txt` | §8 job, card fields, acceptance rule, KPI 70%, standards; §7, §9, §10, §11; worked example (33 signers not on LinkedIn) | **primary** |
| S2 | `docs/PROJECT_CONTEXT.md` | #9, #12, #13, #14; guardrails 4, 7, 8, 11, 12; §3a proposals and decision log | **primary** |
| S3 | Owner decisions 2026-11-09 | B1–B4 switches (none covers LinkedIn profile scraping); C guardrails | **primary** |
| S4 | Copywriter KB v1.3 and `information.py` | Hook rules CW-005/029/030/031/032/039/056–058/060; card keys read; `writes` falls back to "casual"; identity < 0.7 escalates | **primary** |
| S5 | Channel Operator playbook v1.1, CO-057 | Sender accounts only for sending; no research scraping | **primary** |
| S6 | Sahni, Wheeler & Chintagunta 2018, *Marketing Science* · [doi](https://doi.org/10.1287/mksc.2017.1066) | Name in subject line: opens 9.05%→10.80%, leads 0.39%→0.51%, unsubscribes 1.2%→1.0%; more processing of the message (abstract) | **partial** |
| S7 | White et al. 2008, *Marketing Letters* · [doi](https://doi.org/10.1007/s11002-007-9027-9) | Reactance when personal detail's fit to the offer is not justified. Index record and search summary only; the Copywriter's S22 (release read) is partial | **secondary** |
| S8 | Kim, Barasz & John 2019, *JCR* · [doi](https://doi.org/10.1093/jcr/ucy039) | Acceptable flows: within-context and stated > outside and inferred; revealing unacceptable flows cut ad effectiveness (abstract) | **partial** |
| S9 | Aguirre et al. 2015, *J. Retailing* · [IDEAS](https://ideas.repec.org/a/eee/jouret/v91y2015i1p34-49.html) | Covert collection raises vulnerability and removes the personalisation benefit; trust cues offset (abstract) | **partial** |
| S10 | Tene & Polonetsky, "A Theory of Creepy", *Yale JLT* | Creepiness as broken context norms (summaries only) | **secondary** |
| S11 | Ireland et al. 2011, *Psych. Science* · [PDF](https://sites.socsci.uci.edu/~lpearl/courses/readings/IrelandEtAl2011_RelationshipPrediction.pdf) | LSM on 9 function-word categories; OR 3.05 (40 speed dates), 76.7% vs 53.5% (86 couples); correlational | **primary** |
| S12 | Ludwig et al. 2013, *J. Marketing* · [doi](https://doi.org/10.1509/jm.11.0560) | Congruence with group's typical style raised conversion (abstract) | **partial** |
| S13 | van Baaren et al. 2003, *JESP* | Verbal mimicry raised tips (search summaries); background only | **secondary** |
| S14 | Hambrick & Fukutomi 1991, *AMR* · [PSU](https://pure.psu.edu/en/publications/the-seasons-of-a-ceos-tenure/) | Five seasons of tenure, distinct attention patterns (abstract) | **partial** |
| S15 | Watkins, *The First 90 Days*, via CIO (2003) · [CIO](https://www.cio.com/article/2439902/) | New leaders break even after just over six months (no sample given) | **secondary** |
| S16 | Vendor claims on new-executive buying (UserGems 70%/100 days; Gartner 93%/99%) | Could not be traced to a readable primary; not used as numbers | **not verified** |
| S17 | Backlinko × Pitchbox 2019 · [link](https://backlinko.com/email-outreach-study) | 12M emails; personalised body +32.7%, subject +30.5%; vendor, correlational | **primary** |
| S18 | US ITA, UAE Commercial Guide: Business Travel (25 Aug 2025) · [trade.gov](https://www.trade.gov/country-commercial-guides/united-arab-emirates-business-travel) | Titles matter; do not ask about a spouse; courtesy; prompt replies; working week | **primary** |
| S19 | u.ae, "Data protection laws" · [u.ae](https://u.ae/en/about-the-uae/digital-uae/data/data-protection-laws) | PDPL in force 2 Jan 2022; consent with exceptions; right to correct, restrict, stop; UAE Data Office. Official summary, not the law text | **partial** |
| S20 | Elhais, PDPL overview (Legal500/Mondaq, 23 Mar 2022) | Article 5 purpose; sensitive data categories; objection to direct marketing incl. profiling | **secondary** |
| S21 | Reina Consulting PDPL brief (Primerus, Mar 2026) + search summaries | Consent exception for data made public; minimisation; executive regulations status conflicting. Secondary for the exceptions, not verified for the regulations; the weaker status is taken | **not verified** |
| S22 | LinkedIn User Agreement (3 Nov 2025) · [link](https://www.linkedin.com/legal/user-agreement) | §1.2 applies to visitors; §8.2 bans scraping, bots, bypassing limits | **primary** |
| S23 | Woodpecker cold email statistics (23 Jun 2026) · [link](https://woodpecker.co/blog/cold-email-statistics/) | Advanced personalisation ~17–18% vs ~7–9% replies; sample undisclosed; not used as a number | **primary** |
| S24 | Edwards et al. 2023, Cochrane MR000008.pub5 · [doi](https://doi.org/10.1002/14651858.MR000008.pub5) | Personalised e-questionnaires OR 1.24; sensitive questions OR 0.94 (abstract via Europe PMC) | **partial** |

Verified in v1.0 from primary text: Ireland et al. LSM figures (full paper); LinkedIn's terms apply to visitors and ban scraping; ITA etiquette points.

Still unverified: the PDPL text and executive regulations; any controlled B2B study of personalisation; new-executive buying statistics; Watkins' break-even sample.

## Channel Operator (agent 10) · `src/paralax/agents/channel_operator/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Google, Email sender guidelines · [link](https://support.google.com/a/answer/81126) | SPF/DKIM/DMARC; spam-rate limits; one-click unsubscribe; 4.7.28 | **primary** |
| S2 | Google, sender guidelines FAQ · [link](https://support.google.com/a/answer/14229414) | Bulk status is permanent; mitigation rules; Nov 2025 enforcement | **primary** |
| S3 | Google, Postmaster Tools · [link](https://support.google.com/a/answer/9981691) | Data missing at low volume; no minimum published | **primary** |
| S4 | Google Workspace sending limits · [link](https://knowledge.workspace.google.com/admin/gmail/gmail-sending-limits-in-google-workspace) | 2,000/day; trial 500; external recipient caps | **primary** |
| S5 | Yahoo Sender Best Practices · [link](https://senders.yahooinc.com/best-practices/) | Auth, complaint rate, unsubscribe within 2 days | **primary** |
| S6 | Yahoo Complaint Feedback Loop · [link](https://senders.yahooinc.com/complaint-feedback-loop/) | ARF reports; suppress complainers | **primary** |
| S7 | Microsoft, Outlook high-volume sender requirements (2025) · [link](https://techcommunity.microsoft.com/blog/microsoftdefenderforoffice365blog/strengthening-email-ecosystem-outlook%E2%80%99s-new-requirements-for-high%E2%80%90volume-senders/4399730) | >5,000/day rules; 550 5.7.515. The post is internally inconsistent, so it stays partial. | **partial** |
| S8 | Microsoft Learn, Exchange Online limits · [link](https://learn.microsoft.com/en-us/office365/servicedescriptions/exchange-online-service-description/exchange-online-limits) | 10,000 recipients/day; 30 msg/min; onmicrosoft.com cap | **primary** |
| S9 | RFC 8058, one-click unsubscribe · [RFC](https://www.rfc-editor.org/rfc/rfc8058) | List-Unsubscribe-Post; DKIM coverage | **primary** |
| S10 | RFC 2369, list headers · [RFC](https://www.rfc-editor.org/rfc/rfc2369) | List-Unsubscribe syntax | **primary** |
| S11 | M3AAWG Sender BCP v3 (2015) · [PDF](https://www.m3aawg.org/sites/default/files/document/M3AAWG_Senders_BCP_Ver3-2015-02.pdf) | Unsubscribe, volume consistency, bounce handling | **primary** |
| S12 | Spamhaus DBL FAQ · [link](https://www.spamhaus.org/faqs/domain-blocklist/) | New domains start with poor reputation; snowshoe; lookups | **primary** |
| S13 | WIPO UDRP guide · [link](https://www.wipo.int/amc/en/domains/guide/) | Confusing-similarity and bad-faith tests | **primary** |
| S14 | GlockApps Inbox Email Tester · [link](https://glockapps.com/inbox-email-tester/) | Seed-list placement method (providers not named) | **partial** |
| S15 | Instantly pricing · [link](https://instantly.ai/pricing) | Plan and account prices (conflicting figures on page) | **partial** |
| S16 | Instantly Help, pre-warmed accounts · [link](https://help.instantly.ai/en/articles/9969215-pre-warmed-accounts) | 5→20–25/day; batches of 5; Instantly keeps the domains | **primary** |
| S17 | Smartlead pricing · [link](https://www.smartlead.ai/pricing) | Plan and mailbox prices (conflicting summary block) | **partial** |
| S18 | Mailforge pricing · [link](https://www.mailforge.ai/pricing) | $3/slot; 30/day advice; 2–3 per domain | **primary** |
| S19 | Infraforge pricing · [link](https://www.infraforge.ai/pricing) | $4/slot; dedicated IP; pre-warmed price missing | **partial** |
| S20 | Salesforge Help, Primeforge pre-warmed · [link](https://help.salesforge.ai/en/articles/10333621-pre-warmed-mailboxes-on-primeforge) | $9/mo; minimums; two-week warm-up for additions | **primary** |
| S21 | Maildoso pricing · [link](https://maildoso.ai/pricing) | Plans; 15 cold emails/mailbox/day (price inconsistencies) | **partial** |
| S22 | Zapmail pricing · [link](https://zapmail.ai/pricing) | Mailbox plans; pre-warmed from $6 (tiers not shown) | **partial** |
| S23 | Google Workspace pricing · [link](https://workspace.google.com/pricing) | INR prices only; UAE/USD not verified | **partial** |
| S24 | Microsoft 365 pricing updates 2026 · [link](https://www.microsoft.com/en-us/licensing/news/2026-m365-packaging-pricing-updates) | Business Basic/Standard prices from 1 Jul 2026 (primary). Exchange Online Plan 1 price is secondary, so the weaker status is taken. | **partial** |
| S25 | WhatsApp Business Messaging Policy · [link](https://whatsappbusiness.com/hi/policy/) | Opt-in; opt-out; limits for blocks and reports; 24 h window | **primary** |
| S26 | WhatsApp Business App Terms · [link](https://www.whatsapp.com/legal/WhatsApp-Terms-for-WhatsApp-Business-App) | No unauthorised automation; termination rules | **primary** |
| S27 | Meta, WhatsApp messaging limits · [link](https://developers.facebook.com/docs/whatsapp/messaging-limits) | Portfolio-level tiers 250 → unlimited | **primary** |
| S28 | Meta, message quality · [link](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages) | 7-day recency-weighted quality signals | **primary** |
| S29 | WhatsApp Help, restricted accounts · [link](https://faq.whatsapp.com/717472490411581/?cms_platform=web) | What a restriction blocks | **primary** |
| S30 | WhatsApp Help, automated or bulk messaging · [link](https://faq.whatsapp.com/5957850900902049) | Bulk messaging violates terms; classifiers; legal action | **primary** |
| S31 | WhatsApp Help, account bans · [link](https://faq.whatsapp.com/465883178708358) | One appeal per number | **primary** |
| S32 | Press: WhatsApp cap on unanswered messages (Oct 2025) · [TechCrunch](https://techcrunch.com/2025/10/17/whatsapp-will-curb-the-number-of-messages-people-and-businesses-can-send-without-a-response) | Monthly cap test; no number (search results only) | **secondary** |
| S33 | Unipile WhatsApp auth docs · [link](https://developer.unipile.com/docs/whatsapp) | QR or pairing-code connection | **primary** |
| S34 | Unipile provider limits · [link](https://developer.unipile.com/docs/provider-limits-and-restrictions) | Vendor advice on WhatsApp, LinkedIn and email limits | **primary** |
| S35 | Unipile LinkedIn auth docs · [link](https://developer.unipile.com/docs/linkedin) | Credentials or cookie; checkpoints solved by the user | **primary** |
| S36 | Unipile invite users docs · [link](https://developer.unipile.com/docs/invite-users) | Invite endpoint and fields | **primary** |
| S37 | LinkedIn User Agreement · [link](https://www.linkedin.com/legal/user-agreement) | No bots or automation; one real account | **primary** |
| S38 | LinkedIn Help, automated activity · [link](https://www.linkedin.com/help/linkedin/answer/a1340567) | Automation tools not allowed; restrictions | **primary** |
| S39 | LinkedIn Help, invitation limit reached · [link](https://www.linkedin.com/help/linkedin/answer/a550555) | No number published; ~1-week restriction; 5 notes/month | **primary** |
| S40 | LinkedIn Help, invitation restriction types · [link](https://www.linkedin.com/help/linkedin/answer/a551012) | Three triggers; withdrawal cooldown | **primary** |
| S41 | LinkedIn Help, personalise invitations · [link](https://www.linkedin.com/help/linkedin/answer/a563153) | 200 characters; 3 notes/month (conflicts with S39) | **primary** |
| S42 | Sales Navigator InMail credits · [link](https://www.linkedin.com/help/sales-navigator/answer/a543695) | 50/month; 150 max; credit-back rules | **primary** |
| S43 | Overloop blog, LinkedIn limits 2026 · [link](https://overloop.com/blog/linkedin-limits) | Community-reported ceilings (third-party) | **secondary** |
| S44 | TDRA spam policy via Al Tamimi (2010) · [Legal500](https://www.legal500.com/intelligence/united-arab-emirates/media-telecoms-it-entertainment/new-electronic-marketing-consent-regime-for-the-uae) | UAE link; consent; opt-in default (law-firm commentary) | **secondary** |
| S45 | TDRA instruments in search summaries · [DataGuidance](https://www.DataGuidance.com/opinion/uae-overview-direct-marketing-requirements) | Names and dates of TDRA policies (search results only) | **secondary** |
| S46 | UAE VoIP restriction · [Khaleej Times 2017](https://www.khaleejtimes.com/uae/whatsapp-voice-video-calls-in-uae-tra-issues-statement) | 2017 statement read; the 2026 position comes only from secondary sources, so the weaker status is taken | **secondary** |
| S47 | Paralax internal: SOP agent 10, PROJECT_CONTEXT, week-1 spec | Channel playbooks, guardrails, gates, UAE pack | **primary** |
| S48 | Copywriter knowledge base v1.0 (internal) | CW rules the operators enforce at send time | **primary** |

## Conversation Manager (agent 11) · `src/paralax/agents/conversation_manager/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3, agent 11 (internal) | Job, reply table, KPI, nudges 2/5/10, Cold/Warm/Lost/DNC table, booking, standards | **primary** |
| S2 | PROJECT_CONTEXT (internal) | Decisions #9, #12; guardrails 4, 6, 7, 9, 10, 11; §3a; lead states; DubiCars lessons | **primary** |
| S3 | Owner decisions 9 Nov 2026 (internal) | A2 hours, A3 HBR ban, B switches (B4 Arabic), C guardrails, D2, D3, G4 | **primary** |
| S4 | Revised build plan 10 Nov 2026 (internal) | Day-4 scope, fixed rules (never negotiate/pay/book/visit; truthful "automated"), booking handover | **primary** |
| S5 | Internal code: `optout.py`, `inbound.py`, `gates/dnc.py`, `lead_states.py`, `suppression.py`, `account_health.py`, `compliance/uae.py` | Detector rules (run on every test phrase), company lock, signals, cap of 2 | **primary** |
| S6 | Sibling knowledge bases (Copywriter, Channel Operator, Contact Finder; internal) | CW, CO and CF rules this agent relies on | **primary** |
| S7 | RFC 3834, automatic responses · [RFC](https://www.rfc-editor.org/rfc/rfc3834.html) | `Auto-Submitted` marker; never answer auto-replies; "Auto:" is a hint | **primary** |
| S8 | WhatsApp Business Messaging Policy (23 Sep 2026) · [link](https://whatsappbusiness.com/hi/policy/) | Honour stop requests on or off WhatsApp; automation in 24 h window; human escalation path; blocks/reports | **primary** |
| S9 | Meta, WhatsApp pricing: customer service window · [link](https://developers.facebook.com/docs/whatsapp/pricing) | 24-hour window opens on user message; templates outside | **primary** |
| S10 | Google, Email sender guidelines · [link](https://support.google.com/a/answer/81126) | One-click unsubscribe; 0.1% / 0.3% spam rate; no day count | **primary** |
| S11 | Yahoo, Sender Best Practices · [link](https://senders.yahooinc.com/best-practices/) | Honour unsubscribes within 2 days; spam rate < 0.3% | **primary** |
| S12 | DLA Piper, UAE PDPL page (27 Jan 2025) · [link](https://www.dlapiperdataprotection.com/countries/uae-general/law.html) | Art. 17 objection to direct marketing; Art. 15 erasure; TDRA, TMTM, CR 56/2024 mentions. Labelled secondary here (law firm summary). | **secondary** |
| S13 | Rouse via Legal 500, CR 56/2024 (23 Jul 2024) · [link](https://www.legal500.com/intelligence/united-arab-emirates/media-telecoms-it-entertainment/new-telemarketing-regulations-introduced-in-uae) | Social-app marketing covered; consent; 09:00–18:00; TDRA do-not-call register | **secondary** |
| S14 | Lead Response Management study page · [link](http://www.leadresponsemanagement.org/lrm_study) | 15,000+ leads; 21-fold drop 5→30 min; page self-contradictory; no figure used | **partial** |
| S15 | Oldroyd et al., HBR 2011 · [link](https://hbr.org/2011/03/the-short-life-of-online-sales-leads) | Teaser only; figures banned from messages (A3) | **partial** |
| S16 | Huthwaite, "The Science behind SPIN Selling" (2025) · [PDF](https://www.huthwaiteinternational.com/hubfs/Whitepapers%20-%202025/Whitepaper%20PDFs/The%20Science%20behind%20SPIN%20Selling.pdf) | Features create objections; benefits tied to explicit needs; closing techniques hurt | **primary** |
| S17 | Voss (2019), "Labels vs. Questions" · [link](https://www.blackswanltd.com/the-edge/labels-vs.-questions-the-key-to-unlocking-the-floodgates-of-truth-talk) | Label first, then calibrated question; tentative phrasing | **primary** |
| S18 | Voss (2019), "How Expert Negotiators Use 'No' to Close" · [link](https://www.blackswanltd.com/newsletter/how-expert-negotiators-use-no-to-close) | No-oriented questions | **primary** |
| S19 | Voss (2025), "Have You Given Up On ___?" · [link](https://www.blackswanltd.com/newsletter/the-magic-label-have-you-given-up-on-_____) | For silence; loss framing (tested variant only) | **primary** |
| S20 | Keenan's firm, "Gap Selling Method" · [link](https://salesgrowth.com/gap-selling-method/) | Current/future state; value in the gap; feature dumps build no value | **primary** |
| S21 | Gong (Orlob), objection handling (2018, mod. 2026) · [link](https://www.gong.io/blog/objection-handling-techniques) | Pause; questions not monologues; vendor data, dataset per claim unclear | **partial** |
| S22 | EU AI Act Art. 50, EUR-Lex · [link](https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng) | Inform people they interact with AI, at the latest at first interaction | **primary** |
| S23 | artificialintelligenceact.eu, Art. 50 · [link](https://artificialintelligenceact.eu/article/50/) | Applies from 2 Aug 2026 (unofficial reproduction) | **secondary** |
| S24 | California B&P §17941 via california.public.law · [link](https://california.public.law/codes/business_and_professions_code_section_17941) | No misleading bots in sales; disclosure safe harbour (official site 403) | **secondary** |
| S25 | Joshi et al. (2016), sarcasm survey · [arXiv](https://arxiv.org/abs/1602.03426) | Sarcasm hard; needs context (abstract) | **partial** |
| S26 | Abu Farha & Magdy (2020), ArSarcasm · [ACL](https://aclanthology.org/2020.osact-1.5) | Arabic sarcasm F1 0.46; annotator bias (abstract) | **partial** |
| S27 | Third-party guides to WhatsApp Business greeting/away messages | Greeting, away, quick replies (no official page read) | **secondary** |
| S28 | TDRA Unsolicited Electronic Communications policy (official text) | Cited via S12 only; not opened | **not verified** |

## Analyst (agent 12) · `src/paralax/agents/analyst/playbook/SOURCES.md` (v1.0)

| # | Source (short citation + link) | What was taken from it | Status |
|---|---|---|---|
| S1 | Paralax SOP V3, agent 12 and scoreboard (internal) | Job, acceptance rule (every number traceable), KPIs and targets of all 12 agents, dashboard groups, ≥30 sends per version, one variable | **primary** |
| S2 | PROJECT_CONTEXT (internal) | Decisions #7, #9, #12 (results, not calendar); guardrail 5; §3a decision log, proposals, decision-quality KPIs; §5 events; §9.4 feedback loop | **primary** |
| S3 | Owner decisions 9 Nov 2026 (internal) | F1 (A/B of own figure in message 1 via Gate 4 once live data exist); B switches; C guardrails | **primary** |
| S4 | Build plans, 7-day and revised 10 Nov (internal) | Day-6 Analyst scope; research topics; experiment framework depth deferred | **primary** |
| S5 | Internal code and schema: events, decision_log, decisions, policies, handover_checks, kpi_definitions/snapshots, playbook_versions, `services/decisions.py` | Event types recorded; missing ones (attended, proposal sent, deal won, seed tests); locked keys | **primary** |
| S6 | Sibling knowledge bases: Channel Strategist, Qualifier, Conversation Manager, Channel Operator, Copywriter and others (internal) | CS-028–CS-035, QL-033/034, CM-007/047, CO-005/030/031/032, CW-011/012, each agent's KPI rule | **primary** |
| S7 | Paralax computations (10 Nov 2026), reproducible | Wilson, Garwood, Newcombe, Fisher, sample sizes, power, peeking inflation, O'Brien–Fleming boundaries, false positive risk, exaggeration ratios | **primary** |
| S8 | Wilson 1927, *JASA* · [doi](https://doi.org/10.1080/01621459.1927.10502953) | Origin of the score interval (Crossref record only) | **not verified** |
| S9 | Brown, Cai & DasGupta 2001, *Stat. Sci.* · [doi](https://doi.org/10.1214/ss/1009213286) | Wald erratic; Wilson or Jeffreys for small n (abstract) | **partial** |
| S10 | Newcombe 1998, single proportion, *Stat. Med.* | Score and tail-area intervals recommended (abstract) | **partial** |
| S11 | Newcombe 1998, difference of proportions, *Stat. Med.* | Wilson-based hybrid interval performs well at any n (abstract) | **partial** |
| S12 | Garwood 1936, *Biometrika* · [doi](https://doi.org/10.1093/biomet/28.3-4.437) | Origin of the exact Poisson interval (Crossref record only) | **not verified** |
| S13 | R `poisson.test` documentation · [link](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/poisson.test.html) | Two rates compared by conditioning on the total (binomial) | **primary** |
| S14 | Gelman & Carlin 2014, Type S and M errors · [author PDF](https://sites.stat.columbia.edu/gelman/research/published/PPS551642_REV2.pdf) | Low power exaggerates effects and flips signs; design calculations before and after | **primary** |
| S15 | Button et al. 2013, power failure, *Nat. Rev. Neurosci.* | Low power: fewer true findings, inflated effects (abstract) | **partial** |
| S16 | Ioannidis 2005, *PLoS Med.* | Smaller studies, more flexibility, more tests make findings less likely true (abstract) | **partial** |
| S17 | Kohavi, Deng & Vermeer 2022, A/B Testing Intuition Busters, KDD · [authors' PDF](https://airbnb.tech/wp-content/uploads/sites/19/2025/10/ABTestingIntuitionBusters.pdf) | False positive risk by success rate (5.9%–22%); Twyman's law; winner's curse; peeking | **primary** |
| S18 | Kohavi, Tang & Xu 2020, *Trustworthy Online Controlled Experiments* · [doi](https://doi.org/10.1017/9781108653985) | Publisher description only; Twyman's law via S17 | **partial** |
| S19 | Miller 2010, "How Not To Run an A/B Test" · [link](https://www.evanmiller.org/how-not-to-run-an-ab-test.html) | Peeking inflates false positives (26.1% example); fix n in advance | **primary** |
| S20 | Johari, Pekelis & Walsh, always valid inference · [arXiv](https://arxiv.org/abs/1512.04922) | Valid p-values and intervals under continuous monitoring (abstract) | **partial** |
| S21 | O'Brien & Fleming 1979, *Biometrics* | Pre-planned repeated tests keep size and power (abstract) | **partial** |
| S22 | Pocock 1977, *Biometrika* | Group-sequential design (Crossref record only) | **not verified** |
| S23 | Lan & DeMets 1983, *Biometrika* | Alpha spending (Crossref record only) | **not verified** |
| S24 | Armitage, McPherson & Rowe 1969, *JRSS A* | Repeated tests inflate errors (Crossref record only) | **not verified** |
| S25 | Wald 1945, *Ann. Math. Stat.* | Sequential probability ratio test (named only) | **not verified** |
| S26 | Simmons, Nelson & Simonsohn 2011, *Psych. Sci.* | Undisclosed flexibility makes anything significant (abstract) | **partial** |
| S27 | Nosek et al. 2018, preregistration, *PNAS* | A plan fixed before outcomes separates prediction from postdiction (abstract) | **partial** |
| S28 | Benjamini & Hochberg 1995, *JRSS B* | False discovery rate control (summary) | **partial** |
| S29 | Bickel, Hammel & O'Connell 1975, *Science* | Pooled vs department-level reversal, i.e. Simpson (abstract) | **partial** |
| S30 | Barnett, van der Pols & Dobson 2005, *IJE* | Regression to the mean, strongest after selecting extremes (abstract) | **partial** |
| S31 | Baron & Hershey 1988, outcome bias, *JPSP* · [PDF](https://bear.warrington.ufl.edu/brenner/mar7588/Papers/baron-hershey-jpsp1988.pdf) | Same decision rated better when the outcome is good (5 studies) | **primary** |
| S32 | Aiyer et al. 2023, replication, *IRSP* · [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC12372742/) | Preregistered, 692 people: outcome bias replicated | **primary** |
| S33 | Campbell 1979, "Campbell's law" | Indicators used for decisions get corrupted (via Wikipedia and commentary) | **secondary** |
| S34 | Apple, Mail Privacy Protection · [link](https://www.apple.com/au/legal/privacy/data/en/mail-privacy-protection/) | Remote content loaded in the background regardless of engagement, so opens are unreliable | **primary** |
| S35 | Google Analytics Help, attribution · [link](https://support.google.com/analytics/answer/10596866) | Credit depends on the attribution model chosen | **primary** |

---

## How this file is maintained

- **Every new knowledge base, and every change to any `playbook/SOURCES.md`, must update this file in the same change.** That means a source added, removed or re-statused, or a new agent. Update the agent's table, the totals, and the "Last updated" date at the top.
- Map each agent's own status wording with the four-level scale above. When unsure, take the weaker status, and say so in the row when it differs from the agent's label.
- Never renumber an agent's sources. New sources take the next free number in that agent's file.
- Keep quotes from any source under about 15 words; paraphrase everything else.
- The key-book table above must change whenever a book's own text is read, or when a new author publication is added.

Last updated: **10 Nov 2026**.
