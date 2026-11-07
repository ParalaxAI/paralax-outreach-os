# Qualifier (Agent 2): sources

Every rule in `PLAYBOOK.md` cites one or more of these by id. All web sources were accessed on **8 Nov 2026**. Quotes are kept under 15 words; everything else is paraphrased.

**What the verification status means**
- **Verified (primary, read):** we read the primary page or paper itself.
- **Verified (primary, partial):** we read the abstract, the publisher record or one section only. Only that part is used.
- **Secondary:** the claim comes through other sources and has not been checked against the primary one. It is context only.
- **Unverified:** we could not confirm it. It is used only as a labelled default.

---

## Internal (source of truth for what the agent does)

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026), `docs/SOP-V3-snapshot.txt`, section 2 Qualifier.**
What we used:
- **Job:** score every company on worth and likelihood, with evidence.
- **Hands over:** three scores and a priority.
- **Acceptance rule (Agents 3 and 4):** every score has a source link or a note on how it was judged.
- **KPI:** Priority 1 positive-reply rate at least **2×** Priority 3.
- **The three-score table:**
  - Size: headcount, branches, listings, ad spend, revenue estimates.
  - Hard intent: job posts for the role our offer replaces, tenders, a recent new hire in the function, public complaints about the problem, ads for a competitor.
  - Soft intent: the problem is visible in the public footprint, or the business model depends on what the problem hurts.
- **Priority rules:** P1 = big + hard; P2 = big + soft, or small + hard; P3 = the rest.
- **Standards:** "Hard intent beats size", and "a score without evidence is a guess and counts as zero".
- **Tools:** job boards (LinkedIn Jobs, Indeed, Bayt), tender portals, Sales Navigator signals, review sites.
- **Dealer example:** a post for a "sales coordinator to respond to online enquiries" is hard intent.
- Also used: the Analyst rule that each test needs at least 30 sends per version, the Buyer Mapper note that the signer at franchise groups is at group level, and the worked-example status ("Size by listings and showroom; intent from job posts not yet scored").

*Status: verified (primary, read).*

**[S2] Project context, `docs/PROJECT_CONTEXT.md`.**
- §2: #9 (defaults, not scripts), #12 (improvements are triggered by results, not a calendar), #14.
- §3: guardrail 4 (evidence only; estimates labelled), guardrail 5 (one variable at a time), guardrail 8 (read-only, human-paced, public info only).
- §3a: decision proposals.
- §9: training method; outcomes are tied to playbook versions.

*Status: verified (primary, read).*

**[S3] Week-1 design spec, plus code.** `docs/specs/2026-11-08-week1-design.md` §4 Gate 3: claims cite a finding that is sourced, timestamped and not stale, and estimates are labelled. Also the `src/paralax/db/models/evidence.py` `Finding` fields (`kind`, `source_url`, `observed_at`, `stale_after`, `confidence`) and `market.py` `CampaignCompany.scores` / `priority`. *Status: verified (primary, read).*

## ICP and firmographic fit

**[S4] Shahid, K. "Ideal customer profiles and buyer personas: How are they different?" HubSpot blog (first published July 2019; updated 19 Sep 2025).** https://blog.hubspot.com/customers/ideal-customer-profiles-and-buyer-personas-are-they-different
What we used:
- An ICP "defines the perfect company for your product or service". It is **company-level**: budget and size, industry, geography and legal constraints, technical infrastructure, and how urgent the pain is.
- A persona describes an individual decision-maker.
- ICPs decide which companies are worth speaking to at all.

*Status: verified (primary, read). This is an industry source.*

**[S5] Bonoma, T. V. & Shapiro, B. P. "Industrial market segmentation: a nested approach" (MSI working paper 1983; *HBR* 1984).** https://www.msi.org/working-papers/industrial-market-segmentation-a-nested-approach/
What we used: start with the outer, observable layer (industry, company size, location), then operating variables, purchasing approach, situational factors (urgency) and buyer traits. The inner layers are harder to observe and are used only where data exists. The model is not meant to be applied mechanically. *Status: secondary (working-paper listing and summaries).*

## Lead scoring research

**[S6] Wu, M., Andreev, P. & Benyoucef, M. (2024). "The state of lead scoring models and their impact on sales performance." *Information Technology and Management* 25(1): 69–98. DOI 10.1007/s10799-023-00388-w.**
What we used:
- A systematic review of 44 studies, which identified 14 sales-performance metrics.
- Models split into traditional (rule- or point-based) and predictive.
- Predictive models are reported to perform better but cost more to build and maintain.
- Decision trees and logistic regression are the most used algorithms.
- The authors note that little is known about the impact of scoring on sales performance.

*Status: verified (primary, partial: the abstract via RePEc/IDEAS and the publisher record).*

**[S7] D'Haen, J. & Van den Poel, D. (2013). "Model-supported business-to-business prospect prediction based on an iterative customer acquisition framework." *Industrial Marketing Management* 42(4): 544–551. DOI 10.1016/j.indmarman.2013.03.006.**
What we used: in phase 1, with only data on existing customers, use similarity to current customers. Once data on non-converting prospects exists, start a feedback loop with supervised models (logistic regression, trees, neural nets). The process is **iterative**. *Status: verified (primary, partial: abstract via RePEc).*

**[S8] Dawes, R. M. (1979). "The robust beauty of improper linear models in decision making." *American Psychologist* 34(7): 571–582.** (PDF hosted by CMU: https://www.cmu.edu/dietrich/sds/docs/dawes/the-robust-beauty-of-improper-linear-models-in-decision-making.pdf)
What we used: linear models with non-optimal weights, including **unit (equal) weights**, beat intuitive judgement when predicting a numeric outcome from numeric predictors, and unit weighting is robust. *Status: verified (primary, partial: abstract and summaries; the PDF location was confirmed).*

**[S9] Grove, W. M., Zald, D. H., Lebow, B. S., Snitz, B. E. & Nelson, C. (2000). "Clinical versus mechanical prediction: A meta-analysis." *Psychological Assessment* 12(1): 19–30.**
What we used:
- Mechanical prediction was about **10% more accurate** on average.
- It was substantially better in **33–47%** of studies, and clinical judgement was substantially better in only **6–16%**.
- The edge held regardless of task, judge type or experience.

*Status: verified (primary, partial: the abstract via the University of Minnesota record). The secondary detail of a 9.6% mean difference is not relied on.*

## Intent signals

**[S10] Acemoglu, D., Autor, D., Hazell, J. & Restrepo, P. (2022). "Artificial Intelligence and Jobs: Evidence from Online Vacancies." *Journal of Labor Economics* 40(S1): S293–S340. DOI 10.1086/718327.**
What we used: **establishment-level vacancy data** shows when firms change what they invest in. Exposed establishments posted more AI roles, cut non-AI hiring, and changed the skills they asked for. This supports treating a firm's own job posts as a public, dated signal of what it is spending on now. *Status: verified (primary, partial: abstract and working-paper excerpts). Inference for our use: postings reveal current spending priorities. The paper does not study purchase intent.*

**[S11] LinkedIn Help. "Post a free job on LinkedIn" (answer a517777).** https://www.linkedin.com/help/linkedin/answer/a517777
What we used: a free job post stays active for up to **14 days**, then pauses. If it is not promoted, it **closes automatically after 30 days**. *Status: verified (primary, read). Promoted posts' durations were not checked, and neither were Indeed's or Bayt's expiry rules.*

**[S12] Google. "Place Details (New)" and "Places API policies".**
- https://developers.google.com/maps/documentation/places/web-service/place-details
- https://developers.google.com/maps/documentation/places/web-service/policies

What we used:
- Place Details returns **up to five** reviews, billed at the Enterprise + Atmosphere SKU. The Place Details price for that SKU was not checked. Text Search Enterprise + Atmosphere is US$40 per 1,000 after 1,000 free (Market Mapper S7).
- Do not scrape or export Google Maps content, and do not copy and save user reviews.

*Status: verified (primary, read).*

**[S13] G2 Glossary, "Intent data" (vendor definition).** https://www.g2.com/glossary/intent-data-definition
What we used: intent data means behavioural signals that an account is researching a solution, first-party (our own channels) or third-party (aggregated). *Status: secondary (via search summary). Context only: our hard and soft definitions come from the SOP [S1], not from vendors.*

## Qualification frameworks

**[S14] MEDDICC. "Who created MEDDIC?"** https://meddicc.com/resources/who-created-meddic
What we used:
- Created by Dick Dunkel at PTC in **1996**, with Jack Napoli, under John McMahon.
- The letters: Metrics, Economic buyer, Decision criteria, Decision process, Identify pain, Champion. MEDDICC adds Competition, and MEDDPICC adds Paper process.
- It was built for qualifying large, complex deals.

*Status: verified (primary for MEDDIC's own account, read).*

**[S15] BANT (Budget, Authority, Need, Timeline; attributed to IBM) and CHAMP (Challenges, Authority, Money, Prioritization; attributed to InsightSquared).** Vendor and training blogs (for example https://www.sybill.ai/blogs/champ-sales-methodology). What we used: only the letter definitions. *Status: secondary. Origins and dates are unverified (sources disagree), and vendor claims about close-rate uplift are **not** used.*

## Statistics for calibration

**[S16] Brown, L. D., Cai, T. T. & DasGupta, A. (2001). "Interval Estimation for a Binomial Proportion." *Statistical Science* 16(2): 101–133.** What we used: avoid the Wald interval, and use **Wilson** or Jeffreys for small n. *Status: verified (primary, partial).*

**[S17] Newcombe, R. G. (1998). "Interval estimation for the difference between independent proportions: comparison of eleven methods." *Statistics in Medicine* 17: 873–890.** What we used: the hybrid-score interval (method 10) for the difference P1 − P3, as implemented in R `Epi::ci.pd`. *Status: verified (primary, partial: the citation and method via the R documentation).*

**[S18] Katz, D., Baptista, J., Azen, S. P. & Pike, M. C. (1978). "Obtaining confidence intervals for the risk ratio in cohort studies." *Biometrics* 34: 469–474.** What we used: the standard log-method interval for a ratio of two proportions, RR·exp(±1.96·√(1/a − 1/n1 + 1/c − 1/n2)). *Status: cited, not read. This is the standard textbook formula. Every number in this playbook was computed by us, and the script logic is in `defaults.yaml` comments.*

**[S19] Two-proportion sample size (normal approximation; for example Fleiss, Levin & Paik, *Statistical Methods for Rates and Proportions*, 3rd ed., 2003).** What we used: n per group = [z₁₋α/₂·√(2p̄(1−p̄)) + z₁₋β·√(p1(1−p1)+p2(1−p2))]² / (p1−p2)². *Status: cited, not read. This is a standard formula, and the values were computed by us.* Computed values for detecting P1 = 2 × P3 at α = 0.05 (two-sided) with 80% power:

| P3 rate | P1 rate | Companies contacted per group |
|---|---|---|
| 5% | 10% | **435** |
| 10% | 20% | **199** |
| 15% | 30% | **121** |

---

### Not found or not verified
- **Expiry rules for Indeed and Bayt job posts.** The 30-day freshness window uses LinkedIn's free-post rule [S11] as the default for every board.
- **Funding and expansion as buying triggers.** We found no credible quantitative evidence that these predict B2B purchases for this kind of offer, so they score only as soft intent, flagged for an A/B test (QL-019).
- **Vendor claims for BANT, CHAMP or MEDDIC uplift** (for example "MEDDIC 25–30% higher close rate"). Not used.
- **Size thresholds per industry** (listings, branches, agents) are **our starting defaults**, not sourced numbers. Recalibrate them from results (QL-035).
- **Whether a Google-reviews scraper is allowed under Google's terms.** The policies forbid scraping [S12]. See CHANGELOG conflict 1.
