# Copywriter playbook changelog

## v1.2 · 9 Nov 2026 · owner decisions

- Conflict C6 (cold WhatsApp) resolved by the owner (risk accepted, decision B1; per-campaign switch). Arabic may be written and sent automatically (decision B4; switch `arabic_auto_send`). HBR lead-response figures stay banned from messages (decision A3).

## v1.1 · 9 Nov 2026 · source strengthening for the key sales and persuasion books
No rule text, default, lock or check changed. Only sources, three "Why" lines and the playbook header changed. `defaults.yaml`, `testset/rubric.yaml` and `testset/pass.yaml` still say v1.0 because nothing in them changed.

- **SOURCES.md: 9 new sources (S35–S43), no renumbering.** They are the authors' own publications or the original studies behind the book claims:
  - S35 Goldstein, Cialdini & Griskevicius 2008 (towel norms): primary
  - S36 Freedman & Fraser 1966 (foot-in-the-door): primary
  - S37 Strohmetz et al. 2002 (sweets and tips): primary
  - S38 CEB launch release for *The Challenger Sale*: primary, promotional
  - S39 Dixon & Adamson, HBR 2011: secondary, as the body was not readable
  - S40 Huthwaite whitepaper on the SPIN research: primary, vendor
  - S41 Keenan's A Sales Growth Company pages: primary
  - S42 Dixon & McKenna, HBR 2022: partial, opening only
  - S43 Voss, Black Swan Group 2022: primary
- **SOURCES.md: status changes.**
  - S5 (*Gap Selling*) moves from **secondary to partial** (the author's company pages S41 were read).
  - S2, S3, S4, S7 and S10 stay **partial**, because no book text was read. Each now carries a "v1.1 check" note saying which claims were confirmed and where.
  - S3: the 6,000-rep figure is no longer secondary (confirmed by S38). challengerinc.com is re-described as the company built on the research, now part of Richardson Sales Performance, not the authors' own company.
  - S2: the towel claim is restated as the most *situationally close* group (same room), not the most *similar* one. The mint figures are restated from the study (about +3%, +14%, +21%; the author's page says 23%).
  - S10: bylines added. The no-oriented article is by Black Swan instructors, not Voss.
  - "Sources tried but not accessible" now lists the paywalled author articles (Cialdini HBR 2001, SA Mind 2004, HBR 2011/2012/2022) and the blocked archive search.
- **PLAYBOOK.md: three "Why" lines corrected (rule text unchanged).** Each is marked "v1.1: corrected" in place.
  - CW-013 and CW-036: v1.0 said the "personalised" second mint gave the largest lift. The study (S37) tested an *unexpected, seemingly spontaneous* second sweet, not personalisation. The lines now say so, and keep personalisation as Cialdini's own advice (S2).
  - CW-037: v1.0 said people "who first agreed" to a small sign were about four times as likely to accept a big one. The study's 76% vs 17% (S36) counts everyone *asked* the small request. The line now says that.
- **PLAYBOOK.md: new source ids added to `- Source:` lines.**
  - CW-006 +S38
  - CW-008 +S36
  - CW-010 +S36, S37, S41
  - CW-013 +S37
  - CW-014 +S38, S37
  - CW-015 +S41
  - CW-035 +S35
  - CW-036 +S37
  - CW-037 +S36
  - CW-040 +S38
  - CW-041 +S40
  - CW-042 +S41
  - CW-043 +S42
  - CW-044 +S43
- **PLAYBOOK.md: header.** It now reads v1.1, with sources [S1]…[S43].
- **Still unverified:**
  - No book text of S2, S3, S4, S5, S7 or S10 was read.
  - The JOLT figures (87%, 84%, 31% vs 6%) rest on one interview's summary bullets.
  - "Implication questions are the strongest predictor" is still secondary and unused.
  - Cialdini's authority, liking (90% vs 55%) and Unity examples are on his company page only.
  - Gap Selling's five-part current state (situation/environment, problem, impact, root cause, emotion) appears only in summaries.
- **Other agents:** no other knowledge base cites these six books. Report Builder S8 (Schultz et al. 2007) has Cialdini as co-author but is a different source, so no other v1.1 was needed.

## v1.0 · 8 Nov 2026 · initial research sprint
- **PLAYBOOK.md**: 60 rules (CW-001 to CW-060) covering the information skill, the jab-jab-jab-right-hook sequence, first-message structure, subject lines, length and reading level, personalisation, persuasion mechanics (Cialdini, Challenger, SPIN, Gap Selling, JOLT, Voss, prospect theory), evidence and numbers, tone, channel specifics (email, WhatsApp, LinkedIn note and message), Arabic and Gulf etiquette, deviation proposals and escalation. Pre-send checklist and a table of eight research-vs-SOP conflicts (C1–C8) with proposed experiments.
- **HUMAN_MESSAGING.md** (new skill): 12 rules (HM-001 to HM-012) on writing as one person to one person.
- **HUMANIZER.md** (new skill): 13 rules (HU-001 to HU-013): checklist, rewrite rules, AI-tell phrase list (EN and AR).
- **SOURCES.md**: 34 sources (S1–S34) with URLs, what was taken, and verification status. HBR "Short Life of Online Sales Leads" numbers kept as unverified secondary and banned from messages.
- **defaults.yaml**: every default with its rule id; locked gate values listed for reference only.
- **examples/**: 15 good and 15 bad, across used-car dealers, dental clinics, real estate brokerages and a jewellery brand (accounting offer); email, WhatsApp, LinkedIn note and message; waves 1–2 (wave 3 in the test set); 3 Arabic good examples and 1 Arabic bad example. All good examples pass the deterministic checks; 13 of 15 bad examples are caught by deterministic checks, 2 (invented hook, stale finding) need the judge or the evaluation clock.
- **testset/**: 40 seed cases (5 Arabic), judge rubric with 7 weighted criteria plus decision quality, pass thresholds (hard checks 100%, judge mean ≥ 4.0, no case < 3).
- Open items for the owner: WhatsApp cold first touch vs WhatsApp's opt-in policy (C6); whether a LinkedIn connection note needs the opt-out line (C8); voice note as default jab 3 (C5); native Gulf Arabic review of CW-057, HM-012 and the Arabic phrase lists.
