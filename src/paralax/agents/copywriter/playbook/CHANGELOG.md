# Copywriter playbook changelog

## v1.8 · 6 Dec 2026 · offer-led first messages, no opt-out line anywhere (owner, 6 Dec)

- **CW-070 (new).** About 65% of first messages lead with a company fact, the rest (and any with no measured finding) with the result sentence in our offer; they may end with "Happy to demo." instead of a question. Numbers still only from the offer. Never in a LinkedIn invite note. No campaign switch (owner: removed the same day).
- **Examples and test sets.** The "Reply STOP to opt out." line is removed from every example and test case (CW-024 already said no line since 16 Nov). Two bad examples no longer list the missing line as a fault.

## v1.7 · 30 Nov 2026 · shape, reader and sounding like a person (owner, 30 Nov)

Trigger: the owner judged the approval-stage samples as saying nothing interesting and sounding robotic; research note `docs/research/2026-11-29-copywriter-messaging-structures.md`. Applied: P1, P3, P5, P7, P8, P9 (P2, P4, P10 stay A/B tests for later; P6 not applied).

- **CW-066 (new).** The SOP shape stays the default; the writer may use another shape from `structures.<channel>` when the reader or the channel calls for it, with its reason recorded. Colleagues never get the same shape.
- **CW-067 (new).** Role lenses (`role_lenses`): finance, tech/IT, operations, sales, marketing, owner. Same facts, the reader's terms.
- **CW-068 (new, P3 + P5).** One observation and what it means in every first message; "the only option we found" told neutrally, never as a deficit (the Person Profiler now passes it on).
- **CW-069 (new, P8).** Structural robotic checks: audit-voice phrases, jargon, double asks, repeated words.
- **CW-020 reworded (P7).** Inclusion goes with the proof action, never as a stand-alone passive sentence.
- **CW-054 reworded (P9).** A LinkedIn note gives one specific reason to connect.
- **Examples (P1, P9).** good-08 no longer asks the inbox to pass the message on (it gives the research and teases the result, as CW-008 says); good-06 gives a reason to connect.
- **Test case cw-009 (P1, owner approved 30 Nov 2026).** Only its header comment changed ("ask for a forward" → the CW-008 v1.6 behaviour); its checks are unchanged.

## v1.6 · 14 Nov 2026 · company contacts get a real first message (owner, 14 Nov)

- **CW-008 rewritten (default).** A company-level contact (info@, a general WhatsApp line, a form) now gets the same kind of first message as anyone: what we measured, among how many peers, the company included, the result teased, one easy question. It no longer asks the reader to pass the message on or to name the right person or give another number. Finding contacts is the outreach system's job; the right person is asked for only in a later message, when there is no reply or the reply says this is the wrong department, and people in the wrong department usually name the right one themselves.
- Code (no rule change): the prompt now carries two good examples for the step and channel and a short quality bar, and a draft that fails a check gets two rewrites instead of one, the last with the exact facts it may cite. Examples that ask the reader to pass the message on are not shown.
- **CW-024 rewritten (owner decision 16 Nov 2026).** No opt-out or "Reply STOP" line on outgoing messages, so each message reads as a person writing. The owner accepted the compliance risk; it is one switch in the compliance pack (`opt_out.required`), which the Copywriter, the Conversation Manager's replies and send gate 8 all follow. A refusal in a reply is still honoured at once on every channel.

## v1.5 · 10 Nov 2026 · say the mystery-shop enquiry was ours (owner, 10 Nov)

- **CW-065 (new, locked).** If a mystery-shop enquiry to a company ended with the truthful "I'm an AI assistant" answer, the first message to each person there says, in one fixed sentence right after the greeting, that the enquiry was ours. No date, number or result; not in a LinkedIn connection note (the first message after acceptance carries it). Enforced in code (the sentence is inserted if the writer leaves it out), checked by `self_check` and the hard check `mystery_shop_disclosed`; test case cw-046.

## v1.4 · 10 Nov 2026 · every wave has a message (owner, 10 Nov)

Waves 2 and 3 now get their own first message, written for the person's role, and the pipeline sends each wave on time. Every jab-1 rule is unchanged (no number, rank or verdict, no link, no meeting ask, one question, the opt-out line, every claim cited, unique within the company).

- **PLAYBOOK.md: four new rules (section 15), header v1.4.**
  - CW-061 · wave 2 managers (sales or showroom, finance, front desk or patient relations, generic manager): the operational moment we measured, the team's process against the peers, the effect on their own numbers described, never stated. Sources S3, S38, S4, S40, S5, S34; Buyer Mapper BM-004, BM-009.
  - CW-062 · wave 3 influencers and specialists (CRM or marketing, finance specialist or accountant, sales executive or consultant, generic specialist): day-to-day friction and what the fastest peers do or use, peer to peer, never a judgement of their work. Sources S3, S38, S22, S36, S34; Buyer Mapper BM-010.
  - CW-063 · no usable talking point (no card yet, none found, stale, the talking point's identity uncertain, unsourced, no stored record, personal): the company-level angle for the role, no personal line, and the reason recorded on the message, in the decision log, as the event `copywriter.personal_line_fallback` and in the message sample's details. Sources S21, S22, S34; Person Profiler PP-005, PP-020.
  - CW-064 · timing: W2 three working days after the company's first W1 send (no Saturday or Sunday, owner L3), W3 eight days after the W2 start, rolled off the weekend, only if nobody at the company replied; a reply anywhere holds every un-started wave (company lock). Each wave has its own batch, sample approval and gates. Sources S34, S29, S32; Buyer Mapper BM-013.
  - CW-006 gets a pointer line to CW-061..CW-064; the pre-send checklist gets item 9.
- **SOURCES.md: no new source.** The new rules reuse S3 and S38 (Challenger "tailor" to each stakeholder, the role-based messaging source), S4 and S40 (SPIN problem questions in the person's own area), S5 (Gap Selling current state), S21 and S22 (personalisation and reactance), S36 (foot-in-the-door), S29 and S32 (UAE working week) and S34 (internal: SOP waves, owner decisions of 10 Nov, the Buyer Mapper and Person Profiler playbooks). "Use:" lines updated; no status changed.
- **defaults.yaml:** `angles` (per wave and role: label, title_terms, area, area_terms, focus, question), `personalisation` (fallback on, reason recorded, identity confidence floor 0.7 = PP-005), and `sequence` timing keys `wave2_delay_unit: working_days`, `wave3_after_days_from_w2_start: 8`, `wave3_condition: no_reply_from_anyone`, `working_days`, `wave_timezone`, `wave_send_from`. `wave2_delay_days` stays 3. No locked value changed.
- **Code:** the information skill picks the angle (`choose_angle`) and records why a message is not personal (`personalisation_for`); talking points with `identity_uncertain` / low `identity_confidence`, or whose stored record expired, are cut; the writer prompt carries the angle; self-check `copy:role_angle_missing` and `copy:personal_line_without_talking_point`; `waves.py` holds the wave timing; the pipeline job `pipeline.next_wave` drafts W2 and W3.
- **Examples:** good g16 (wave 2 showroom manager, no talking point), g17 (wave 3 sales executive, stale talking point); bad b16 (wave 2 manager given the owner's rank angle), b17 (wave 3 with a personal line from an unconfirmed namesake).
- **Test set: five new cases, existing cases untouched.** cw-041 (W2 showroom manager, no talking point), cw-042 (W2 finance manager with a sourced talking point, email), cw-043 (W3 sales executive, stale talking point), cw-044 (W3 CRM specialist, identity-uncertain talking point, fourth message at the company), cw-045 (W2 practice manager, no card yet). New hard checks `wave_role_angle` and `personal_line_fallback_recorded` in `pass.yaml`; `rubric.yaml` role_relevance now lists CW-061..CW-063.

## Owner decision · 9 Nov 2026 · jab-1 rule kept (no version change)

The owner kept the jab-1 rule (no number, rank or verdict in message 1: the curiosity gap) after seeing the Day-2 samples (docs/decisions/2026-11-09-owner-decisions.md, part 3, F1). Once there is live data, the Analyst may propose an A/B test of "the company's own figure in message 1" through Gate 4. No rule, default, lock or check changed.

## v1.3 · 9 Nov 2026 · second source pass: the authors' own complete texts
No rule text, default, lock or check changed. Only sources, five "Why" lines and the playbook header changed. `defaults.yaml`, `testset/rubric.yaml` and `testset/pass.yaml` are unchanged.

- **SOURCES.md: 8 new sources (S44–S51), no renumbering.** All primary (complete texts by a book author, or for S45 by a researcher behind the study the book reports):
  - S44 Cialdini, US House testimony 2007 (social norms; warning against calling a bad habit common)
  - S45 Nadler & Shestowsky 2006, book chapter (the email-negotiation rapport studies behind Cialdini's liking example)
  - S46 Dixon, JOLT webinar deck, Feb 2023 (all JOLT figures; third-party file host noted)
  - S47 Dixon & McKenna, Tethr Q&A, Aug 2022 (read via Internet Archive)
  - S48 Keenan, full podcast transcript, RevPartners 2023
  - S49 Keenan, "Gap Selling vs. SPIN Selling", 2026
  - S50 Voss, "How Expert Negotiators Use 'No' to Close", 2019
  - S51 Voss, "The Magic Label: 'Have You Given Up On ___?'", 2025
- **Claims now verified (in the authors' own texts):**
  - JOLT 84%: re-making the case for change to an indecisive buyer "backfires 84% of the time" (S46).
  - JOLT 31% vs 6%: win rates with highly indecisive buyers, JOLT sellers vs core performers (S46). Also 56% vs 44% (indecision vs status quo share of no-decision losses), 26% vs 59% overall win rates, 2.5M calls, 40–60% lost to no decision (S46).
  - Liking, direction only: a brief personal exchange before an email negotiation cut impasses (6% vs 29%; about 9% vs nearly 40%) (S45).
  - Unity, indirectly: same-school pairs did as well without the personal exchange (S45). Cialdini's own Unity text was not found.
  - Social proof: confirmed again in Cialdini's own words (S44).
  - Gap Selling current state: environment ("physical and literal"), problem, impact and root cause, in Keenan's words (S48); future state minus current state is the gap; no recommendation before diagnosis (S48, S49).
  - No-oriented questions: now in Voss's own bylined texts, not only instructors' (S50, S51).
- **Claims corrected or narrowed:**
  - CW-043: v1.1 said "high performers" won 31% vs 6% with deeply indecisive buyers. Dixon's deck labels the groups JOLT sellers (31%) and core performers (6%). Why line now says so, marked "v1.3: corrected".
  - S2 liking: the 90% vs 55% figure on Cialdini's company page could not be matched in any text read; S45 gives different numbers for the same direction. The figure stays unverified and must not be quoted (no rule used it).
  - S5: "emotion" as a fifth current-state element is not named by Keenan in S48 or S49; it stays secondary. "Situation" is the summaries' word; Keenan says "physical and literal".
  - S7: the 87% (opportunities with moderate or high indecision) is not in any author text read; Lenny's Podcast show notes attach 87% to a different claim. Stays secondary-only; no rule uses it.
  - S44's towel figure (+34%) is from a pre-publication manuscript; quote the published S35 figures instead.
- **PLAYBOOK.md: "Why" lines changed.** CW-034 (adds the 56%/44% split and states what backfired 84% of the time), CW-035 (adds Cialdini's warning, "v1.3: added from S44"), CW-039 (adds S45 figures), CW-043 (corrected, see above), CW-044 (Voss's own words; our engagement condition stays).
- **PLAYBOOK.md: new source ids on `- Source:` lines.**
  - CW-009 +S45
  - CW-015 +S48
  - CW-023 +S50
  - CW-033 +S46
  - CW-034 +S46, S47
  - CW-035 +S44
  - CW-039 +S45
  - CW-042 +S48, S49
  - CW-043 +S46, S47
  - CW-044 +S50, S51
- **PLAYBOOK.md: header.** It now reads v1.3, with sources [S1]…[S51].
- **Statuses:** no existing source changed status. All six book entries (S2, S3, S4, S5, S7, S10) stay **partial** because no book text was read; S39 stays secondary and S42 partial (HBR bodies still paywalled).
- **Still unverified (would need the books):**
  - Rackham: "implication questions are the strongest predictor" (no Rackham text found; Keenan's "four times more" attribution in S49 is secondary).
  - Cialdini: the authority example (estate agency +20% / +15%), the liking figure 90% vs 55%, and Unity in his own complete words.
  - JOLT 87%.
  - Gap Selling's "emotion" element.
  - No new Dixon & Adamson text on *The Challenger Sale* was found.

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
