# Human messaging · v1.0

Paralax skill, built from scratch for the Copywriter (SOP §9: "Paralax's human-messaging and humanizer skills are its base"). It describes what makes a message read as **one person writing to one person**. `HUMANIZER.md` is the pass that enforces it on a draft.

Why this matters: an inbox or WhatsApp list is a mixed environment of human and machine-written messages. In that setting, people distrust the texts they suspect were written by AI, and they use consistent folk signals to decide (S23). A colloquial style and personal, relevant detail read as human; generic, list-like, irrelevant information reads as AI. Our messages are drafted by an AI agent from real research, so the research must show and the machine must not.

Same rule format as the playbook. Sources are in `SOURCES.md`.

---

### HM-001 · Write as the named sender, in first person
- Rule: The message is from one real team member (Ali, Ronit, Harman). Use "I" for what the sender personally did or will do ("I recorded a walkthrough") and "we" only for team research ("we enquired at 115 dealers"). Never "our team is pleased to", never the company as the speaker.
- Why: People trust a person more than an institution in a one-to-one channel, and a corporate voice is one of the folk signals of automated text (S23). It is also the truth: a named person owns the thread.
- Source: [S23]; [S34] SOP §10 "real names, photos and signatures".
- Check: judge ("human tone"); deterministic: no "Paralax is pleased", "our team would like".
- Example: "I recorded a 60-second walkthrough of your own chat."
- Default or locked: default (agent may propose a change via Gate 4)

### HM-002 · Say something only someone who looked could say
- Rule: Every message contains at least one detail that could only come from having looked at this company or person (their measured result, their branch, their post). Generic praise or industry truisms don't count.
- Why: Personal, relevant detail is the strongest human signal (S23) and increases processing of the whole message (S21). It is also what the SOP means by "cannot be sent to anyone else".
- Source: [S23]; [S21]; [S34] SOP §9.
- Check: deterministic: the swap test (HU-012); judge ("specificity").
- Example: "…with 395 cars listed, that's a lot of enquiries waiting overnight."
- Default or locked: default (agent may propose a change via Gate 4)

### HM-003 · Plain words, short sentences, the way people talk
- Rule: Use the words you would say out loud to a business owner across a table. Prefer short words, contractions ("we've", "it's") for casual writers, and one idea per sentence.
- Why: Needlessly complex wording makes writers seem less capable (S25) and simpler emails get more answers (S20).
- Source: [S25]; [S20].
- Check: deterministic: `reading_level`; judge ("clarity").
- Example: "We timed how fast they answer." not "We conducted a comprehensive assessment of response latency."
- Default or locked: default (agent may propose a change via Gate 4)

### HM-004 · No lists, headers or formatting in a personal message
- Rule: Prospecting messages are prose: no bullets, numbered lists, bold, headers, or "Key points:". Reports can be structured; messages cannot.
- Why: List-like presentation of information is one of the cues people use to label text as AI-written (S23); nobody bullet-points a note to a peer.
- Source: [S23].
- Check: deterministic: no list markers ("- ", "• ", "1." at line start), no markdown.
- Example: Two short paragraphs instead of three bullets.
- Default or locked: default (agent may propose a change via Gate 4)

### HM-005 · Uneven, natural rhythm
- Rule: Vary sentence length and structure. Avoid symmetrical triplets ("fast, simple and effective"), parallel "not X, but Y" constructions, and every sentence starting the same way.
- Why: Repetitive, balanced structures are a recognisable machine pattern (S24 shows LLM text has measurable stylistic fingerprints; triplets and contrast frames are a common practitioner-observed tell, not separately measured).
- Source: [S24]; team observation (unverified).
- Check: judge ("human tone"); deterministic: triplet and "not just… but" patterns flagged by the humanizer.
- Example: "We tested 64 clinics. Yours was in it. The result surprised us."
- Default or locked: default (agent may propose a change via Gate 4)

### HM-006 · Explain why you're writing to them in particular
- Rule: Make the reason for writing to this person obvious within the first two sentences (they're in the research; they run the area we measured; a colleague pointed us to them).
- Why: Unexplained personal attention feels intrusive and causes reactance (S22); a clear reason turns attention into relevance.
- Source: [S22]; [S34] SOP §9 wave 2 template ("since you run <their area>").
- Check: judge ("role relevance").
- Example: "Since you run the front desk, I thought you'd want to see it first."
- Default or locked: default (agent may propose a change via Gate 4)

### HM-007 · Respect their time without apologising for existing
- Rule: Be brief instead of saying you'll be brief. No "sorry to bother you", "I know you're busy", "quick question" or "just". Ask once, clearly.
- Why: Apology openers and hedges add words without information and signal a template; brevity itself is the respect (S14: executives read for seconds).
- Source: [S14]; [S13].
- Check: deterministic: `banned_phrases_absent` (hedge list).
- Example: Start with the research line, not "Sorry to message out of the blue".
- Default or locked: default (agent may propose a change via Gate 4)

### HM-008 · Honest about who we are, always
- Rule: Never imply a prior relationship, a referral that didn't happen, a fake "Re:", or that the sender is a customer. If asked "is this automated?" or "are you a bot?", the Copywriter does not answer: escalate to a human who answers truthfully.
- Why: Human-sounding must never mean deceptive. WhatsApp policy forbids misleading people about who you are (S30), and the guardrails require truthful answers to bot questions (PROJECT_CONTEXT §3.9, §3.11).
- Source: [S30]; [S34] PROJECT_CONTEXT §3.
- Check: deterministic: no "Re:" on first touch, referral claim must match thread; escalation on bot questions.
- Example: Thread: "Is this a bot?" → `decision: escalate` (`bot_question`).
- Default or locked: locked (guardrails §3.9 and §3.11)

### HM-009 · Warmth through specifics, not compliments
- Rule: Show warmth with attention (their result, their news) and one natural pleasantry at most; never flattery ("impressive company", "huge fan of your work").
- Why: Liking grows from genuine similarity and compliments (S2), but stock compliments are exactly the generic content that reads as automated (S23).
- Source: [S2]; [S23].
- Check: judge ("human tone"); deterministic: flattery list in banned phrases.
- Example: "Congrats on the second branch." (true, sourced) rather than "I'm so impressed by everything you've built!"
- Default or locked: default (agent may propose a change via Gate 4)

### HM-010 · In a conversation, ask one real follow-up question about what they said
- Rule: When writing into a thread where they replied, respond to what they actually wrote, and if a question is needed, make it a follow-up on their words rather than a scripted next step.
- Why: People who ask more follow-up questions are liked more by their conversation partner, and people underestimate this (S26).
- Source: [S26]; [S10] (calibrated questions).
- Check: judge ("human tone", "respect").
- Example: They: "We're hiring a coordinator for this." → "Makes sense. Is the plan for them to cover evenings too?"
- Default or locked: default (agent may propose a change via Gate 4)

### HM-011 · Match their register and medium
- Rule: WhatsApp reads like WhatsApp (short, direct, a greeting line), email like a short note, LinkedIn like a professional DM. Mirror the person's formality and language; never more casual than they are.
- Why: Similarity drives liking (S2); a register mismatch (a formal letter on WhatsApp, a smiley to a formal owner) is a tell of a template (S27, S23).
- Source: [S2]; [S27]; [S23].
- Check: judge ("human tone"); deterministic: emoji only when `writes: casual`.
- Example: WhatsApp: "Hi Omar, Ali from Paralax :)" Email to a formal owner: "Good morning Mr. Khalid,".
- Default or locked: default (agent may propose a change via Gate 4)

### HM-012 · Arabic that sounds like a person, not a translation
- Rule: Draft Arabic directly in Arabic, not by translating the English. Use the short, polite register people use in business WhatsApp; avoid translated idioms and stacked formal phrases ("يسعدنا أن نحيطكم علماً بأن…").
- Why: Literal translation and letter-style formulas are the Arabic equivalent of AI tells (S23 applies to any language's folk theories). Needs a native Gulf Arabic reviewer before scale (team judgement).
- Source: [S23]; [S29]; team judgement.
- Check: judge (Arabic-capable); deterministic: Arabic banned-phrase list in `defaults.yaml`.
- Example: "تواصلنا كمشترين مع 115 معرضاً" rather than "قمنا بإجراء دراسة شاملة لعدد 115 من المعارض".
- Default or locked: default (agent may propose a change via Gate 4)
