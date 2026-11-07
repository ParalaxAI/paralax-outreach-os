# Report Builder · Sources

All sources accessed **8 Nov 2026** unless stated. Quotes are kept under ~15 words; everything else is paraphrase. The status key is the same as in `proxy_researcher/playbook/SOURCES.md`:
- Primary-verified
- Abstract-verified
- Secondary-verified
- Secondary-only
- Internal
- Not verifiable

---

## Internal

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026).** `docs/SOP-V3-snapshot.txt`: "5 Report Builder", "9 Copywriter" (jab 2 = the report), "11 Conversation Manager", "EX Worked example".
- Taken:
  - **The job.** The industry view shows how the market performs on the measured moment, the spread from best to worst, and what the top 10% do differently. One page per company shows its result, rank, evidence, what the gap costs it in its own terms, and how the best peers compare.
  - **The acceptance rule for Agent 9.** Every P1/P2 company has a rank and one headline fact in a single sentence.
  - **The KPI.** 100% of companies have a report before the first message.
  - **The standards.** The report is a living document with the data date on every page; ranks are shown against peers, never as a gotcha; no figure appears that the research did not measure.
  - **The example.** The median first human reply was 126 minutes across 115 dealers; Falcons GT's first human reply came after 12.5 hours, with 395 cars listed.
  - **Jab 2.** The report is sent only because they asked, plus a 60-second walkthrough of their own chat.
  - **Role framing.** The owner hears about revenue lost; the sales manager hears about the team measured against 115 dealers.
  - **Proposals.** Unmeasured figures are labelled as estimates.
- Status: Internal.

**[S2] Project context.** `docs/PROJECT_CONTEXT.md`: §1 (an example message and the DubiCars numbers), §3 guardrail 4 (every claim traces to a stored finding; estimates labelled; the offer allow-list for our own numbers), §10 (time zones; never delete history).
- Status: Internal.

**[S3] Week-1 design spec.** `docs/specs/2026-11-08-week1-design.md`:
- §4 Gate 3: every number matches a cited finding or the offer allow-list.
- §4 Gate 6: no other campaign company is named in a message.
- §2: UTC in the DB, shown in the campaign time zone.
- Status: Internal.

**[S4] Proxy Researcher playbook v1.0.** `../proxy_researcher/playbook/PLAYBOOK.md`: the finding schema, "measured" vs "estimate", censoring (PR-022), the working clock (PR-020/023), the minimum n for reviews (PR-035), "our enquiry" phrasing (PR-015), staff redaction (PR-032).
- Status: Internal.

## Ranking, uncertainty and small samples

**[S5] Goldstein, H., & Spiegelhalter, D. J. (1996). "League tables and their limitations: statistical issues in comparisons of institutional performance." *Journal of the Royal Statistical Society, Series A*, 159(3), 385–409.** https://ideas.repec.org/a/bla/jorssa/v159y1996i3p385-409.html · PDF: https://www.bristol.ac.uk/media-library/sites/cmm/migrated/documents/limitations-of-league-tables.pdf
- Taken: statistical comparison of institutions is useful but has limits. Ranks carry wide, overlapping uncertainty, so a precise ordinal position overstates what the data show.
- Status: Abstract-verified (full text not read; the page range differs across indexes).

**[S6] Spiegelhalter, D. J. (2005). "Funnel plots for comparing institutional performance." *Statistics in Medicine*, 24(8), 1185–1202.** doi:10.1002/sim.1970
- Taken: plot each unit's estimate against its precision, with control limits. This avoids spurious ranking into league tables when units have different sample sizes.
- Status: Abstract-verified (abstract quoted in FunnelPlotR docs: https://cran.uni-muenster.de/web/packages/FunnelPlotR/readme/README.html).

## Feedback, comparison and tone

**[S7] Kluger, A. N., & DeNisi, A. (1996). "The effects of feedback interventions on performance: A historical review, a meta-analysis, and a preliminary feedback intervention theory." *Psychological Bulletin*, 119(2), 254–284.**
- Taken: across 607 effect sizes (23,663 observations), feedback improved performance on average (d = 0.41), but **more than one third of feedback interventions reduced performance**. Feedback helps less as it moves attention from the task towards the self.
- Status: Secondary-verified (SWOV catalogue abstract https://swov.nl/nl/publicatie/effects-feedback-interventions-performance-historical-review-meta-analysis-and plus the authors' later summary).
- Use: focus the page on the process (the enquiry), never on people's competence.

**[S8] Schultz, P. W., Nolan, J. M., Cialdini, R. B., Goldstein, N. J., & Griskevicius, V. (2007). "The Constructive, Destructive, and Reconstructive Power of Social Norms." *Psychological Science*, 18(5), 429–434.** Reprise (2018): https://www.scranton.edu/faculty/nolan/pdfs/social-norms-reprise_perspectives_schultz-et-al2018.pdf
- Taken: telling households how they compared with neighbours cut use among high users, but *raised* it among low users (a boomerang). Adding an approval cue for the good performers removed the boomerang.
- Status: Abstract-verified.
- Use: top performers' pages recognise the strength; a comparison should never read as punishment.

**[S9] Allcott, H. (2011). "Social norms and energy conservation." *Journal of Public Economics*, 95(9–10), 1082–1095.** https://ceepr.mit.edu/workingpaper/social-norms-and-energy-conservation
- Taken: Opower peer-comparison reports, randomised across about 600,000 households, cut energy use by 2.0% on average. The effect was larger for the heaviest users (6.3% in the top decile) and near zero for the lightest (0.3%).
- Status: Abstract-verified.
- Use: peer comparison changes behaviour at scale, most where the gap is largest.

**[S10] Bradley, E. H., Curry, L. A., Ramanadhan, S., Rowe, L., Nembhard, I. M., & Krumholz, H. M. (2009). "Research in action: using positive deviance to improve quality of health care." *Implementation Science*, 4, 25.** https://implementationscience.biomedcentral.com/track/pdf/10.1186/1748-5908-4-25 · summary: https://commonwealthfund.org/publications/journal-article/2010/feb/research-action-using-positive-deviance-improve-quality
- Taken: the positive-deviance method:
  1. identify the consistently top performers
  2. study what they do, to form hypotheses
  3. test those practices in a larger sample
  4. spread them
  The knowledge of what works already sits in the top performers.
- Status: Abstract-verified.
- Use: a method for "what the top 10% do differently", using only behaviours we observed.

## Communicating numbers and estimates

**[S11] Gigerenzer, G., & Edwards, A. (2003). "Simple tools for understanding risks: from innumeracy to insight." *BMJ*, 327, 741–744.** https://pmc.ncbi.nlm.nih.gov/articles/PMC200816
- Taken: natural frequencies (counts out of a stated total, e.g. "7 of 77") are understood far better than conditional probabilities. Absolute numbers beat relative ones.
- Status: Abstract-verified (PMC full text located, key example confirmed via summary).
- Use: write "9 of 40 reviews", "3 of 115 dealers", not bare percentages or multipliers.

**[S12] Mastrandrea, M. D., et al. (2010). *Guidance Note for Lead Authors of the IPCC Fifth Assessment Report on Consistent Treatment of Uncertainties.* IPCC.** https://www.ipcc.ch/site/assets/uploads/2017/08/AR5_Uncertainty_Guidance_Note.pdf
- Taken: use calibrated language for uncertainty. "Likely" means a probability of 66% or more. When enough information exists, prefer giving a range over a likelihood word. Readers adjust their reading of such words to the stakes.
- Status: Primary-verified (text extracted). The full likelihood table is an image and was not read.
- Use: estimates are ranges with stated assumptions, not single precise numbers.

## Visual and page design

**[S13] Cleveland, W. S., & McGill, R. (1984). "Graphical Perception: Theory, Experimentation, and Application to the Development of Graphical Methods." *Journal of the American Statistical Association*, 79(387), 531–554.**
- Taken: the ranking of elementary perceptual tasks, most accurate first:
  1. position on a common scale
  2. position on non-aligned scales
  3. length, direction, angle
  4. area
  5. volume, curvature
  6. shading and colour saturation
  The authors present it as a framework, not a prescription; replications largely hold (Heer & Bostock).
- Status: Abstract-verified (course summaries; JASA full text not read).

**[S14] UK Government Analysis Function, *Data visualisation: charts* (published 19 May 2022).** https://analysisfunction.civilservice.gov.uk/policy-store/data-visualisation-charts/
- Taken:
  - Start from the message.
  - Give each chart a title that states the main message, with a subtitle naming the data, geography and period.
  - Use bars for rankings, sorted by value, and never break the axis of a bar chart (consider a dot plot).
  - Label directly instead of using legends, and avoid 3D, shadows and heavy gridlines.
  - Use pie charts only for 5 or fewer categories with one dominant.
  - Don't rely on colour alone, and provide a text alternative.
  - Cite the source, with its period, under the chart.
- Status: Primary-verified.

## Context sources reused from the Proxy Researcher (for the "cost of the gap" box)

**[S15] Oldroyd, McElheran & Elkington (2011), HBR, "The Short Life of Online Sales Leads".** See proxy [S5].
- Taken: 2,241 US firms audited. Firms responding within an hour were nearly 7× as likely to qualify the lead as those waiting one more hour, and over 60× as likely as those waiting 24 hours or longer (companion analysis, 1.25 million leads).
- Status: **Secondary-verified**.
- Context: US web leads. May be cited only as labelled context, never as the company's outcome.

**[S16] InsideSales.com / MIT Lead Response Management Study (2007).** See proxy [S6].
- Taken: the odds of contacting a lead are 100× lower and of qualifying it 21× lower at 30 minutes than at 5 minutes. Outbound calls to web leads; vendor-run.
- Status: Primary-verified (summary PDF).
- Same restriction as [S15].

**[S17] Proserpio & Zervas (2017), Marketing Science 36(5); Chevalier, Dover & Mayzlin (2018), Marketing Science 37(5).** See proxy [S15], [S16].
- Taken: responding to reviews was associated with +0.12 stars and 12% more reviews in hotels, while another study found that responses stimulate negative reviewing. The evidence is mixed, so the report never promises a rating gain.
- Status: Abstract-verified.

**[S18] ESOMAR *Mystery Shopping Studies* (2005); MRS *Guidelines for Mystery Shopping Research* (2011).** See proxy [S8], [S9].
- Taken:
  - Findings must not be used to disadvantage individuals.
  - Competitor-type studies report without identifying employees.
  - Because the data are used to approach the companies, the work must not be called "mystery shopping research".
- Status: Primary-verified.

---

## Could not verify (do not use as facts)
- The full text of [S5]: no specific rank-interval method is cited from it.
- Exact wording in Kluger & DeNisi ([S7]), beyond the catalogue abstract.
- The IPCC likelihood table values other than "likely ≥ 66%" ([S12]).
- The HBR figures beyond the secondary sources ([S15]).
- No credible source was found that gives a validated formula for "revenue lost per minute of reply delay" for UAE dealers, clinics or brokers. Cost lines are therefore **scenario estimates** built from the company's own observed numbers, plus stated assumptions (RB-018 to RB-020).
