# Copywriter playbook changelog

## v1.0 · 8 Nov 2026 · initial research sprint
- **PLAYBOOK.md**: 60 rules (CW-001 to CW-060) covering the information skill, the jab-jab-jab-right-hook sequence, first-message structure, subject lines, length and reading level, personalisation, persuasion mechanics (Cialdini, Challenger, SPIN, Gap Selling, JOLT, Voss, prospect theory), evidence and numbers, tone, channel specifics (email, WhatsApp, LinkedIn note and message), Arabic and Gulf etiquette, deviation proposals and escalation. Pre-send checklist and a table of eight research-vs-SOP conflicts (C1–C8) with proposed experiments.
- **HUMAN_MESSAGING.md** (new skill): 12 rules (HM-001 to HM-012) on writing as one person to one person.
- **HUMANIZER.md** (new skill): 13 rules (HU-001 to HU-013): checklist, rewrite rules, AI-tell phrase list (EN and AR).
- **SOURCES.md**: 34 sources (S1–S34) with URLs, what was taken, and verification status. HBR "Short Life of Online Sales Leads" numbers kept as unverified secondary and banned from messages.
- **defaults.yaml**: every default with its rule id; locked gate values listed for reference only.
- **examples/**: 15 good and 15 bad, across used-car dealers, dental clinics, real estate brokerages and a jewellery brand (accounting offer); email, WhatsApp, LinkedIn note and message; waves 1–2 (wave 3 in the test set); 3 Arabic good examples and 1 Arabic bad example. All good examples pass the deterministic checks; 13 of 15 bad examples are caught by deterministic checks, 2 (invented hook, stale finding) need the judge or the evaluation clock.
- **testset/**: 40 seed cases (5 Arabic), judge rubric with 7 weighted criteria plus decision quality, pass thresholds (hard checks 100%, judge mean ≥ 4.0, no case < 3).
- Open items for the owner: WhatsApp cold first touch vs WhatsApp's opt-in policy (C6); whether a LinkedIn connection note needs the opt-out line (C8); voice note as default jab 3 (C5); native Gulf Arabic review of CW-057, HM-012 and the Arabic phrase lists.
