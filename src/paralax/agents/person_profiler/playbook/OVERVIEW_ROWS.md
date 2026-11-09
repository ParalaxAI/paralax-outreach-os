# Rows for `docs/research/SOURCES_OVERVIEW.md`: Person Profiler (agent 8)

To merge by hand. Same format and status scale as the overview. Built from `src/paralax/agents/person_profiler/playbook/SOURCES.md` (v1.0, accessed 9 Nov 2026). This agent's SOURCES.md already uses the overview's four statuses; the one mapping decision is S21 (secondary for the consent exceptions, not verified for the executive regulations), counted as **not verified**, the weaker status.

## Row for the Totals table

| Agent | primary | partial | secondary | not verified | Total |
|---|---:|---:|---:|---:|---:|
| Person Profiler | 10 | 7 | 5 | 2 | 24 |

Shared with other agents (counted once per agent): S6 Sahni et al. = Copywriter S21; S7 White et al. = Copywriter S22 (Copywriter: partial; here secondary, because only the index record and a search summary were read this time); S17 Backlinko = Copywriter S11; S18 ITA UAE guide = Copywriter S29; S22 LinkedIn User Agreement = Channel Operator S37.

## Section to add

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
