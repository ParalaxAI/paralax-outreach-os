# Chat steering: the agent does exactly what the owner says, even mid-work (design, 30 Nov 2026)

Status: draft for the owner's approval. Project 3 of 4. It builds on the agent trail (project 2:
`docs/superpowers/specs/2026-11-29-agent-trail-design.md`).

## 1. Intent

The owner, in their words:
- "I just want the chat steer feature to work properly."
- "The agent should follow exactly what I tell it in the chat even if it's doing some work."
- "It should read the chat and act accordingly first."
- Example: "If in the chat I say don't scrape from here, instead use this, then it should do that."

The chat must behave like talking to an employee: a new instruction takes priority at once, over work in
progress, and is followed exactly.

**Today:**
- An instruction becomes a "note" added to the agent's AI prompts.
- Running jobs never see it.
- Code-made choices (which sites to read, which methods run, which companies) ignore it.
- Finished work is redone only if the owner presses "redo", company by company.

## 2. Goals, non-goals, anti-goals

**Goals**
1. **Read the chat first.**
   - When the owner writes to an agent (or to the team), that agent's work holds at its next step until
     the message has been read and turned into instructions.
   - Queued jobs wait.
   - A running job stops at its next page read or AI call, and restarts from the top under the new
     instructions. A restart does not use up an attempt.
2. **Follow exactly.** Each instruction becomes one or both of:
   - **Hard rules the code enforces** (§5): a blocked site, a site to use, a skipped company, a research
     method off or on, drafts to rewrite.
   - **Guidance** the AI is told to follow first, ahead of its playbook's defaults. The locked rules
     (§3) still win.
3. **Current work too.**
   - Finished work the instruction affects is redone automatically, within a cost cap (§6).
   - Unapproved message drafts are rewritten.
   - Nothing is ever sent because of this: sending still passes all 9 gates.
4. **An honest reply.** The agent's reply ends with what the system actually did. Those lines are written by
   code from the effects that ran, not by the AI. For example: "Blocked booking.com for this campaign. Stopped
   mid-research at Atlantis and restarted it. Redoing 6 companies (about $0.30)."
5. **Visible obedience.** The agent trail shows enforced rules as causes, e.g. *Skipped booking.com: your
   instruction "don't use booking.com"*. Guidance shows as "instructions given to the AI", as today.

**Non-goals**
- Changing scores, thresholds or `defaults.yaml` values by chat. Those still need a Gate 4 proposal, and the
  reply says so.
- Going live, approving, sending, or anything a locked rule forbids. The chat never gains these powers.
- Steering the send gates. Gates enforce locked rules whatever the chat says.

**Anti-goals**
- **Saying "done" when it wasn't.** The reply's "what I did" lines come only from effects that actually ran.
- **A hold that never lifts.** If reading the message fails, the hold lifts anyway and the reply says the
  instruction was not understood (§4.4).
- **A redo storm that runs up costs.** Automatic redo is capped (§6).
- **An instruction quietly breaking a locked rule.** It is refused with the rule and an alternative.

## 3. Constraints

- **Locked rules** (CLAUDE.md "Rules that must not be broken") are never relaxable by chat. Guardrail tests
  lock this.
- **Single writer:** domain writes happen in job transactions and the after-hooks.
- **Cost-first:** the owner's standing rule is to cut AI and API spend. Automatic redo is capped, and the
  extra AI work is one `chat.reply` call per message, as today.
- **Never change test cases.**
- **Postgres in production, SQLite locally.**
  - On Postgres a running job sees a new chat message at its next step, because each read is a fresh
    statement under READ COMMITTED.
  - On SQLite, a job holding the write lock blocks the web request's insert until the job ends. So locally
    the hold applies from the next job start, not mid-run.
  - This is documented, and covered by a Postgres-only test marked accordingly, if the test DB allows it.

## 4. How it works

### 4.1 Hold while the chat is read

- `post_owner_message` stores the message with `status="waiting"`, as today, and enqueues `chat.reply`
  at the top priority.
- **"Pending instruction" check** (`services/steering.py: pending_message(session, agent, campaign_id) ->
  ChatMessage | None`): an owner message with `status == "waiting"` addressed to this agent, or to the team
  chat, in this campaign or in "every campaign".
- **At job start** (registry `_handle`, next to the pause check): if a message is pending, the job parks with
  `queue.set_waiting(job, f"chat:{msg.id}")` without using an attempt.
- **Mid-run** (the new `SteeringGuard`, called by `TrailAdapters` before every adapter call and by
  `SteeredLLM` before every AI call):
  - If a pending message appeared, or an instruction was saved for this agent and campaign after this job
    started, it raises `InstructionsChanged`.
  - `queue.fail` treats it like `ChannelProblem`: back to queued, attempt not consumed, `run_after = now`.
  - The next start parks on the pending message, or simply reruns under the new instructions.
  - The trail of the stopped attempt is kept, with the reason "stopped: new instruction from you".
- **After `chat.reply` answers**, it calls `queue.resume_waiting(session, f"chat:{msg.id}", clock)`.

### 4.2 Turning the message into instructions

`ChatReply` (the `chat.reply` AI schema) gets `rules: list[RuleDraft]`:

| kind | params | Who enforces it |
|---|---|---|
| `block_source` | `domain` (or a URL; its host is kept), `scope`: campaign or every campaign | the adapter guard: any call whose URL host matches is refused before it runs |
| `use_source` | `url`, optional `company_id` | the agents that read company pages (Proxy Researcher website check, Qualifier site sources, Buyer Mapper) also read this URL: for that company, or for every company when it is a pattern-free site such as a directory page |
| `skip_company` | `company_id` | the existing skip action, now applied at once |
| `method_off` | `method` | the Proxy Researcher drops it from the plan for this campaign |
| `method_on` | `method` | menu methods run; a method not on the menu becomes a Gate 4 proposal (PR-045, locked) |
| `rewrite_drafts` | optional `company_id` | unapproved Copywriter drafts in the campaign (or for that company) are redrafted with the instruction |
| `guidance` | `text` | the note, as today, but worded as an owner instruction that comes first |

- Code validates every draft (a parseable domain, an http(s) URL, a company in the campaign, a method name
  in the method registry). An invalid one is dropped, and the reply says it was not understood.
- A rule that would break a locked rule is refused.
- **Storage:** `OwnerNote` gains `kind` (default `guidance`) and `params` (JSON). There is one migration.
  Existing notes are guidance. Withdrawing a note withdraws its rule.

### 4.3 Enforcement points

- **Source rules:** a `SteeringGuard` inside `TrailAdapters` (on every live job). For `web_fetch.fetch`,
  `listings.*`, `reviews.fetch` and `linkedin_profile.read_profile`, the target URL host is checked against
  the active `block_source` rules.
  - A match raises `SourceBlocked` (a subclass of the adapter's own fetch error family, so agents treat it
    as an unreadable page).
  - The trail records a `skip` step with cause `note(<id>)`.
- **`use_source`:** read by `steering.extra_urls(session, agent, campaign_id, company_id) -> list[str]` in
  the three page-reading paths. Each read carries cause `note(<id>)`.
- **`method_off` / `method_on`:** read in `ProxyResearcher._choose_methods` / `_plan_methods`. A skip
  carries the note as its cause.
- **`skip_company`, `rewrite_drafts`:** applied once when the reply runs (§4.4).
- **Guidance:** the `SteeredLLM` notes block becomes:
  > "Instructions from the owner. Follow them exactly; they come before your playbook's defaults. Only the
  > locked rules below come before them."
  It is re-read at every AI call, not once per job, so a running job's next AI call sees a new instruction.

### 4.4 The reply and the effects

`answer()` runs in this order:
1. the AI call (as today, plus `rules`);
2. validate and refuse;
3. save the notes and rules;
4. apply the effects: lift the hold, skip companies, queue the redo (§6), queue the draft rewrites;
5. post the reply. The AI's text comes first, then a code-written "What I did" list from the effects'
   results.

- **If the AI call fails:** the hold still lifts, the message is marked answered, and the reply is the honest
  fallback: "I couldn't read that just now; please say it again".
- **The team chat** routes each rule to its agent (`note_agent`), as today, and lifts the hold for every
  agent.

## 5. What can never be steered

- Evidence-only claims, do-not-contact, sending days and hours, the WhatsApp limits, the automated
  disclosure, GO LIVE, approvals, and spending beyond approved budgets.
- The chat refuses each with the rule's plain name and offers what it can do. A guardrail test sends each as
  an instruction and asserts no rule was saved and no behaviour changed.

## 6. Redoing finished work (automatic, capped)

**Affected companies:**

| Instruction | Companies redone |
|---|---|
| `block_source` | companies where the agent trail shows this agent (or, for a team instruction, any agent) read that host in this campaign |
| `use_source` | the named company; for a campaign-wide site, the companies this agent already finished in the campaign |
| `method_on` / `method_off` | the companies the Proxy Researcher already finished |
| `guidance` | none automatically; the reply offers a "redo all N" button with the cost estimate |

**The cap** (the owner's cost rule):
- Up to `STEERING_AUTO_REDO_MAX = 10` companies are redone automatically.
- Above that, the reply offers one button with the count and the estimated cost:
  - cost = average AI cost per finished job of this agent in this campaign (`costs.for_agent` per job) ×
    companies;
  - "unknown" when there is no history.
- The redo reuses `_redo`'s job copy, live, at priority 50.
- Downstream steps rerun through the normal pipeline as each redo finishes. They are not forced.

## 7. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | Hold, read the chat first, restart running work under the new instruction; hard rules enforced in code; affected work redone | The most work: touches the job runner, the adapter wrapper, three page-reading paths and the chat | **Chosen by the owner** |
| B | Any message pauses the agent until the owner presses resume | Simple, but the owner must remember to resume, and the instruction is still not enforced | Rejected |
| C | Stronger wording in the AI prompt only | Cheap, but cannot stop code-made choices ("don't use booking.com" would still fail) | Rejected |

## 8. Testing

- **Guardrail tests:**
  - every locked rule refused by chat;
  - `block_source` refused at the adapter on every capability listed in §4.3, even when an agent asks
    directly;
  - the hold always lifts, also when the AI call fails.
- **Integration tests:**
  - a queued job parks on a pending message and resumes after the reply;
  - a running job raises `InstructionsChanged` at its next step, requeues without using an attempt, and
    reruns under the new rule;
  - `use_source` pages are read with the note as cause;
  - `method_off` drops a method;
  - the redo cap: 10 auto, 11 offers a button with a cost;
  - the reply's "What I did" lines match the effects.
- **End to end:** in a campaign run, the owner says "don't use <listing host>, use <company site>"
  mid-research. The rest of the run never reads that host, and the trail shows the skips with the
  instruction as cause.
- **Real-model check:** `chat.reply` gets a small test set of owner instructions → expected `rules`. It runs on
  free Gemini (cost rule), with OpenAI only before GO LIVE, after asking.

## 9. Settled after the builder check (designer's calls; the owner may override)

1. **Only an instruction that applies stops running work.**
   - A waiting message parks jobs that have not started yet (the hold, §4.1).
   - A running job stops (`InstructionsChanged`) only when the reply has saved a rule or guidance that applies
     to its agent and campaign. A question like "how's it going?" restarts nothing, which keeps costs down.
   - The guard therefore checks for saved instructions newer than the job's start, not for pending messages.
2. **Downstream after a redo, and approvals.**
   - A redo forces fresh downstream keys (`agent.<name>:<key>:steer:<note id>`) up to the Report Builder,
     for companies **not yet on an approved target list**.
   - For companies already approved at Gate 2, or with drafts in a pending or approved Gate 3 sample, nothing
     is redone automatically. The reply lists them with one "redo these too" button, because a redo could
     change work the owner already approved.
   - `rewrite_drafts` only touches drafts that are not approved.
3. **Locked-rule refusal is enforced in code, with the AI prompt as the first line.**
   - A small detector in `services/steering.py` (`breaks_locked_rule(text) -> rule name | None`, plain
     patterns per locked rule: weekend or out-of-hours sending, more WhatsApp messages, ignoring opt-outs or
     do-not-contact, claims without evidence, time promises, going live, approving, pretending to be
     human, paying or booking) runs on the owner's message and on every saved guidance text.
   - A hit saves nothing and the reply names the rule.
   - The send gates remain the backstop.
   - The guardrail test covers the detector's phrases and every structured kind.
4. **`block_source` binds every agent in the campaign**, whichever agent was told. "Don't scrape from here"
   means nobody reads it. The redo covers every agent whose trail shows that host.
5. **`use_source` is company-specific only.**
   - The URL is tied to one company: named in the instruction, or inferred because its host is that company's
     own website domain.
   - "Use this instead" is two rules: `block_source` for the old host plus `use_source` for the new URL.
   - A campaign-wide directory page is not a `use_source`: the reply says so and offers `add_company` or
     guidance instead. URL templates are out of scope.
6. **Coverage of `block_source`:**
   - Hosts in URLs: `web_fetch.fetch`, `linkedin_profile.read_profile`, `listings.detail`.
   - Platform names mapped to hosts:
     - `listings.search`, using the listing-platform config's host;
     - `reviews.fetch` and `places.*`, mapped to `google.com/maps` and `maps.google.com`;
     - `web_search.*`, mapped to the search provider's host.
   - Blocking "google maps" therefore stops the map search and the review scrape. The guardrail test covers
     each capability.
7. **Who the hold applies to:**
   - A message to one agent holds that agent only.
   - A team-chat message holds every agent **except the Conversation Manager**, so replies to prospects are
     never delayed by a team message. The Conversation Manager is held only when written to directly.

## 10. Left to the builder

- Exact class and function names beyond those named here.
- The wording of the reply's "What I did" lines, which must state effects only.
- Where in each page-reading path the extra URLs are merged.
- Whether `InstructionsChanged` lives in `orchestrator/errors.py`.
