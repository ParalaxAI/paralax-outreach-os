# Analyst (Agent 12): sources

Every rule in `PLAYBOOK.md` cites one or more of these by id. All web sources were accessed on **10 Nov 2026**. Quotes are kept under 15 words; everything else is paraphrased. **Vendor figures are vendor claims.**

**Status** (the four-level scale of `docs/research/SOURCES_OVERVIEW.md`, used directly):
- **primary**: the original page, paper, document or internal file was read.
- **partial**: only part was read (abstract, publisher description), or the page was read but does not say all that the rule needs.
- **secondary**: known only through someone else's summary.
- **not verified**: cited for the method's name and origin only; the text was not read. No number in this playbook rests on a not-verified source: every number is either from a source read here or computed by us ([S7]).

Pages were read through an automated fetcher. PDFs that came back as binary (Gelman & Carlin; Kohavi, Deng & Vermeer; Baron & Hershey) were extracted locally with pypdf and read. Abstracts of journal papers were read through the Europe PMC and Crossref APIs. Science (Bickel et al.) and PNAS returned 403 to the fetcher; their abstracts were read through Europe PMC. JSTOR-era papers (Wilson 1927, Garwood 1936, Armitage et al. 1969, Wald 1945, Pocock 1977, Lan & DeMets 1983) were only matched to their Crossref records (title, journal, year).

---

## Internal

**[S1] Paralax Outreach OS SOP V3 (5 Nov 2026), `docs/SOP-V3-snapshot.txt`, Agent 12 and the scoreboard.** What we used:
- Job: show exactly what happens in every campaign, find the weakest agent, prove whether the fix worked. Receives: logs from every agent (lead states, sends, replies, meetings, outcomes). Hands over: a live dashboard and a one-page review naming the weakest link and one change to test.
- Acceptance rule (founders): every number on the dashboard can be traced to a log entry.
- KPI: client conversion, and the share of changes that improved their target (half or more).
- Dashboard groups (volume, engagement with opens "directional only", replies, pipeline, speed with median and slowest 10%), dimensions (campaign, channel, sender, message variant), the per-company timeline.
- Scoreboard: the 12 agents' KPIs and starting targets (90% coverage; P1 at 2× P3; 3+ decision makers per P1 company; 100% proxy result; 100% report before first message; cost per meeting ±25% of forecast; 80% W1 verified primary detail; 70% W1 with 2+ hooks; 15% first-message reply rate per person; 90%+ inbox placement and 0 bans; 25% positive replies to meetings and 15 m response; half+ of changes improve). "Reset after week 4 with real data."
- Weekly review: fix only the weakest agent, change one variable, at least 30 sends per version before a winner is picked, every change and result logged. The "every Friday" timing is overridden by [S2] decision #12.
- North star: signed clients ÷ companies contacted. "The share sent back is the giving agent's quality score."

*Status: primary.*

**[S2] Project context, `docs/PROJECT_CONTEXT.md`.** §2 decisions #7 (playbook + examples + test set + feedback loop), #9 (defaults, not fixed rules), #12 (no fixed timelines; improvements triggered when results arrive or KPIs miss, **not on a calendar**); §3 guardrail 5 (change one variable at a time), 4, 6, 7; §3a (decision log with inputs, options, choice, reasoning, confidence; proposals; approved defaults; KPIs include decision quality: approval rate and outcome of approved decisions vs defaults); §5 (every state change is an event with timestamp and actor so the Analyst can rebuild any timeline); §6 agent 12 (≥50% of changes improve their target); §9.4 (the Analyst ties outcomes to playbook versions; every playbook change versioned and A/B-measurable); §10 lessons (time zones: store UTC, display labelled). *Status: primary.*

**[S3] Owner decisions, `docs/decisions/2026-11-09-owner-decisions.md`.** F1 (keep the no-numbers rule in message 1; once there is live data the Analyst may propose an A/B test of "own figure in message 1" through Gate 4); B (owner switches; agents never propose `campaign.` changes); C (locked guardrails: opt-out line, STOP everywhere, resting on bans, blocks and complaints, complaint spike pauses the pool, platform limits, evidence-only, allowed hours); A3 (HBR figures banned from messages). *Status: primary.*

**[S4] Build plans, `docs/BUILD_PLAN_7_DAYS.md` (Day 6 and the research track) and `docs/BUILD_PLAN_REVISED_2026-11-10.md` (Day 6 item 5).** Analyst scope: KPI cards for all 12 agents traceable to events; result-triggered reviews (a KPI miss or enough outcomes) that name the weakest agent and propose one change; decision-quality KPIs; research topics experiment design, small-sample statistics, sequential testing; "the experiment framework at full depth" deferred to after week 1. *Status: primary.*

**[S5] Internal code and schema (read 10 Nov 2026).** `db/models` tables `events`, `decision_log` (inputs, options, choice, reasoning, confidence, kind, `playbook_version_id`), `decisions` (Gate 4 proposals: `default_key`, `proposed_value`, `reasoning`, `evidence_finding_ids`, `expected_effect`, `cost_estimate`, `risk`, `confidence`, `status`), `policies`, `handover_checks`, `kpi_definitions` (agent, key, target, direction, unit), `kpi_snapshots` (value, numerator, denominator, `event_ids_sample`), `playbook_versions`, `eval_runs`. `services/decisions.py` (`LOCKED_KEYS`, `LOCKED_PREFIXES` incl. `campaign.`; a locked key is auto-rejected as `locked_rule`). Event types recorded in code, incl. `message.sent`, `message.received`, `message.auto_reply`, `message.bounced`, `conversation.classified`, `lead.state_changed`, `meeting.booked`, `meeting.rescheduled`, `meeting.cancelled`, `booking.received`, `decision.proposed`, `decision.decided`, `decision.auto_rejected`, `decision.auto_approved`, `handover.checked`, `account.signal`, `account.rested`, `account.paused`, `sending_account.paused`, `pool.paused_for_review`, `linkedin.connection_accepted`, `report.version_created`, `proxy_research.persisted`, `contact_finder.persisted`, `person_profiler.card_built`, `buyer_mapper.person_mapped`, `market_mapper.persisted`, `qualifier.scored`, `channel_strategist.planned`, `playbook.version_activated`, `eval.completed`. **Not found** as event types on 10 Nov 2026: `meeting.attended` / `meeting.no_show`, `proposal.sent`, `deal.won` / `deal.lost` (only as lead states via `lead.state_changed`), an inbox-placement seed-test result. *Status: primary.*

**[S6] Sibling knowledge bases (internal).** Channel Strategist v1.1: CS-028 (forecast range; `meetings_needed_to_judge` 62), CS-029/CS-030 (one variable, ≥30 sends per arm, say what a test can detect), CS-031 (re-plan at 200 sends per channel, a count not a date), CS-032 (Wilson intervals at the checkpoint), CS-033 (pass / fail / inconclusive / insufficient_data, Garwood), its [S21] (Brown et al.) and [S22] (our computations). Qualifier: QL-033/QL-034 (rate ratio with a Katz interval; minimums of 30 per group; pass/fail/inconclusive). Conversation Manager: CM-007 (auto-replies are not replies), CM-047 and `kpis.py` (`conversation.classified` events). Channel Operator: CO-005 (complaint spike pauses the pool), CO-030 (bounce < 2%, count fallback below 50 sends), CO-031 (complaints < 0.1%, rate only at ≥ 1,000 sends in 30 days), CO-032 (0.3% never reached), placement ≥ 90%. Copywriter: CW-011, CW-012 (jab 1 teases, never tells the number; F1 noted in its CHANGELOG). Buyer Mapper BM-037, Contact Finder CF-042, Person Profiler KPI, Report Builder and Proxy Researcher KPI rules. Their external sources are not re-counted here. *Status: primary.*

**[S7] Paralax computations for this playbook (10 Nov 2026), reproducible with scipy 1.18.1.**
- Wilson 95% intervals: 3/40 = 7.5% → 2.6%–19.9%; 6/40 = 15% → 7.1%–29.1%; 0/30 → 0%–11.4%; 1/30 → 0.6%–16.7%; 2/30 → 1.9%–21.3%; 5/30 → 7.3%–33.6%; 3/30 → 3.5%–25.6%; 4/60 → 2.6%–15.9%; 9/60 → 8.1%–26.1%; 7/60 → 5.8%–22.2%; 13/60 → 13.1%–33.6%; 12/80 → 8.8%–24.4%; 10/200 → 2.7%–9.0%; 20/200 → 6.6%–14.9%; 30/200 → 10.7%–20.6%; 24/160 → 10.3%–21.4%; 45/300 → 11.4%–19.5%; 8/100 → 4.1%–15.0%; 15/100 → 9.3%–23.3%; 2/8 → 7.2%–59.1%; 1/4 → 4.6%–69.9%; 3/4 → 30.1%–95.4%; 5/10 → 23.7%–76.3%; 6/10 → 31.3%–83.2%; 7/10 → 39.7%–89.2%; 12/20 → 38.7%–78.1%; 5/20 → 11.2%–46.9%; 14/40 → 22.1%–50.5%; 16/40 → 26.4%–55.4%; 11/40 → 16.1%–42.8%; 0/12 → 0%–24.3%; 1/12 → 1.5%–35.4%; 3/12 → 8.9%–53.2%.
- Exact Poisson (Garwood) 95% intervals on counts: 0 → 0–3.69; 1 → 0.03–5.57; 2 → 0.24–7.22; 3 → 0.62–8.77; 4 → 1.09–10.24; 5 → 1.62–11.67; 6 → 2.20–13.06; 8 → 3.45–15.76; 10 → 4.80–18.39; 12 → 6.20–20.96; 15 → 8.40–24.74; 20 → 12.22–30.89; 30 → 20.24–42.83; 62 → 47.54–79.48 (same as Channel Strategist S22).
- Two-proportion sample size per arm (normal approximation, α 0.05 two-sided, power 0.80): 5% vs 7% → 2,213; 5% vs 7.5% → 1,471; 5% vs 10% → 435; 7.5% vs 15% → 278; 10% vs 15% → 686; 10% vs 20% → 199; 15% vs 22.5% → 424; 15% vs 30% → 121; 20% vs 30% → 294; 25% vs 40% → 152.
- Power of small tests: 10% vs 15% with 30 per arm → 8%; 40 per arm → 10%; 100 → 19%; 200 → 33%. 7.5% vs 15% with 40 per arm → 18%. 5% vs 10% with 30 per arm → 11%. 10% vs 20% with 100 per arm → 51%.
- Fisher exact (two-sided) and Newcombe hybrid-score 95% interval for the difference (B − A): 3/40 vs 6/40 → p 0.48, diff +7.5 pts (−7.2 to +22.4); 2/30 vs 5/30 → p 0.42, +10.0 (−7.4 to +27.6); 7/60 vs 13/60 → p 0.22, +10.0 (−3.6 to +23.3); 5/40 vs 11/40 → p 0.16, +15.0 (−2.8 to +31.9); 12/200 vs 24/200 → p 0.053, +6.0 (+0.3 to +11.8); 20/200 vs 36/200 → p 0.030, +8.0 (+1.2 to +14.8); 30/300 vs 52/300 → p 0.012, +7.3 (+1.8 to +12.9).
- Naive peeking (test at |z| ≥ 1.96 at each of K equally spaced looks under no true difference; 200,000 simulations): K = 2 → 8.4% false positives; 3 → 10.8%; 5 → 14.1%; 10 → 19.2%; 20 → 24.9%.
- O'Brien–Fleming boundaries (two-sided α 0.05, equally spaced looks; 400,000 simulations): K = 2 → z 2.79, 1.97 (nominal p 0.0053, 0.049); K = 3 → z 3.47, 2.45, 2.00 (p 0.0005, 0.014, 0.045); K = 4 → z 4.06, 2.87, 2.34, 2.03. These match the published O'Brien–Fleming constants as reproduced in standard tables (values not re-read from [S21]).
- False positive risk (formula of [S17]: α/2·π ÷ (α/2·π + power·(1−π)), π = 1 − success rate): success rate 10% and power 80% → 22%; 33% and 80% → 6%; 10% and 50% → 31%; 20% and 50% → 17%; 10% and 20% → 53%; 20% and 20% → 33%.
- Exaggeration ratio and sign-error rate for a significant result (the design calculation of [S14], 2,000,000 simulations), by power: 8% → ×4.8, 8.8% wrong sign; 17% → ×2.5, 0.9%; 32% → ×1.7; 52% → ×1.4; 80% → ×1.1.
- Share of changes that improved: 3 of 4 → 75% (30%–95%), one-sided p vs 50% = 0.31; 7 of 10 → 70% (40%–89%), p 0.17; 12 of 20 → 60% (39%–78%), p 0.25.
- Rate ratio with a Katz interval: P1 6/40 vs P3 2/40 → 3.0 (0.64–14.0).
- Benjamini–Hochberg at q 0.10 over 12 one-sided p-values (0.004, 0.03, 0.04, 0.20, …): only p 0.004 passes (threshold 0.0083 for rank 1; 0.0167 for rank 2).
- Script: the commands are in `CHANGELOG.md` v1.0 so a reviewer can rerun them.

*Status: primary (our own arithmetic; methods cited).*

## Intervals for proportions and counts

**[S8] Wilson, E. B. (1927). "Probable Inference, the Law of Succession, and Statistical Inference." *JASA* 22(158), 209–212. doi:10.1080/01621459.1927.10502953.** The origin of the score interval used for every proportion. Only the Crossref record was matched. *Status: not verified.*

**[S9] Brown, L. D., Cai, T. T. & DasGupta, A. (2001). "Interval Estimation for a Binomial Proportion." *Statistical Science* 16(2), 101–133. doi:10.1214/ss/1009213286.** Read: the abstract (Crossref). The Wald interval's coverage is erratic and persistently poor; textbook rules for when it is safe cannot be trusted; recommend Wilson or equal-tailed Jeffreys for small n, Agresti–Coull for larger n. Same paper as Channel Strategist S21 and Qualifier S16. *Status: partial.*

**[S10] Newcombe, R. G. (1998). "Two-sided confidence intervals for the single proportion: comparison of seven methods." *Statistics in Medicine* 17(8), 857–872.** Read: the abstract (Europe PMC). Simple methods give poor coverage and impossible intervals; score and tail-area methods are recommended. *Status: partial.*

**[S11] Newcombe, R. G. (1998). "Interval estimation for the difference between independent proportions: comparison of eleven methods." *Statistics in Medicine* 17(8), 873–890.** Read: the abstract (Europe PMC). Simple methods misbehave; a method combining the two Wilson score intervals performs well and is easy at any sample size (the "hybrid score" interval we use for A/B differences). *Status: partial.*

**[S12] Garwood, F. (1936). "Fiducial Limits for the Poisson Distribution." *Biometrika* 28(3–4), 437–442. doi:10.1093/biomet/28.3-4.437.** The origin of the exact Poisson interval (chi-square form) used for meeting, ban and complaint counts. Only the Crossref record was matched; the formula is the standard one and our values match Channel Strategist S22. *Status: not verified.*

**[S13] R Core Team, `poisson.test` documentation (stats package, R-devel).** https://stat.ethz.ch/R-manual/R-devel/library/stats/html/poisson.test.html. What we used: the two-sample comparison of Poisson rates is done by conditioning on the total count, which turns it into a binomial test whose odds are tied to the rate ratio. The page does not name Garwood for the one-sample interval (it says intervals are computed like `binom.test`). *Status: primary.*

## Power, exaggeration and false positives

**[S14] Gelman, A. & Carlin, J. (2014). "Beyond Power Calculations: Assessing Type S (Sign) and Type M (Magnitude) Errors." *Perspectives on Psychological Science* 9(6), 641–651. doi:10.1177/1745691614551642.** https://sites.stat.columbia.edu/gelman/research/published/PPS551642_REV2.pdf (author copy, read in full). What we used:
- With small samples and small effects, a significant result is often in the wrong direction and greatly overstates the effect.
- Type S error (wrong sign given significance) and Type M error (exaggeration ratio); problems with exaggeration start when power is below 0.5 and with sign errors below 0.1.
- Design calculations should be done after as well as before data collection, using effect sizes from outside the data.

*Status: primary.*

**[S15] Button, K. S., Ioannidis, J. P. A., Mokrysz, C., Nosek, B. A., Flint, J., Robinson, E. S. J. & Munafò, M. R. (2013). "Power failure: why small sample size undermines the reliability of neuroscience." *Nature Reviews Neuroscience* 14, 365–376.** Read: the abstract (Europe PMC). Low power lowers the chance of detecting a true effect and also the chance that a significant result is true; consequences include overestimated effects and low reproducibility. *Status: partial.*

**[S16] Ioannidis, J. P. A. (2005). "Why most published research findings are false." *PLoS Medicine* 2(8), e124.** Read: the abstract (Europe PMC). A claimed finding is less likely true with smaller studies, smaller effects, more relationships tested, and more flexibility in designs, definitions, outcomes and analyses. *Status: partial.*

**[S17] Kohavi, R., Deng, A. & Vermeer, L. (2022). "A/B Testing Intuition Busters: Common Misunderstandings in Online Controlled Experiments." KDD '22. doi:10.1145/3534678.3539160.** Authors' version: https://airbnb.tech/wp-content/uploads/sites/19/2025/10/ABTestingIntuitionBusters.pdf (read in full after local extraction). What we used:
- False positive risk = P(no real effect | significant) depends on the prior success rate of ideas; with 80% power and published success rates of 33% (Microsoft), 20%, 15% (Bing) and 10% (Booking.com, Google Ads, Netflix), the FPR is 5.9%, 11.1%, 15.0% and 22.0%.
- Twyman's law: a figure that looks interesting or different is usually wrong; accept surprising results only with a very low p-value.
- A significant result from an underpowered test is likely to be highly exaggerated (winner's curse); platforms should discourage underpowered experiments.
- Peeking and stopping on significance (as one vendor's early system encouraged) inflates false positives; researcher degrees of freedom (when to stop, what to exclude, which segments to report) inflate them further.

*Status: primary.*

**[S18] Kohavi, R., Tang, D. & Xu, Y. (2020). *Trustworthy Online Controlled Experiments: A Practical Guide to A/B Testing.* Cambridge University Press. doi:10.1017/9781108653985.** Read: the publisher's description (Crossref); the book text was not read. Used only as the source [S17] gives for Twyman's law and as the standard reference for an overall evaluation criterion. *Status: partial.*

## Sequential testing and peeking

**[S19] Miller, E. (2010). "How Not To Run an A/B Test" (18 Apr 2010).** https://www.evanmiller.org/how-not-to-run-an-ab-test.html. What we used:
- Repeated significance testing always increases false positives; in his example, stopping at the first significant look gave 26.1% false positives at a nominal 5%.
- Fix the sample size in advance and do not stop on interim results; tools should not report significance before the end and should show the smallest effect detectable at the current size; sequential or Bayesian designs are the alternatives.

*Status: primary.*

**[S20] Johari, R., Pekelis, L. & Walsh, D. J. "Always Valid Inference: Bringing Sequential Analysis to A/B Testing." arXiv:1512.04922 (v3, 2019).** Read: the abstract (arXiv). Ordinary p-values and intervals fail when users choose when to stop by watching results; "always valid" p-values and intervals stay valid whenever the user stops and give multiple-testing control; deployed on a large commercial platform. *Status: partial.*

**[S21] O'Brien, P. C. & Fleming, T. R. (1979). "A multiple testing procedure for clinical trials." *Biometrics* 35(3), 549–556.** Read: the abstract (Europe PMC). The number of tests and observations between them are fixed in advance; overall size and power are virtually those of a single test on all the data, while allowing an early stop when one arm is markedly better. *Status: partial.*

**[S22] Pocock, S. J. (1977). "Group sequential methods in the design and analysis of clinical trials." *Biometrika* 64(2), 191–199.** The equal-boundary alternative to [S21]; Crossref record only. *Status: not verified.*

**[S23] Lan, K. K. G. & DeMets, D. L. (1983). "Discrete sequential boundaries for clinical trials." *Biometrika* 70(3), 659–663.** The alpha-spending approach (looks need not be equally spaced); Crossref record only. *Status: not verified.*

**[S24] Armitage, P., McPherson, C. K. & Rowe, B. C. (1969). "Repeated Significance Tests on Accumulating Data." *JRSS A* 132(2), 235–244.** The classic result that repeated looks inflate the error rate; Crossref record only. The inflation figures used in this playbook are our own simulation ([S7]) and Miller's ([S19]). *Status: not verified.*

**[S25] Wald, A. (1945). "Sequential Tests of Statistical Hypotheses." *Annals of Mathematical Statistics* 16(2), 117–186.** The sequential probability ratio test; named only. *Status: not verified.*

## Pre-registration, multiplicity and aggregation traps

**[S26] Simmons, J. P., Nelson, L. D. & Simonsohn, U. (2011). "False-positive psychology: undisclosed flexibility in data collection and analysis allows presenting anything as significant." *Psychological Science* 22(11), 1359–1366.** Read: the abstract (Europe PMC). Flexibility in data collection, analysis and reporting dramatically raises actual false-positive rates; a disclosure-based fix (six requirements for authors). *Status: partial.*

**[S27] Nosek, B. A., Ebersole, C. R., DeHaven, A. C. & Mellor, D. T. (2018). "The preregistration revolution." *PNAS* 115(11), 2600–2606.** Read: the abstract (Europe PMC). Confusing postdiction with prediction lowers credibility; hindsight bias makes it hard to avoid; defining the question and analysis plan before seeing outcomes (preregistration) separates the two. *Status: partial.*

**[S28] Benjamini, Y. & Hochberg, Y. (1995). "Controlling the False Discovery Rate: A Practical and Powerful Approach to Multiple Testing." *JRSS B* 57(1), 289–300.** Read: the summary (Crossref). Control the expected share of false rejections (FDR) instead of the familywise error rate; equal to FWER when all nulls are true, smaller otherwise, giving more power. *Status: partial.*

**[S29] Bickel, P. J., Hammel, E. A. & O'Connell, J. W. (1975). "Sex bias in graduate admissions: data from Berkeley." *Science* 187(4175), 398–404.** Read: the abstract (Europe PMC). The pooled data showed a clear but misleading pattern; department-level data showed no such bias (a small one the other way) because groups applied to departments with different admission rates. Used as the standard example of Simpson's paradox. *Status: partial.*

**[S30] Barnett, A. G., van der Pols, J. C. & Dobson, A. J. (2005). "Regression to the mean: what it is and how to deal with it." *International Journal of Epidemiology* 34(1), 215–220.** Read: the abstract (OUP). Repeated measurements make natural variation look like real change; the effect is strongest when units are selected for an extreme first value; it should always be considered as a cause of an observed change and can be reduced by design and analysis. The body (paywalled) was not read, so the specific remedies (concurrent control, randomisation) rest on our reasoning, not on this page. *Status: partial.*

## Judging decisions

**[S31] Baron, J. & Hershey, J. C. (1988). "Outcome Bias in Decision Evaluation." *JPSP* 54(4), 569–579.** https://bear.warrington.ufl.edu/brenner/mar7588/Papers/baron-hershey-jpsp1988.pdf (scanned copy with text layer, read). What we used: in 5 studies, people rated the same decision as better thought out, and the decision maker as more competent, when the outcome was good; this held even for people who said outcomes should not count. *Status: primary.*

**[S32] Aiyer, S., Kam, H. C., Ng, K. Y., Young, N. A., Shi, J. & Feldman, G. (2023). "Outcomes Affect Evaluations of Decision Quality: Replication and Extensions of Baron and Hershey's (1988) Outcome Bias Experiment 1." *International Review of Social Psychology*.** https://pmc.ncbi.nlm.nih.gov/articles/PMC12372742/. Preregistered, 692 participants: the outcome bias replicated (d 0.77 and 1.10 for the two decision makers), including among participants who said outcomes should not matter. *Status: primary.*

**[S33] Campbell, D. T. (1979). "Assessing the impact of planned social change." *Evaluation and Program Planning* 2(1), 67–90 ("Campbell's law").** Known through Wikipedia and commentary pages found by search: the more a quantitative indicator is used for decisions, the more it is corrupted and distorts the process it measures. Used only as a reason to watch guardrail metrics beside every KPI. *Status: secondary.*

## Measurement caveats

**[S34] Apple, "Mail Privacy Protection & Privacy".** https://www.apple.com/au/legal/privacy/data/en/mail-privacy-protection/. What we used: Protect Mail Activity downloads remote content in the background by default, whether or not the person engages with the email, and hides the IP address through two relays. So an email "open" is not evidence that a person read it. *Status: primary.*

**[S35] Google Analytics Help, "Get started with attribution".** https://support.google.com/analytics/answer/10596866. What we used: attribution assigns credit for a conversion to touchpoints; the same path credits different channels under different models (data-driven vs last click); first-click, linear, time-decay and position-based models were deprecated in Nov 2023. Used only to show that attribution is a model choice, not a fact. *Status: primary.*

---

## Not found or not verified
- **No published benchmark for "share of changes that improve their target"** in sales outreach. The nearest data are product A/B success rates (10%–33%, [S17]); our ≥ 50% target is the SOP's starting value, and with few changes it cannot be judged for a long time (3 of 4 = 30%–95%, [S7]).
- **The book texts** of Kohavi, Tang & Xu ([S18]) and the classic sequential papers ([S22]–[S25]) were not read. The boundaries we use were computed by simulation ([S7]), not copied.
- **The body of Barnett et al.** ([S30]) was paywalled; the remedy for regression to the mean (concurrent controls) is our reasoning.
- **No study of outcome-based vs process-based review of business decisions** in sales teams was found beyond the lab evidence ([S31], [S32]).
- **Event gaps in our own code** ([S5]): no `meeting.attended`/`no_show`, `proposal.sent`, `deal.won` event types, and no seed-test placement events; the KPIs that need them are "not measurable" until the builder adds them (CHANGELOG open points).
