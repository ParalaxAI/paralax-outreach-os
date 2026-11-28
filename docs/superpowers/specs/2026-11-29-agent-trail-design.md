# Agent trail: what each agent did, and why (design, 29 Nov 2026)

Status: draft for the owner's approval. Project 2 of 4. The other three are:
- Project 3: steering that changes work, including code-made choices and current work.
- Project 4: Copywriter retraining from `docs/research/2026-11-29-copywriter-messaging-structures.md`.
- The Copywriter source research, which is already done.

## 1. Intent

When the owner opens an agent's panel on Home, they can see what that agent did and why, company by company. That covers:
- every place it went (a site, a map search, a review scrape, a contact lookup);
- every AI judgement it made;
- every step it deliberately skipped;
- what each output was based on: the facts, the rule or framework, the intent, and the owner's instructions in force.

The owner's words: "I don't want to see anything false or random over here, I want true facts only."

**Why.** The owner cannot trust or steer agents they cannot see. Today:
- the panel shows *what* happened (a live feed of URLs, kept for 7 days) but never *why*;
- outputs link to facts, but rules appear only as codes ("CW-011") folded into free text.

This trail is also how the owner will judge whether projects 3 and 4 worked: were instructions obeyed, and did the messages improve.

## 2. Goals, non-goals, anti-goals

**Goals**
- Every step an agent takes in a live or testing-mode job is stored with its real cause at the moment it happens.
- Every cause is a **reference to something that exists**:
  - an approved research-plan entry
  - a playbook rule in the agent's active playbook version
  - an owner note
  - a stored finding
  - a `defaults.yaml` key
  - a campaign option
  - an approved Gate 4 decision
  - the pipeline step that queued the job
  - the AI's own stated reason, quoted verbatim
- References are validated when written. The page can only render references that resolved.
- Every output has a "based on" record linking it to the steps, facts, rules and notes behind it, plus its intent.
- Grouped per company (then per person, where the agent works on people), per campaign, newest first.
- A small live strip on top, using the existing activity lines.
- The same trail is reachable from the company's page.
- Old work shows only what was recorded then, and says plainly that no reason was recorded.

**Non-goals**
- Storing prompts. CLAUDE.md says prompts are never logged, and that rule stays.
- Changing what any agent does. This project records; it does not alter behaviour.
- Making instructions enforceable in code. That is project 3. The "Tell X about this" button here only opens the chat with context attached.
- Retraining the Copywriter (project 4).

**Anti-goals (a failure even if it "works")**
- **Any reason the system cannot prove.** That includes:
  - a reason written after the fact;
  - a reason invented by an AI from logs;
  - a rule id that isn't in that playbook version;
  - a "because of your instruction" when the instruction was only *given* to the AI, not enforced.
- **Presenting the AI's own reason as fact.** It is always labelled "<Agent>'s own reason" and quoted.
- **Personal data in the trail beyond what the output itself holds.** Phone numbers and emails are masked as the activity feed masks them today. Erasure removes the person's steps.
- **A trail failure stopping an agent's work** (see §6.4).

## 3. Constraints

- The orchestrator is the single writer. Agents never write: they return results, and `apply_result` writes them inside the job transaction.
- `dry_run` writes nothing.
- SQLite now, Postgres on the server. Use SQLAlchemy only, plus an Alembic migration, and keep `alembic check` clean.
- Locked rules and the guardrail suite stay as they are.
- **Never change test cases or test data to make a case pass.** Agent testsets use `FakeLLM` canned responses validated by `extra="forbid"` schemas, so any new AI schema field must be **optional with a default**. Existing canned responses then still validate unchanged.
- Agent code changes are not knowledge-base changes and do not create a new playbook version. Changes to `playbook/`, `defaults.yaml`, `examples/` or `testset/` would, so this project avoids them.
- CSP is `'self'` only: no inline scripts or styles, and no CDNs.
- Business logic goes in `services/`, not in routes.
- Lines are written to the live feed while a job runs, in a separate transaction (and a sibling DB file on SQLite). That stays as is for the live strip.

## 4. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | **Record the cause at the moment of each step.** The agent sets the cause; the wrapper attaches it to each adapter call; references are validated on write. | True by construction. Touches all 11 registered agents. Biggest effort. | **Chosen by the owner** |
| B | An AI explains steps afterwards from the logs. | Cheap, but it produces plausible reasons that were never the cause. | Rejected: breaks "true facts only" |
| C | Show only what is recorded today, in plain words. | True and quick, but most steps (e.g. the booking.com read) would have no why. | Rejected: misses the main ask |

## 5. What the owner sees

Office panel for an agent. A new card, "What <Name> did and why", sits under the live feed:

```
Proxy Researcher · Priya                     [live: reading booking.com/hotel/… now]
Campaign: UAE hotels ▾      Search a company…
 ▾ Atlantis The Palm                                done 28 Nov · 6 steps
    1. Read booking.com/hotel/atlantis   why: approved research plan (v2), method
       "reviews": "guest reviews mention reply speed"
    2. Read atlantis.com/contact         why: rule PR-021 "…" (source: [S3] …)
    3. Skipped tripadvisor.com           why: setting methods.enabled.tripadvisor = off
    4. AI: coded 25 reviews by aspect    Priya's own reason: "…"   (quoted)
       instructions given to the AI: "don't use TripAdvisor" (27 Nov)
    → Output: 3 facts stored
       based on: steps 1–2 · rule PR-014 · intent: measure how fast they answer
       [Tell Priya something about this]
 ▸ Jumeirah Beach Hotel                             done 28 Nov · 4 steps
```

- **A rule** shows its title, plus its Source line resolved against that agent's `SOURCES.md` ids. Clicking it opens the rule text from that playbook version.
- **A plan entry** links to the approved research plan.
- **A note** shows its text and date, plus "withdrawn" if it has since been withdrawn.
- **A finding** links to the finding and its source URL.
- **A setting** shows the key and its value at that time.
- **A step with no recorded cause** shows "No reason recorded" in muted text, and nothing else.
- **Work from before the release** shows the facts and rule titles already stored, with one line: "Reasons were not recorded for work done before <release date>."
- **The company page** (Research → company) gets a "How the agents worked on this company" section showing the same trail across agents.

Grouping by unit of work:

| Agent | Grouping |
|---|---|
| Market Mapper | campaign, then each company it added or skipped |
| Qualifier, Proxy Researcher, Buyer Mapper, Contact Finder, Person Profiler | company (Contact Finder and Person Profiler: then person) |
| Report Builder | company (one report each) |
| Channel Strategist, Copywriter | company, then person |
| Conversation Manager | company, then person, then reply |
| Analyst | campaign, per review |

## 6. How it works

### 6.1 Data

Two new tables in the main database. Rows are written by `apply_result` inside the job transaction, as part of the `AgentResult`.

**`trail_steps`**
- Keys: `id, job_id, agent, campaign_id, company_id, lead_id, seq, at, playbook_version_id`.
- `kind`: `read | search | lookup | check | ai | skip | send | decide`.
- `target`: a URL, query or masked contact, at most 1000 characters.
- `outcome`: `done | skipped | failed`, plus a short `detail`.
- `causes`: a JSON list of `{type, ref, quote?}`. `type` is one of `plan_entry | rule | note | finding | setting | campaign_option | decision | pipeline | ai_reason`. `ref` is the id. `quote` is set only for `ai_reason`, with the AI's words verbatim, at most 500 characters.
- `notes_given`: the owner-note ids that were in that AI call's prompt (AI steps only).

**`trail_outputs`**
- `id, job_id, agent, campaign_id, company_id, lead_id`.
- `output_type`: `industry | company | finding | score | report | person | contact_point | person_card | sequence | message | classification | reply | review`.
- `output_id`.
- `intent`.
- `based_on`: a JSON list of `{type, ref}`, where `type` is a cause type or `step`.

**Intent** is never free AI text. It comes from one of:
- the research-plan entry's `role`/`reason`, for the Proxy Researcher;
- a fixed sentence per agent and output type, written in that agent's code next to its registration (e.g. Qualifier score: "judge size and buying intent from public signals");
- the Copywriter's `step` and `angle`, which are recorded as they are today.

### 6.2 Capturing the cause

- `AgentContext` gets `ctx.trail`, a per-job recorder with:
  - `with ctx.trail.because(*causes): ...`, which sets the current causes;
  - `ctx.trail.skip(target, *causes, detail=)`;
  - `ctx.trail.output(type, id, intent, based_on)`.
- The existing `ActivityAdapters`/`_Logged` wrapper also appends a step for every adapter call, with the causes in effect. A call made outside any `because()` block is stored with empty causes and renders as "No reason recorded".
- `SteeredLLM` records one `ai` step per `complete_json` call: the task words, the note ids it injected, and the AI's stated reason taken from a named field of the reply. The fields per task are:

  | Task | Reason field | Status |
  |---|---|---|
  | `market_mapper.industries` | `reason` | exists |
  | `qualifier.classify_offer`, `qualifier.judge_signals`, `qualifier.draft_criteria` | `how_judged` | exists |
  | `qualifier.judge_fit` | `why` | exists |
  | `proxy_researcher.research_plan` | `reason` | exists |
  | `conversation_manager.classify` | `reasoning` | exists |
  | `qualifier.extract_signals`, `buyer_mapper.extract_people`, `proxy_researcher.review_aspects`, `copywriter.write` / `rewrite` / `humanize`, `conversation_manager.draft.*` | `why` | to add: optional, default `""` |

  An empty reason stores no `ai_reason` cause.
- **Calls that bypass the wrapper today** go through `ctx.trail` explicitly:
  - direct `get_adapter(...)` calls: the Apify fallback readers in buyer_mapper, contact_finder and person_profiler, and `whatsapp_check` in the WhatsApp enquiry;
  - `whatsapp_sender`.
- **Research-plan entries** get a stable ref, `"<research_plan_id>:<method>"`. Methods are unique within a plan. The Proxy Researcher wraps each method run in `because(plan_entry)` when it runs from an approved plan. Otherwise it uses `setting methods.enabled.<m>` or the approving decision.
- **Rules** come from what the code already knows:
  - the `rule_ids` already passed to `LoggedDecision`;
  - the hard-coded `rule=` values in skip logs (contact_finder `env.log`, proxy_researcher `methods_out.skipped`, market_mapper dedupe rejects);
  - rules the AI returned in `rule_ids`, kept only if they validate (§6.3).
- **Existing per-call logs** become trail steps instead of staying only in the job output: the `run_log` in market_mapper, qualifier and contact_finder, and `methods_out` in proxy_researcher.

### 6.3 Validation: "true facts only"

`services/trail.py: validate(session, cause, playbook_version)` runs for every cause before the row is written. It checks:

| Cause type | Must be true |
|---|---|
| `rule` | The id is a rule block in that agent's PLAYBOOK at the job's `playbook_version_id` (parsed with `agents/knowledge.py`) |
| `plan_entry` | The plan exists, was approved before the step, and contains the method |
| `note` | The note exists for this agent (or all agents), and was active at the step's time |
| `finding` | The finding exists and belongs to this company (or campaign) |
| `setting` | The key exists in the effective defaults; the value at the time is stored with it |
| `campaign_option` | The option exists on the campaign |
| `decision` | The Decision exists and is approved |
| `pipeline` | The job kind or step name is in the pipeline map |
| `ai_reason` | The quote is non-empty and is a substring of the AI's actual reply |

- A cause that fails is **dropped, never shown**.
- A `trail.invalid_cause` event records the agent, type and ref, and the Agents page counts these per agent so a bug is visible.
- The rendering layer shows only stored causes and resolves each one again at display time. If the thing it points to is gone (e.g. an erased finding), it shows "(no longer available)", never a guess.

### 6.4 Failure handling

- A trail write is part of the job's result. If building trail rows raises, the error is logged, a `trail.write_failed` event is recorded, and the job's real output is still applied: losing a trail never loses or changes the work.
- No step is ever written with a fabricated cause to "fill a gap".

### 6.5 Retention and privacy

- Trail rows live as long as their output and campaign, and follow the existing 6-month retention job.
- Erasure (`services/erasure.py`) deletes the trail steps and outputs for the erased lead or person, and masks targets that contain their contact details.
- Targets are masked with the same helpers the activity feed uses (`_mask_number`, `_email_domain`).

### 6.6 Live strip

- It stays on the existing `ActivityLine` feed (`/activity` polling), filtered to the agent and campaign, showing the current step.
- No change to the 7-day pruning: the durable record is `trail_steps`.

### 6.7 "Tell <Agent> something about this"

- It opens the agent's chat with a context chip: company and, optionally, the step or output. `agent_chat` gets an optional `context` with `{company_id, step_id?, output_id?}`, added to the chat reply prompt as plain facts.
- What the agent can then *do* with it is unchanged in this project.

## 7. Order of work, decided

1. Tables, migration, recorder, validator and rendering service. Panel card plus company-page section. Old-work fallback.
2. Proxy Researcher, Market Mapper and Qualifier: the agents that visit sites. These come first because they carry the owner's booking.com example.
3. Buyer Mapper, Contact Finder, Person Profiler.
4. Copywriter, Conversation Manager, Channel Strategist, Report Builder, Analyst.
5. The "Tell X" context chip.

Each step ships on its own with tests and green CI.

## 8. Testing

- **Guardrail test (new, `tests/guardrails/test_trail_truth.py`):**
  - a cause with a made-up rule id, an unapproved plan, a withdrawn note, another company's finding, or an AI quote not in the reply is never stored;
  - the panel never renders a reason that is not a stored, resolving cause.
- **Per agent:** run the agent's existing `tests/agents/<name>/world.py` scenario and assert:
  - every adapter call produced a trail step;
  - each step's causes validate;
  - known code paths (plan-driven methods, skips with rules) carry the expected cause type.
- **Coverage report:** the share of steps with at least one cause, per agent. It is shown on the Agents page and is not a pass/fail gate, so "No reason recorded" stays honest rather than hidden.
- **Dry run** writes no trail rows. **Erasure** removes them.
- **Web tests:** the panel card, the company-page section, the old-work fallback line, and masking.

## 9. Settled after the builder check (designer's calls; the owner may override)

1. **Failed, retried and resumed runs are recorded.**
   - A job's steps are buffered in `ctx.trail`.
   - When the job succeeds, they are written after the persist hook, with output ids mapped back from the agent's own refs.
   - When it raises, the handler writes the buffered steps in their own short transaction after the job's transaction has ended. That is the same pattern as the activity lines, so on SQLite it opens nothing while the job's write lock is held.
   - Every step carries an `attempt` number. A job resumed after a Gate 4 decision shows as a new attempt, never as a merged duplicate.
2. **Code-checked conditions are causes.**
   - Add the cause type `condition`: a fixed sentence registered in the agent's code under an id. Examples:
     - `pr.no_place_id`: "the company has no Google place id"
     - `pr.plan_pending`: "research plan v{n} is not approved yet"
   - It is true because the code checked it at that moment.
   - The `decision` cause type accepts any status and shows that status ("decision X was rejected"). Validation checks that the condition id is registered, and that the decision exists with that status at that time.
3. **Playbook text is snapshotted.**
   - When a playbook version is registered, its rule blocks (id, title, rule, why, source) and `SOURCES.md` entries are stored in a new `playbook_snapshots` table keyed by version.
   - Validation and display both use the job's version, so a rule shown for old work is the rule as it was then.
   - Versions registered before this ships have no snapshot. Their rule causes show the id and current title, marked "text from the current playbook".
4. **Personal data.**
   - Steps carry `person_id` once a person exists.
   - A target that identifies an individual before any `Person` row exists (a LinkedIn profile URL, a name search) is stored masked, e.g. "a LinkedIn profile" or "search for a name at <company>".
   - Erasure deletes steps and outputs by `person_id` and by `lead_id`.
   - The 6-month retention job deletes the person-level trail rows of the leads it erases.
   - Company-level rows stay for the life of the campaign, and are deleted when the campaign is archived and its data purged.
5. **Market Mapper's skipped candidates** are listed under the campaign with the business name and domain from the public listing. This is business listing data, and no person data is stored.
6. **Work outside agent jobs.**
   - The Proxy Researcher's WhatsApp-enquiry scheduler work (`tick_enquiry`, `poll_account`) is in scope. It uses a recorder that does not need an `AgentContext`, with the same validation.
   - Outreach sends (`message.send` and the 9 gates) are not agent work and stay out of scope. They already show their gate results on the message.
7. **New AI `why` fields and evals:** owner decision, see §10.

## 10. Owner decision (29 Nov 2026): re-test them

**The owner's answer:** yes, re-test them. Each build step that adds a `why` field also re-runs that agent's real-model eval (`paralax eval <agent>`):
- one agent at a time;
- on a scratch database;
- before the agent runs live again.

An agent that fails stays unqualified until fixed. Its test cases are not changed.

**Cost (owner, 29 Nov 2026): Gemini by default, OpenAI only when really needed.**
- Every re-test and every practice run uses Gemini for both writing and grading. That's the free key, run with `LLM_CHAIN=gemini` and `LLM_JUDGE_CHAIN=gemini` on the scratch database.
- While the go-live hold is on, unqualified agents still run, so Gemini results are enough to judge the work.
- A Gemini pass does not qualify an agent for live OpenAI runs, because qualification is tied to the generation model's config hash. So one OpenAI run per agent is needed only before GO LIVE. I'll ask the owner before each such run and state its expected cost first.
- The scope stays as proposed: no new `why` field for the Copywriter or Conversation Manager drafts, which already record their basis. Only the Qualifier, Buyer Mapper and Proxy Researcher change.
- Gemini's free tier may use what is sent to improve Google's products. So it is used only on test sets (made-up companies), never on campaign data. Its rate limits may make a run resume the next day.

The background to that decision:

Adding a `why` field changes what the AI is asked for these tasks:
- `copywriter.write`, `copywriter.rewrite`, `copywriter.humanize`
- `buyer_mapper.extract_people`
- `qualifier.extract_signals`
- `proxy_researcher.review_aspects`
- `conversation_manager.draft.*`

The qualification hash does not change, so currently qualified agents would keep running live without being re-tested on the new question.

## 11. Calls the builder may make

- Exact table and column names, indexes, page size and pagination.
- CSS and layout within the office panel's existing style.
- How `because()` is threaded through each agent's engine (context manager vs explicit argument).
- The wording of each fixed per-agent intent sentence. The sentences must describe what the code does and must not state results.
