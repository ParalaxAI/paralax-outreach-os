# Rows for `docs/research/SOURCES_OVERVIEW.md`: Channel Strategist (agent 6)

To merge by hand. Same format and status scale as the overview. Built from `src/paralax/agents/channel_strategist/playbook/SOURCES.md` (v1.0, accessed 9 Nov 2026). This agent's SOURCES.md already uses the overview's four statuses, so no mapping was needed. S22 (our own computations) is counted as primary, like the internal documents.

## Row for the Totals table

| Agent | primary | partial | secondary | not verified | Total |
|---|---:|---:|---:|---:|---:|
| Channel Strategist | 19 | 3 | 7 | 2 | 31 |

Shared with other agents (counted once per agent): S6 Instantly = Copywriter S17; S7 Belkins follow-up = Copywriter S19; S12 Gong executives = Copywriter S14 (cited from the Copywriter's read, not re-read); S13 Backlinko = Copywriter S11 and Person Profiler S17; S14 Cochrane review = Person Profiler S24; S20 ITA UAE guide = Copywriter S29 and Person Profiler S18; S29 LinkedIn User Agreement = Channel Operator S37 and Person Profiler S22. S4 is the Channel Operator's whole knowledge base (prices and limits reused, not duplicated).

## Section to add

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
