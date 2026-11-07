# Humanizer pass · v1.0

Paralax skill, built from scratch. Runs on every draft after the sales-copy skill and before the pre-send checklist. Goal: remove everything that makes the message read as machine-written or mass-sent, without changing a single fact.

The pass has three parts: (A) the checklist, (B) rewrite rules, (C) the AI-tell phrase list. The deterministic parts (lists, counts, regexes) run in code; the judgement parts run as an LLM judge with the "human tone" criterion of `testset/rubric.yaml`.

**The humanizer never adds facts.** If a rewrite would need a detail that is not in the record, it cuts instead (CW-001).

Basis: people distrust messages they suspect are AI-written when they can't tell which is which, and they use consistent cues to decide (S23); LLM text has a measurable vocabulary fingerprint (S24); needless complexity and stock phrasing make writers seem less capable (S25); buzzwords and pitching reduce replies (S13, S14).

---

## A. Checklist

### HU-001 · Read it as the recipient, on a phone, in five seconds
- Rule: Before anything else, read the draft as the recipient would: first line only, on a phone lock screen. If the first line doesn't say who is writing and why it's about them, rewrite the opening.
- Why: Executives decide in seconds whether to read (S14); the preview line is the whole first impression.
- Source: [S14]; [S23].
- Check: judge ("clarity"); deterministic: first 90 characters contain the sender name or the company name.
- Example: Preview "Hi Feras, Ali from Paralax :) We enquired as buyers at 115 dealers…" passes; "I hope this message finds you well" fails.
- Default or locked: default (agent may propose a change via Gate 4)

### HU-002 · Remove every AI-tell phrase
- Rule: Delete or replace every phrase in section C and `defaults.yaml` (`content.banned_phrases`, `humanizer.ai_tells`). Replace with nothing where possible.
- Why: These phrases are the folk evidence people use to label text as AI (S23); several are statistically over-used by LLMs (S24).
- Source: [S23]; [S24].
- Check: deterministic: `banned_phrases_absent`.
- Example: "I wanted to reach out because we recently conducted…" → "We enquired as buyers at…"
- Default or locked: default (list additions via Gate 4)

### HU-003 · No list structure, no markup, no emoji clusters
- Rule: Remove bullets, numbering, bold, headers, colons introducing lists, and more than one emoji. The only emoji allowed is the SOP's ":)" (or one simple smiley) for casual writers in chat.
- Why: List-like structure reads as AI (S23); emoji clusters read as marketing and cost perceived competence (S27).
- Source: [S23]; [S27].
- Check: deterministic: no list markers or markdown; emoji count ≤ 1 and 0 when `writes: formal`.
- Example: "Here's what we found:\n• …" → one plain sentence.
- Default or locked: default (agent may propose a change via Gate 4)

### HU-004 · Punctuation a person would type
- Rule: No em dashes (use a comma or a full stop), no semicolons in chat, at most one exclamation mark per message and none in the first line, no ellipses for drama, straight quotes are fine.
- Why: Heavy em-dash use and theatrical punctuation are widely cited cues of machine text (practitioner observation; not separately measured, so this rule is a default to keep under review).
- Source: team observation, unverified; consistent with [S23] folk-theory finding.
- Check: deterministic: count of "—" == 0; "!" ≤ 1.
- Example: "Your result surprised us — want to see it?" → "Your result surprised us. Want to see it?"
- Default or locked: default (agent may propose a change via Gate 4)

### HU-005 · One idea, one question, one ask
- Rule: Check there is one main point, exactly one question at the end, and no stacked rhetorical questions ("Struggling with leads? Want more sales?").
- Why: Stacked rhetorical questions are a template signature, and one question keeps the reply easy (S20, CW-023).
- Source: [S20]; [S34] SOP §9 checklist.
- Check: deterministic: `single_question_at_end`.
- Example: Two questions → keep the one that leads to the reply we want.
- Default or locked: default (agent may propose a change via Gate 4)

## B. Rewrite rules

### HU-006 · Replace AI vocabulary with plain words
- Rule: Replace LLM-favoured words with ordinary ones: delve → look at; showcase → show; underscore → shows; leverage → use; utilise → use; comprehensive → full (or cut); crucial/pivotal → important (or cut); enhance → improve; insights → what we found; additionally → also; notably → (cut); robust, seamless, cutting-edge, innovative → (cut).
- Why: These words jumped in frequency after LLMs arrived (S24: delves ×28, underscores ×13.8, showcasing ×10.7 in 2024 abstracts) and readers notice them.
- Source: [S24]; [S25].
- Check: deterministic: `humanizer.ai_tells` word list.
- Example: "These insights underscore a crucial opportunity" → "Here's what we found."
- Default or locked: default (agent may propose a change via Gate 4)

### HU-007 · Cut the warm-up and the wrap-up
- Rule: Delete opening sentences that carry no information ("Hope you're well", "I came across your profile", "My name is…" when the greeting already says it) and closing filler ("Looking forward to hearing from you", "Let me know if you have any questions", "Feel free to reach out"). The question is the close.
- Why: Filler adds words, lowers specificity, and is the most recognisable template signature (S23, S13).
- Source: [S23]; [S13].
- Check: deterministic: banned phrases; judge.
- Example: Remove "Looking forward to your thoughts!" after "Want to see where you rank?".
- Default or locked: default (agent may propose a change via Gate 4)

### HU-008 · Turn abstractions into the specific fact
- Rule: Wherever the draft says something abstract ("response times", "customer experience", "growth opportunities"), replace it with the concrete finding or cut it ("first human reply after 12.5 hours").
- Why: Specific detail is what reads as human and what creates the curiosity gap (S23, S1).
- Source: [S23]; [S1].
- Check: judge ("specificity").
- Example: "We analysed customer experience across the market" → "We booked as new patients at 64 clinics and timed the replies."
- Default or locked: default (agent may propose a change via Gate 4)

### HU-009 · Break the template symmetry
- Rule: If two sentences start the same way, or the message follows the exact visual shape of other messages in the batch, change the order or the opening (within the approved variant). Use the person's hook or role to vary it.
- Why: Messages in the same batch that look identical expose the mass send (CW-007); uniform structure is a machine tell (S24).
- Source: [S24]; [S34] SOP §9 "no two messages alike".
- Check: deterministic: `unique_within_company`; batch-level similarity flag.
- Example: Three people at one company get three different openings.
- Default or locked: default (agent may propose a change via Gate 4)

### HU-010 · Contractions and natural connectors for casual writers
- Rule: For casual writers, use contractions (we've, it's, you're) and simple connectors (so, but, and) instead of formal ones (therefore, however, furthermore, moreover). For formal writers, keep full forms but still drop "furthermore/moreover".
- Why: A colloquial style is read as human (S23); formal connectors are over-represented in LLM prose (S24 lists "additionally", "particularly").
- Source: [S23]; [S24].
- Check: deterministic: formal-connector list; judge.
- Example: "Furthermore, we observed…" → "We also saw…"
- Default or locked: default (agent may propose a change via Gate 4)

### HU-011 · Read it aloud; if you wouldn't say it, rewrite it
- Rule: Read the message as if saying it on a voice note to the person. Any sentence you wouldn't say out loud to a business owner gets rewritten or cut.
- Why: The spoken test catches stiffness, jargon and AI phrasing that rule lists miss (S25 fluency).
- Source: [S25]; team practice.
- Check: judge ("human tone").
- Example: "We would be delighted to share our findings at your earliest convenience" → "Want me to send it?"
- Default or locked: default (agent may propose a change via Gate 4)

### HU-012 · The swap test
- Rule: Mentally replace the company and person with another prospect from the same campaign. If the message still works, it isn't personal enough: add the specific finding, hook or role angle, or rewrite.
- Why: The SOP requires every message to be built so it "cannot be sent to anyone else"; this is the fastest way to check it.
- Source: [S34] SOP §9.
- Check: judge ("specificity"); deterministic proxy: body contains the company name plus at least one finding- or card-derived token.
- Example: "We help dealers respond faster. Interested?" fails; "We enquired at 115 dealers, Falcons GT included" passes only with the name; adding the role angle makes it personal.
- Default or locked: default (agent may propose a change via Gate 4)

### HU-013 · Facts are frozen
- Rule: The humanizer may reorder, shorten and reword, but must not change any number, name, finding, or claim mapping. After the pass, rerun `numbers_traced`, `names_correct` and `opt_out_line`.
- Why: Humanizing must never introduce an error into evidence-only copy (CW-045).
- Source: [S34] PROJECT_CONTEXT §3.4.
- Check: deterministic: claims list identical before and after the pass.
- Example: "12.5 hours" must not become "half a day".
- Default or locked: locked (Gate 3 · Evidence)

---

## C. AI-tell phrases to remove (seed list)

English openers: "I hope this message finds you well", "I hope you're doing well", "I hope this email finds you", "I wanted to reach out", "I'm reaching out because", "I came across your profile", "I came across your company", "Allow me to introduce", "My name is … and I", "Quick question", "Sorry to bother you", "I know you're busy".

English body words (S24 and common sales-AI tells): delve, delving, showcase, underscore, leverage, utilise/utilize, comprehensive, crucial, pivotal, intricate, meticulous, notably, additionally, furthermore, moreover, robust, seamless, seamlessly, cutting-edge, state-of-the-art, innovative, game-changer, game-changing, revolutionise/revolutionize, transform your, unlock, elevate, empower, supercharge, streamline, synergy, best-in-class, world-class, AI-powered, all-in-one, end-to-end solution, in today's fast-paced, in the ever-evolving, landscape, realm, tapestry, navigate the complexities, at the end of the day, it's not just X, it's Y, not only… but also.

English closers: "Looking forward to hearing from you", "Let me know if you have any questions", "Feel free to reach out", "Don't hesitate to contact me", "Just following up", "Just checking in", "Bumping this", "Circling back", "Touching base", "Thoughts?" (as a whole sentence), "Act now", "Don't miss out", "Limited time".

Arabic stock phrases to avoid in WhatsApp and short emails (team judgement, review with a native speaker): "تحية طيبة وبعد" (letter formula, out of place in chat), "يسعدنا أن نحيطكم علماً", "نود أن نعلمكم", "في عالم اليوم سريع التطور", "حلول مبتكرة ومتكاملة", "نقلة نوعية", "لا تفوّت الفرصة", "عرض لفترة محدودة", "نتطلع إلى ردكم الكريم" (as a closer in chat).

The authoritative machine-readable lists live in `defaults.yaml` (`content.banned_phrases`, `content.banned_phrases_ar`, `humanizer.ai_tells`). Add to them when the Analyst finds a phrase in low-reply variants.
