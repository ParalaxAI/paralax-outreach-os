# Proxy Researcher · Sources

All sources accessed **8 Nov 2026** unless stated. Quotes are kept under ~15 words; everything else is paraphrase.

**Verification status key**
- **Primary-verified**: the number or rule was read in the primary document itself (text extracted from the PDF or page).
- **Abstract-verified**: read in the official abstract or the publisher/indexer record; the full text was not read.
- **Secondary-verified**: the primary is paywalled or unreachable; the figure matches in two or more independent secondary sources. Do not quote it outside Paralax without the caveat.
- **Secondary-only**: one secondary source. Use for internal defaults only; never in a prospect-facing report.
- **Internal**: Paralax's own documents or code.
- **Not verifiable**: the source exists but its content is gated.

---

## Internal

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026).** `docs/SOP-V3-snapshot.txt`, sections "4 Proxy Researcher", "5 Report Builder", "9 Copywriter", "EX Worked example".
- Taken: the job, what it receives, the handover, the acceptance rule for Agent 5 (every P1/P2 company has at least one measured result with evidence, run the same way as its peers), the KPI (100% of P1/P2 before outreach), the four steps (define the moment, write 2–4 archetypes, run one script with the same hours and channel, record what happened), the standards (behave as a real customer; never a named real person; no more time than a genuine enquiry; only observed facts go forward), the tools, and the DubiCars example (115 dealers, median first human reply 126 minutes, 58% ≥1 hour, 30% ≥8 hours, 3 could not handle an Arabic-speaking buyer).
- Status: Internal.

**[S2] Project context.** `docs/PROJECT_CONTEXT.md`: §1 (DubiCars results), §2 decision #9 (defaults vs approval), #11 (proxy research is more than mystery shopping; a new method needs a decision proposal), §3 guardrails 4, 8, 9 and 11, §3a (decision proposals), §10 (lessons: working-hours latency, human vs bot misclassification, the stop rule, time zones, the story snapshot, never deleting history).
- Status: Internal.

**[S3] Week-1 design spec.** `docs/specs/2026-11-08-week1-design.md`, §2 invariants (UTC in DB, shown in the campaign time zone), §4 Gate 3 (evidence), §6 (day 2: reviews scraper plus website and booking checks; day 6: WhatsApp mystery shop).
- Status: Internal.

**[S4] DubiCars analyser code.** `Desktop/ScraperForClients/dubicars/analysis.py` (read-only).
- Taken: the working clock used for the 126-minute figure (09:00–21:00 Dubai time, every day); message kinds (platform template, auto-reply, media, person); the auto-reply patterns in English and Arabic; the human-vs-bot decision order, including the rule that short replies are human and the tie-break towards "Human"; minute precision of WhatsApp Web timestamps ("within a minute").
- Status: Internal (code read 8 Nov 2026).

## Speed-to-lead

**[S5] Oldroyd, J. B., McElheran, K., & Elkington, D. (2011). "The Short Life of Online Sales Leads." *Harvard Business Review*, 89(3), March 2011.** https://hbr.org/2011/03/the-short-life-of-online-sales-leads · BYU record: https://scholarsarchive.byu.edu/facpub/9711
- Taken: an audit of 2,241 US companies, each sent a test web lead. 37% responded within an hour, 24% took more than 24 hours, and 23% never responded. The average first response among those replying within 30 days was 42 hours. A companion analysis of 1.25 million leads at 29 B2C and 13 B2B companies found that firms contacting a lead within an hour were nearly 7× as likely to qualify it as firms waiting one more hour, and over 60× as likely as firms waiting 24 hours or longer.
- Corroborated in: SmartCompany (4 Jul 2011) https://www.smartcompany.com.au/marketing/20110704-are-you-letting-online-leads-go-cold/ and HackerNoon (9 Oct 2018) https://hackernoon.com/responding-to-leads-are-you-moving-fast-enough-2facfa8b75f3
- Status: **Secondary-verified**. The HBR page is paywalled; only the abstract and authors were read on hbr.org.
- Context: US web-form leads, 2010-era. These are not WhatsApp or UAE numbers.

**[S6] InsideSales.com / MIT Lead Response Management Study, summary (Elkington & Oldroyd, presented at MarketingSherpa B2B Demand Generation Summit, 16 Oct 2007).** PDF copy: https://www.mortech.com/hs-fs/hub/25649/file-13535879-pdf/docs/mit_study.pdf (snapshot of leadresponsemanagement.com/mit_study.html, 17 Jul 2008).
- Taken: 3 years of data, six companies, more than 15,000 web leads and more than 100,000 call attempts. Odds of *contacting* a lead called within 5 minutes vs 30 minutes: 100× lower at 30. Odds of *qualifying* it: 21× lower. Contact odds fall more than 10× within the first hour, and qualify odds fall more than 6×. The study did not measure close rates.
- Status: **Primary-verified** (text extracted from the PDF). Caveat: this is a vendor-run study, presented at a summit rather than peer-reviewed. Outbound phone calls to web leads, so it measures a different channel from ours.

**[S7] Drift lead-response test (Gerhardt, 2017): forms submitted to 433 B2B companies.** Medium post https://medium.com/marketing-102/we-tested-the-response-times-of-433-sales-teams-here-are-the-results-ef2fd005072e (HTTP 403 on fetch).
- Taken (from search summaries): about 7% responded within 5 minutes; all of the 10 fastest had live chat; about 14% of the sample used live chat.
- Status: **Secondary-only**. Use only as a design hint (live chat as a website check), never as a quoted figure.

## Mystery-shopping methodology and ethics

**[S8] ESOMAR World Research Codes & Guidelines: *Mystery Shopping Studies* (last revised 2005).** https://ana.esomar.org/documents/mystery-shopping-studies (PDF renderer: https://ana.esomar.org/api/public/document/file_renderer/6672)
- Taken:
  - **Definition.** Shoppers are briefed to act as prospective customers, do pre-set tasks and report in a comparable, consistent way.
  - **Techniques.** Visits, calls, mail, e-mail and website visits.
  - **Data subjects.** They are normally unaware they are being studied.
  - **Banned uses.** Studies must not be used to create apparent demand, and findings must not be used to discipline or disadvantage individuals.
  - **Competitors and other organisations.** Time and other demands must be reasonable and kept to a minimum. Time spent should be no more than a normal customer enquiry would take. Follow-up work should be minimal. Any booking or reservation must be cancelled as quickly as possible. Recordings may go to third parties only with the data subjects' consent.
  - **Research vs project.** If the data are used for purposes beyond research, for example approaching the people studied, the study is a "mystery shopping *project*". It must not be described as mystery shopping *research*.
- Status: **Primary-verified** (full text extracted).

**[S9] Market Research Society (UK). *MRS Guidelines for Mystery Shopping Research* (October 2011; PDF dated 14 Jan 2013).** https://www.mrs.org.uk/pdf/2013-01-14%20Mystery%20Shopping%20Research%20Guidelines.pdf
- Taken:
  - **Scenario design.** Make it realistic and simple, but not over-rehearsed. Brief the shopper on follow-up questions. Shoppers should fit the customer profile.
  - **Timing.** Visits and calls should be at the same time when the method needs it, for example for benchmarking, because time of day, week or season affects service.
  - **Questionnaires.** Make them objective and mostly factual: record what happened, not feelings.
  - **Rule B44 (competitor organisations).** Do not reveal employees' identities, and do not record them by audio, photographic or video equipment.
  - **Guidance for competitors.** Keep time as short as a normal enquiry. Do not target individuals or disrupt business. Report data at aggregated level. Keep the company's paperwork minimal. Do not require a follow-up call unless it is normal.
- Status: **Primary-verified** (full text extracted).

**[S10] MSPA Americas: Code of Ethics and Professional Standards.** https://www.mspa-americas.org/code-of-ethics/
- Taken: the public page says members are bound by codes of professional standards and ethical conduct, and independent contractors must act professionally and ethically. The detailed code is behind a member login.
- Status: **Not verifiable** (gated). No rule in the playbook rests on MSPA alone.

**[S11] Wilson, A. M. (1998). "The role of mystery shopping in the measurement of service performance." *Managing Service Quality*, 8(6), 414–420.** https://strathprints.strath.ac.uk/45596/ · doi:10.1108/09604529810235123
- Taken: mystery shopping is participant observation of how a service is delivered, used to measure against pre-set standards. The paper studies the procedures firms use to keep it objective and reliable.
- Status: Abstract-verified.

**[S12] Finn, A., & Kayandé, U. (1999). "Unmasking a phantom: a psychometric assessment of mystery shopping." *Journal of Retailing*, 75(2).**
- Taken: generalizability theory applied to mystery-shopping data and compared with customer-survey data. Outlet-level scores need multiple visits to be dependable. The specific visit counts were not read.
- Status: Abstract-verified (via search index); page range and coefficients **not verified**.

**[S13] Blessing, G., & Natter, M. (2019). "Do Mystery Shoppers Really Predict Customer Satisfaction and Sales Performance?" *Journal of Retailing*, 95(3), 47–62.** https://ideas.repec.org/a/eee/jouret/v95y2019i3p47-62.html · doi:10.1016/j.jretai.2019.04.001
- Taken: in three service retail chains, mystery-shopper assessments showed no substantial correlation with customer satisfaction or sales. Shoppers' *subjective* ratings are weak proxies for real customers.
- Status: Abstract-verified.
- Use: this is why we record **objective, timestamped events** (reply time, answered or not, language handled), not shopper opinions.

**[S14] Duurland, M. (2017). *The reliability of mystery shopping reports*. Master's thesis, University of Twente.** https://essay.utwente.nl/71703
- Taken (search summary): 94 shoppers visited one service desk, and the author concluded that at least nine visits per outlet are needed for accurate scores.
- Status: **Secondary-only** (the record page returned no text). Used only to justify saying "one enquiry" honestly, never as a quoted figure.

## Online reviews

**[S15] Proserpio, D., & Zervas, G. (2017). "Online Reputation Management: Estimating the Impact of Management Responses on Consumer Reviews." *Marketing Science*, 36(5), 645–665.** doi:10.1287/mksc.2017.1043 · https://open.bu.edu/handle/2144/40312
- Taken: hotels that start responding see about a 0.12-star rise in ratings and about 12% more reviews. Hotels respond on TripAdvisor but rarely on Expedia, which gives a natural comparison. After responding starts, negative reviews are fewer but longer.
- Status: Abstract-verified (abstract plus press release).
- Context: hotels, 2010s.

**[S16] Chevalier, J. A., Dover, Y., & Mayzlin, D. (2018). "Channels of Impact: User Reviews When Quality Is Dynamic and Managers Respond." *Marketing Science*, 37(5), 688–709.** https://www.nber.org/papers/w23299 · https://econpapers.repec.org/RePEc:inm:ormksc:v:37:y:2018:i:5:p:688-709
- Taken: managers' responses *stimulate* reviewing, and negative reviewing in particular (hotels on TripAdvisor, Expedia and Hotels.com).
- Status: Abstract-verified.
- Use: the evidence on the effect of responding is mixed, so we never promise a rating gain.

**[S17] Wang, Y., & Chaudhry, A. (2018). "When and How Managers' Responses to Online Reviews Affect Subsequent Reviews." *Journal of Marketing Research*, 55(2), 163–177.** https://econbiz.de/Record/when-and-how-managers-responses-to-online-reviews-affect-subsequent-reviews-wang-yang/10011844978
- Taken:
  - Responses to *negative* reviews improve later opinion when they are visible.
  - Responses to *positive* reviews have the opposite effect.
  - Tailoring amplifies both effects.
- Status: Abstract-verified.

**[S18] Luca, M., & Zervas, G. (2016). "Fake It Till You Make It: Reputation, Competition, and Yelp Review Fraud." *Management Science*, 62(12), 3412–3427.** doi:10.1287/mnsc.2015.2304 · https://dash.harvard.edu/handle/1/22836596
- Taken: about 16% of Boston restaurant reviews on Yelp were filtered as suspicious. Filtered reviews are more extreme, more likely from new or one-review accounts, and more common when a business's reputation is weak or recent. Competition raises unfavourable fake reviews.
- Status: Abstract-verified. The 16% is a filter rate, not a measured fraud rate.

**[S19] US Federal Trade Commission. Trade Regulation Rule on the Use of Consumer Reviews and Testimonials, 16 CFR Part 465.** Published 22 Aug 2024 (89 FR 68034), effective 21 Oct 2024. https://open-gov.usebase.io/federal-register/2024-18519
- Taken: the categories of review abuse:
  - fake or AI-generated reviews
  - undisclosed insider reviews
  - paying for reviews
  - suppressing reviews by threats
  - fake social-media indicators
- Status: Secondary-verified (Federal Register summary plus law-firm briefs). This is US law, used only as a taxonomy of fraud signals, not as UAE law.

**[S20] BrightLocal, *Local Consumer Review Survey 2026* (published 11 Feb 2026).** https://www.brightlocal.com/research/local-consumer-review-survey/ · summary: https://www.pinmeto.com/news/brightlocal-local-consumer-review-survey-2026/
- Taken: n = 1,002 US adults, February 2026.
  - 74% look for reviews from the last three months, and 32% from the last two weeks.
  - 80% are more likely to use a business that replies to all its reviews, but 50% are put off by generic or templated replies.
  - 31% will only use businesses rated 4.5 stars or more.
- Status: **Secondary-only** for the numbers (BrightLocal's page renders by script; the figures were read in the PinMeTo summary). US consumers, self-reported. Used only to set the review window, never quoted to prospects.

**[S21] Pontiki, M., Galanis, D., Pavlopoulos, J., Papageorgiou, H., Androutsopoulos, I., & Manandhar, S. (2014). "SemEval-2014 Task 4: Aspect Based Sentiment Analysis." *Proceedings of SemEval 2014*, 27–35.** https://aclanthology.org/S14-2004/
- Taken: aspect-based sentiment means finding the aspects of an entity (e.g. service, price, food) and the polarity toward each. Category detection uses a *predefined* category set. Polarity labels are positive, negative, neutral and conflict.
- Status: Abstract-verified.

**[S22] Tirunillai, S., & Tellis, G. J. (2014). "Mining Marketing Meaning from Online Chatter." *Journal of Marketing Research*, 51(4), 463–479.** doi:10.1509/jmr.12.0106
- Taken: a few latent quality dimensions, extracted from review text, capture quality with good face and external validity. Their importance shifts over time, so read themes inside a time window.
- Status: Abstract-verified.

**[S23] Apify, *Google Maps Reviews Scraper* (compass/google-maps-reviews-scraper) README.** https://apify.com/compass/google-maps-reviews-scraper
- Taken: the review fields:
  - `reviewId`, `text`, `textTranslated`, `originalLanguage`
  - `stars`, `publishedAtDate`
  - `responseFromOwnerText`, `responseFromOwnerDate` (null when there is no reply)
  - `reviewerNumberOfReviews`, `isLocalGuide`
  - place `totalScore` and `reviewsCount`
  The date filter needs the "Newest" sort, and dates are read as UTC.
- Status: Primary-verified (README).

**[S24] Outscraper Python SDK examples (PyPI).** https://pypi.org/project/outscraper/
- Taken: the fields `review_rating`, `review_datetime_utc`, `owner_answer`, `owner_answer_timestamp`, `owner_answer_timestamp_datetime_utc`.
- Status: Secondary-only (example payloads; confirm against the current API docs when building the adapter).

## Website, WhatsApp, booking

**[S25] WhatsApp Help Center, "How to use click to chat."** https://faq.whatsapp.com/5913398998672934
- Taken: the link format is `https://wa.me/<number>` in full international format, with no `+`, zeros, brackets or dashes. `?text=` pre-fills the draft but does not send it. There is a "Chat on WhatsApp" button under brand guidelines.
- Status: Primary-verified.

**[S26] WhatsApp Business app: greeting, away and quick-reply messages.** Third-party guides (e.g. https://learn.rasayel.io/en/books/whatsapp/whatsapp-business-app/greeting-and-away-messages).
- Taken:
  - The **greeting** message goes on first contact and again after about 14 days without contact.
  - The **away** message runs on a schedule, for example outside hours.
  - **Quick replies** are saved texts that a *human* inserts with "/".
- Status: Secondary-only (the official FAQ was not reached). Use: an instant message on first contact is likely a greeting or away auto-reply, and a fast long reply may be a human quick reply.

**[S27] Palin, K., Feit, A. M., Kim, S., Kristensson, P. O., & Oulasvirta, A. (2019). "How do People Type on Mobile Devices? Observations from a Study with 37,000 Volunteers." *MobileHCI 2019*.** https://userinterfaces.aalto.fi/typing37k
- Taken: 37,370 volunteers; mean mobile typing speed 36.2 words per minute; 2.3% uncorrected errors.
- Status: Abstract-verified.
- Use: a typing-feasibility feature in the human/bot rules.

**[S28] Luo, X., Tong, S., Fang, Z., & Qu, Z. (2019). "Frontiers: Machines vs. Humans: The Impact of AI Chatbot Disclosure on Customer Purchases." *Marketing Science*, 38(6), 937–947.** doi:10.1287/mksc.2019.1192
- Taken: in a field experiment with more than 6,200 customers, disclosing a chatbot before the conversation cut purchase rates by more than 79.7%. Undisclosed bots matched proficient humans.
- Status: Abstract-verified.
- Use: once we disclose, the counterpart's behaviour changes, so we stop measuring after disclosure.

**[S29] EU AI Act, Regulation (EU) 2024/1689, Article 50.**
- Taken: people interacting with an AI system must be told so, at the latest at the first interaction (provider and deployer duties, applying from 2 Aug 2026).
- Status: Secondary-only (law-firm and vendor summaries). Not UAE law. It supports guardrail 9 (answer truthfully).

## UAE working time and law

**[S30] UAE Government portal (u.ae), "Working hours in the public sector"** (page last updated 12 Aug 2026). https://u.ae/en/information-and-services/jobs/Sector-of-employment/working-in-uae-government-sector/working-hours-in-the-public-sector
- Taken:
  - **Federal government**, from 1 Jan 2022: Mon–Thu 07:30–15:30, Fri 07:30–12:00. The weekend is Saturday and Sunday.
  - **Abu Dhabi, Dubai, Ajman, UAQ, RAK, Fujairah**: a similar 4.5-day system.
  - **Sharjah government**: Mon–Thu 07:30–15:30, with a Fri–Sun weekend.
  - The page makes **no statement on private-sector hours**.
- Status: Primary-verified.

**[S31] Private-sector adoption of the new week.** Ius Laboris / Mondaq (Jan 2022) https://iuslaboris.com/insights/a-new-working-week-in-the-uae-from-1-january-2022/ · Mercer survey as reported by The National (Dec 2021).
- Taken: the private sector was not mandated to switch. Most employers moved to Monday–Friday, but schedules vary by employer.
- Status: Secondary-verified.

**[S32] Friday prayer time.** Gulf Today, 1 Jan 2026 https://www.gulftoday.ae/news/2026/01/01/worshippers-urged-to-adhere-to-the-new-friday-prayers-time · The National, 7 Dec 2021 https://www.thenationalnews.com/uae/2021/12/07/uae-weekend-change-moves-friday-prayers-permanently-to-115pm
- Taken: from 1 Jan 2022, Friday sermon and prayer were held after 13:15 in all emirates except Sharjah (12:30 at the time). From **2 Jan 2026** the General Authority of Islamic Affairs, Endowments and Zakat moved them to **12:45** at all UAE mosques. Sharjah's current status was not stated.
- Status: Secondary-verified (two national newspapers).

**[S33] MOHRE: private-sector working hours.** MOHRE consultation page https://mohre.gov.ae/en/eparticipate/consultations.aspx?cid=3274 · MOHRE news (4 Mar 2024) https://mohre.gov.ae/en/media-center/news/4/3/2024/mohre-reduction-of-2-working-hours-during-ramadan-for-private-sector-employees
- Taken: Federal Decree-Law 33/2021, Art. 17, caps private-sector work at 8 hours a day and 48 a week. During Ramadan, normal hours are cut by 2 hours a day.
- Status: Secondary-verified (MOHRE pages via search, not fetched in full).

**[S34] UAE Federal Decree-Law 34/2021 (cybercrime), Art. 44: privacy.** Summaries: https://thelawreporters.com/understanding-privacy-laws-and-technology-misuse-in-the-uae-a-focus-on-federal-decree-law-no-34-of-2021 · https://focus.hidubai.com/public-prosecution-explains-penalties-for-privacy-infringement-on-internet/
- Taken: recording or broadcasting conversations, calls, audio or video, or taking photos of others without consent, through IT means, is a privacy offence. Sources disagree on the penalty range and on exceptions.
- Status: Secondary-only. **Needs UAE legal review** before any call-based method.

## Other evidence types

**[S35] Hershbein, B., & Kahn, L. B. (2018). "Do Recessions Accelerate Routine-Biased Technological Change? Evidence from Vacancy Postings." *American Economic Review*, 108(7), 1737–1772.** doi:10.1257/aer.20161570
- Taken: online vacancy postings (Burning Glass) show firm-level changes in skill demand that line up with firms' capital investment. Postings are a legitimate, measurable signal of what a firm is trying to staff.
- Status: Abstract-verified.

---

## Could not verify (do not use as facts)
- The full HBR 2011 article text ([S5]): the numbers are secondary-verified only.
- The detailed MSPA code ([S10]).
- Finn & Kayandé visit counts ([S12]) and Duurland's "nine visits" ([S14]).
- BrightLocal's own page text ([S20]).
- Official WhatsApp FAQ wording on greeting and away messages ([S26]).
- UAE penalties and consent exceptions for recording ([S34]).
- Sharjah's Friday prayer time after 2 Jan 2026 ([S32]).
- How long the Friday prayer break lasts in practice: the 12:30–14:00 office break in `defaults.yaml` is an **assumption**.
