# Paralax Outreach OS — final Explee-inspired integration plan

Date: 19 December 2026
Status: implementation authorized by the user. Core creator/data/workspace release implemented on
`feat/explee-workflow`; operational results and remaining gated phases are documented in
`docs/runbook-workflow.md`. This roadmap includes follow-up work and is not a claim that every phase is live.
Repository: `ParalaxAI/paralax-outreach-os`
Reviewed baseline: `81ba41042e9847d205279488d8a6cf4b251feb96`

## 1. Outcome

Make Paralax operate as a clear end-to-end workflow: learn a business, propose buyer segments,
find and research prospects using reusable data, prepare approved outreach, handle replies,
and use results to improve the next campaign. Preserve evidence-led research, internal team
use and the existing multi-channel engine.

The finished product should let the team:

1. Click New campaign and enter a website or a short manual business description.
2. Review the generated business profile and 3–5 suggested audience campaigns without filling a long form.
3. Complete the goal, geography, channels and budget, then approve a valid Direction Brief.
4. Start a campaign for each selected segment, using reusable company data and snapshots.
5. Review qualified targets and evidence-backed message previews before any sending.
6. Manage conversations through a project inbox, with approved business facts for reply drafts.
7. Compare segments by qualified replies, meetings, costs and signed clients.
8. Review proposed improvements without automatically changing live rules or budgets.

This integrates the documented Explee workflow into Paralax. It does not claim to reproduce
Explee's private database, models, scraper or delivery infrastructure.

## 2. Fixed design choices

| Area | Final design |
|---|---|
| Product audience | Ronit and the internal team; project grouping is not client tenancy |
| Application | Keep Python, FastAPI, Jinja, SQLAlchemy/Alembic and existing UI conventions |
| Orchestration | Keep the durable DB queue, lead state machine, agent contract and single scheduler |
| Company identity | Extend existing global Company and CampaignCompany; no competing IndexedCompany |
| Discovery | Reusable local data first, explicitly enabled vendor discovery for gaps, approved source fallbacks |
| Website reading | Reusable snapshots through the existing web_fetch boundary, with shared pacing and freshness |
| Explee integration | Optional company/contact data only; Paralax owns campaigns, approvals and sending |
| Research | Full evidence remains default; rapid evidence is a separately approved contract, never unsupported claims |
| Qualification | Preserve live eval qualification; no below-eval pilot exception in this implementation |
| Approval | Existing brief, target, message and decision approvals remain; no timed auto-approval |
| Channels | Preserve existing supported channels and owner settings; select one eligible channel for a pilot |
| Delivery | Keep all 9 gates, current outbox, account health rules and existing admin GO LIVE path |
| Database | Existing Postgres 17 / four-worker production baseline; retain SQLite tests and extend current migrations |
| Semantic search | Optional pgvector retrieval after there is useful indexed data and a search evaluation |
| Learning | Analyst proposes changes; human approval and qualifying versions govern live use |

Do not add a React rewrite, GPU fleet, Kubernetes, new agent framework, public subscriptions,
Explee outbound-sending integration or automatic calendar booking to this scope.

## 3. Target user journey and engine

```text
Project: selling business + approved offer facts + versioned defaults
  Learn: URL/manual description → profile draft → segment proposals → approved brief
  Target: local discovery → optional vendors → evidence research → qualification → Gate 2
  Find: Buyer Mapper / Contact Finder → independent verification → useful person research
  Write: evidence-linked drafts → Gate 3 → all 9 send gates → existing outbox
  Reply: project inbox → classification → grounded drafts → approved response/human handoff
  Improve: cohort results → Analyst recommendation → Gate 4 → version/eval → approved change
```

Each stage shows progress, blockers, required human action and links to underlying agents/evidence.
Keep the current office/agent detail screens available. The new workflow becomes the primary
campaign view rather than replacing the agent engine.

### 3.1 Campaign creation is a primary redesign, not an optional URL shortcut

Replace the current long campaign-creation experience with a generation-first creator modeled
on Explee's verified entry behavior. The team should not need to understand project models,
agents, research jobs or adapter settings to start. Create/select the internal project behind
the flow; expose its business label where useful. Existing manual/import workflows remain
available as explicit alternatives, rather than competing mandatory forms.

Observation boundary:

| Explee behavior | Evidence | How it shapes our creator |
|---|---|---|
| Website input with Launch and a separate no-website option | Direct homepage browser observation from the earlier review | One prominent domain field and clear manual alternative |
| Tell us about your business; three questions; Generate my campaigns | Live TinyFish walkthrough, cross-checked with saved frontend chunk `0bwcmccetrwd1.js` | Modal with the same three-question structure; CTA enabled once all three answers are non-empty |
| Website autocomplete shows company name, description and domain, with loading skeletons | Live walkthrough using the site's public example consolto.com | Debounced company suggestion card; clear domain confirmation before generation |
| Website validation, suggestions, spelling/error handling and progression into an explore flow | Saved frontend implementation; not every branch exercised in a browser | Normalize URLs, explain invalid/unreachable input, preserve answers and offer manual continuation |
| Campaign needs only project_id and name; offer/problem/targeting may be drafted | Official CampaignCreate schema and API guide | Existing-business quick creation: describe an audience, review generated campaign details |
| Editable campaign offer, customer problem, role, geography, size, inclusion/exclusion criteria, examples and instructions | Official CampaignDefinition/Update contracts | Generate these fields and let the human edit in context; do not require typing them all initially |
| Exact later onboarding screens, ordering and defaults | Not yet fully observed in a signed-in walkthrough | Validate before declaring pixel/interaction parity; do not invent Explee screen details |

The first connector walkthrough could not start because its wallet was insufficient. A subsequent
direct TinyFish API run using the user-supplied credential completed on 19 December 2026:
`c1738133-079b-4213-ba71-17bb446850d8`. It observed the homepage, manual modal and validation,
and company autocomplete. Selecting the public Consolto example reached
`https://explee.com/auto-gtm/company/consolto.com/explore`, where a Cloudflare verification
interstitial prevented the preview from rendering. No challenge was solved, account/campaign
created, card entered or outreach activated. Manual answers were not submitted.

Evidence: `/workspace/research/explee-stack/campaign-creation-live-walkthrough.md`.
The later preview, segment editing, budget/schedule screens and final activation UI remain
unobserved. Their design below is an explicit Paralax proposal informed by public contracts,
not a claim of exact observed Explee parity. The remaining walkthrough checkpoint still applies.

### 3.2 Required campaign-creation experience

| Screen / state | Human sees and does | System behavior |
|---|---|---|
| 1. Start | New campaign opens one website field with example domains and an accessible arrow/Launch action. A secondary I don't have a website action opens the modal. An existing-business choice supports repeat campaigns. | No long brief form or infrastructure choices at entry. Normalize/validate URLs; debounce company autocomplete and show loading skeletons followed by name, description and normalized domain. No outreach or paid vendor call implicitly enabled. |
| 1a. No website | Modal title: Tell us about your business. Subtitle: We'll build your campaigns from your answers. Two textareas ask What do you sell or want to build? and Who is your ideal customer? A single-line field asks Which markets or geography? Primary action: Generate my campaigns. Include a close control. | Initially disable CTA; enable it after all three answers are non-empty, matching observed Explee entry behavior. Validate meaning and limits server-side too. Explicit uncertainty is stored as a hypothesis/missing decision rather than invented facts. Preserve answers on accidental close/back. |
| 1b. Existing business | Select the existing selling-business profile, then type a campaign/audience name or short description. | Reuse the approved profile and defaults; generate a new segment/campaign draft without repeating website onboarding. |
| 2. Generation | A compact analysis screen shows real progress, offers cancel/back, and explains unreadable sources. | Fetch permitted snapshots and draft business/segment information using queued jobs. Show completed/waiting/failed steps from actual state, not fake completion percentages. |
| 3. Business review | Show business description, offer and buyer-problem hypotheses with Edit and source disclosures. Competitor URLs are optional and collapsed until requested. | Separate source facts from hypotheses. Accept edits into a draft profile; missing evidence is visible. Reuse confirmed information later. |
| 4. Suggested campaigns | Show 3–5 audience cards: segment name, intended buyer, fit rationale, geography/size and inclusion/exclusion summary. Select, edit, discard or add a custom audience. | Draft each audience as a separate campaign. Fit/counts show their basis and unknowns; no fabricated market size or automatic target expansion. |
| 5. Campaign review | A selected card opens its generated offer/problem/target role and criteria. Human confirms geography, allowed channel, sender, budget and required numeric/dated goal. | Prefill known approved values and visually identify inherited defaults. Run the existing brief validator on the completed draft. Highlight only missing/invalid essentials. |
| 5a. Optional controls | Advanced exposes research mode, language, schedule/follow-ups and source/adapter choices where authorized. Show concise sender/account readiness. | Preserve existing defaults and gates. Settings remain editable; users need not configure adapters, agent thresholds or account pools to create a draft. |
| 6. Review and start research | Show a short summary of chosen audience(s), evidence mode, channels, spend bounds, goal and any blockers. Primary action: Approve brief and start research. Secondary: Save draft. | Create approved immutable briefs only after confirmation. Queue approved discovery/research only. Existing GO LIVE, Gate 2 and Gate 3 still control subsequent sending. |
| 7. Campaign workspace | Land in the stage view with progress, the next review task and access to edit campaign settings. | Show durable job state; resuming/reloading does not create duplicate campaigns or lose the draft. |

This is the adopted creation pattern: minimal input → generated campaigns → contextual edits →
explicit confirmation → progress. Do not turn the required fields into an equally long wizard
of empty forms. Keep goal and approval requirements concise in final review, even though Explee
does not publicly document the same Direction Brief requirement.

For multiple selected audiences, show shared defaults once and campaign-specific differences
clearly. A bulk confirmation is allowed only if each brief is individually valid and the backend
creates an explicit approval per brief. A blocked audience cannot make other briefs implicitly approved.
Show selected total spend bounds; do not multiply a shared budget silently across campaigns.

### 3.3 Creator implementation contract

- Use one resumable creation session: input → analyzing → profile_review → segment_selection →
  campaign_review → ready_for_approval → research_started; include failed/cancelled states.
  These are creation states, not replacements for the existing campaign/lead state machines.
- Persist draft input and generated results with ownership/versioning. Support refresh, back,
  save/exit and return without losing edits. Apply retention to abandoned drafts as well.
- Deduplicate generation submissions and campaign creation using stable session/segment/version
  idempotency keys. Retrying a network request must not create or approve a second campaign.
- Derive generation steps from real queue jobs. Surface failed pages and retry only eligible
  transient errors. A site challenge cannot be bypassed through a different reader.
- Preserve manual edits on regeneration. Show a diff before replacing accepted values or segments.
- Display known factual profile data separately from suggested targeting/copy. Source evidence
  remains available through Details without overwhelming the entry screens.
- Company autocomplete should use the existing local company/profile index or explicitly enabled
  lookup. Debounce input, cache results, suppress stale responses and meter any approved external
  enrichment. Show normalized domain prominently; similarly named companies cannot auto-select
  each other. No match must still allow a valid new domain to proceed to permitted analysis.
- Mirror the verified manual modal's two textareas, one geography input, close behavior and
  disabled-until-complete action. Keep an accessible explanation of missing requirements and
  server-side error feedback; the absence of inline errors observed in Explee is not a reason
  to remove useful accessibility or validation feedback from Paralax.
- Validate input and submission server-side; keep model prompts, API keys and job internals out
  of the product flow. Reuse current authorization, CSRF conventions and CSP self-only.
- Support keyboard navigation, mobile layouts, accessible validation and reduced-motion generation
  status. Competitor analysis is optional, not an entry requirement.
- Creating a draft, generating suggestions and approving a brief are separate actions. A button
  labeled Launch must never silently bypass approvals or activate real sending in Paralax.

### 3.4 UX parity checkpoint before implementation of the creator

Before coding Phase D, inspect the accessible Explee creation flow in the authorized browser,
including website/no-website paths, repeat campaign creation, generation/review, target settings,
budget and final action. Do not launch real outreach merely to inspect the UI. Record each observed
screen, labels, defaults, edit/back behavior and boundary where login/payment is required.

Produce a screen-by-screen Explee → Paralax mapping and clickable/static local prototype for review.
Classify differences as required by a Paralax control or optional design choices. Preserve Explee's
verified interaction pattern closely; keep Paralax branding and existing security/approval rules.
If a later screen is inaccessible, mark it unresolved and use the explicit design above without
claiming it was copied exactly. This checkpoint is part of the plan, not authorization to start coding.

## 4. Controls and decisions

The user's approval to prepare this plan is not GO LIVE or authorization to buy data, deploy,
change locked conduct rules or waive qualification. Record decisions through existing mechanisms.

| Decision | Proposed implementation stance | What waits |
|---|---|---|
| Explee company-data scope and budget | Extend existing data-only vendor scope; explicit per-campaign/project/monthly limits | Real vendor calls and live binding |
| Rapid evidence and report-independent targets | Define minimum measured findings per offer; approve the altered handover contract | Enabling rapid mode and report-independent Gate 2 |
| First pilot | Owner selects offer, segment, channel, duration, spend/company/message caps and stop thresholds | Real outreach |
| Project defaults/version adoption | Explicit campaign inheritance and override indicators; active campaigns pin approved versions | Finalizing behavior if existing owner decisions conflict |
| Postgres cutover | Existing VPS, maintenance window, backup/restore and rollback approval | Production data migration |

Keep website-only scoring, below-eval live exceptions, automatic budget scaling and expanded
booking authority outside the approved scope. Propose a separate decision only if later requested.
Unresolved decisions must not prevent work on independent code, fakes, migrations or testing-mode UI.

## 5. Data ownership and versioning

New model names below are proposed; confirm naming and import conventions against the current
checkout before writing code. Preserve all existing relationships and identifiers.

| Entity | Responsibility |
|---|---|
| ClientProject | Internal selling-business/offer grouping and ownership |
| ProjectProfileVersion | Immutable business description, offer, approved facts, competitors and source references |
| SegmentPlan | Versioned buyer role, industry, geography, size, inclusion/exclusion criteria and fit rationale |
| Campaign | Existing lifecycle/options plus project/segment/profile references |
| Company / CampaignCompany | Existing global identity and campaign-specific qualification/approval |
| CompanySourceObservation | Source-specific dated discovery attributes, provenance and call reference |
| SiteSnapshot | Company, canonical/fetched URL, page kind, text/hash, fetched/expiry time, status and policy version |
| Finding / evidence links | Existing claim support, with links to snapshot/source observations |
| BudgetReservation | Approved spend scope, estimated reservation, provider/task ID and settlement status |
| Existing events/messages/outbox | Authoritative outcomes, content, approvals, send identity and recovery |

Rules:

- Campaigns pin approved profile, brief, segment and playbook versions for reproducibility.
- A profile refresh creates a draft diff; it never silently rewrites an active campaign.
- Changing targeting or message facts invalidates affected unconsumed approvals and queued drafts.
  Preserve sent messages and outbox history. Re-approval is explicit.
- Public source data can be reused under policy; private project knowledge/outcomes stay scoped.
- Snapshot freshness and contact-verification freshness are separate.
- Resolve domain collisions without assuming every branch sharing a website is one business.
- The agent reads and returns results; orchestrator-owned transactions persist domain/cache changes.

## 6. Execution sequence

Each phase produces a reviewable PR/change set with its own task checklist and evidence of checks.
Before any implementation, read current AGENTS.md/CLAUDE.md, SOP and decisions. Follow available
repository planning/execution skills; do not claim an unavailable skill was run.

### Phase A — refresh baseline and define contracts

Tasks:

1. Obtain the current checkout, preserve existing edits and record its commit. Compare it with
   the reviewed baseline; update this plan for material drift before dependent implementation.
2. Read current owner decisions and trace pipeline hooks, approvals, send-only/import behavior,
   qualification, reply locks, retention and account limits.
3. Establish read-only production readiness if available: qualified playbook/model versions,
   provider bindings, channel readiness and existing data volume. Historical evals are not current status.
4. Define profile/segment/snapshot/finding contracts, approval invalidation and event names.
5. Define metric units, cohort attribution, cost allocation and experiment identifiers.
6. Confirm exact paths for all modifications; new paths below are planning targets, not asserted existing files.

Primary files: `CLAUDE.md`, `docs/decisions/`, SOP snapshot, `orchestrator/pipeline.py`,
`agents/registry.py`, `db/models/`, `services/results_view.py`, existing reply/approval services.

Exit: approved technical contracts, compatibility map and pending owner decisions recorded honestly.
No production mutation, deployment, paid call or sending.

### Phase B — reusable snapshots and company search foundation

Tasks:

1. Extend existing Company metadata with freshness/source observations; add snapshot models and migration.
2. Audit duplicate/domain collisions; implement indexed identity lookup and transactional conflict handling.
   Do not globally enforce domain uniqueness before resolving the business identity policy.
3. Implement orchestrator-owned snapshot acquisition and a read service in `services/site_snapshots.py`.
4. Add single-flight acquisition per URL/policy and host-wide pacing across agents/workers.
5. Preserve robots, >=2-second request floor, bounded pages/bytes/time and permitted redirects.
   Validate public destination addresses to prevent SSRF, including redirects and DNS changes.
6. Record ok/blocked/robots_disallowed/unavailable separately with negative caching.
   Detect known challenges before changing fetch strategy; never retry around a site refusal.
7. Adapt Market Mapper, Contact Finder, Person Profiler and Copywriter consumers incrementally.
8. Apply existing retention/erasure to raw text, extracted facts and future vector data.
9. Add structured/keyword local company retrieval behind a new company_search capability.

Primary files: `db/models/market.py`, new snapshot/source model module and migration,
`agents/market_mapper/agent.py` and `persist.py`, web_fetch implementations and consumers,
new `adapters/capabilities/company_search.py` and local/fake implementations.

Checks: fresh reuse, stale refresh, blocked-site handling, robots, redirect validation, concurrent
single-flight, two campaigns/one eligible fetch, identity collision and erasure non-resurrection.

Exit: repeat campaign research reuses suitable fresh pages; each claim still links to valid findings.
No implicit change to research qualification or messaging behavior.

### Phase C — internal projects and reusable business knowledge

Tasks:

1. Add project, profile-version and segment models plus campaign references and migrations.
2. Backfill existing campaigns into clearly labeled legacy projects without changing behavior.
3. Build project services for draft/edit/approve/refresh/archive and campaign override handling.
4. Reuse existing evidence, attachments and sender identity structures wherever compatible.
5. Scope reply facts into approved pricing/capability/proof/process knowledge.
6. Bind approvals to exact content/evidence/version; implement affected-draft invalidation.
7. Make archive/restore safe: restored work stays paused until explicit review/resume.

Primary files: `db/models/campaigns.py`, proposed project model module, migrations,
new project/profile services, existing approvals/campaign services and routes/templates.

Checks: migration/backfill, ownership, explicit inheritance/overrides, refresh diff, stale approval
rejection, private-fact isolation, archive/restore and unchanged legacy campaign execution.

Exit: multiple audience campaigns can reuse one approved business profile safely.

### Phase D — website onboarding and buyer-segment proposals

Tasks:

1. Complete the creation-flow observation/mapping checkpoint in section 3.4; resolve exact-parity
   claims before implementation. Prepare the creator prototype and task-level UI/state plan.
2. Replace the default New campaign route with the entry flow in section 3.2: website first,
   company-enrichment autocomplete, the verified three-question no-website modal with all-answer
   CTA enablement, and an existing-business/audience-name quick path.
3. Implement a durable resumable creation session, real job-progress states, ownership checks
   and idempotent generation/creation. Keep the legacy/manual/import entry accessible.
4. Use snapshots to draft profile facts and buyer hypotheses with source references.
5. Implement brief_drafter using standard agent layout, hard checks, examples and testset.
6. Propose 3–5 audience campaign cards with buyer role, exclusions, geography/size, evidence-backed rationale
   and transparent fit components. Leave unsupported counts unknown and distinguish hypotheses.
7. Implement deterministic scoring only after weights/missing-data rules are defined and reviewed.
   A score is not a probability or measured buyer intent.
8. Implement inline profile/card edits, custom audiences, regeneration diffs and up to three optional
   competitor URLs. Regeneration cannot silently overwrite human edits.
9. Prefill approved project defaults. Keep technical/rare settings in Advanced and show only essential
   missing goal/date, geography, allowed channel, sender and spend fields during final review.
10. Validate completed briefs through existing brief_validation unchanged. Store explicit approvals
    per valid selected brief; start discovery/research only after final confirmation.
11. Clarify shared versus per-campaign budgets when multiple audiences are selected. Do not multiply
    or activate paid data budgets as a side effect of campaign creation.
12. Offer manual fallback for unreadable sites; treat retrieved text as untrusted data, never instructions.
13. Route confirmed creation into the stage workspace. Preserve save/resume, back navigation,
    mobile/keyboard accessibility and failure recovery through the complete flow.

Primary files: new `agents/brief_drafter/` in standard layout, project services,
`web/routes/campaigns.py`, new project/creation-session routes and services, creation-session model
and migration if required, replacement builder templates/static assets and progress endpoint.

Checks: URL/manual/existing-business paths, unreadable sites, prompt-injection content, citations,
all-three-answer CTA enablement, autocomplete loading/no-match/wrong-domain/stale-response cases,
missing goals, inline edits and regeneration, save/resume/back/refresh, duplicate clicks/retries,
multi-audience budget/approval isolation, mobile/keyboard flow, rejected briefs and no research
jobs from an unapproved draft. Serial real-model eval later. Add a journey-level acceptance check
that the default creator no longer opens the old long manual form.

Exit: minimal website/manual input → generated editable audience campaigns → concise final review
→ valid approved briefs → visible research progress, with no invented goal/fact or implicit sending.

### Phase E — optional Explee data adapters and spend controls

Tasks:

1. Recheck official OpenAPI contracts/pricing and save schema hash before adapter implementation.
2. Add company_search_explee and contact_vendor_explee using the existing capability/registry pattern.
   company_search must not resolve to a fake implicitly.
3. Return search provenance, pagination, partial status and actual cost/credit metadata in an envelope.
4. Map required email names/domain and phone LinkedIn URL carefully; missing identifiers mean
   unsupported lookup/fallback, not invented values. Map our basic phone tier to documented basic_new.
5. Enforce free-source-first contact rules, approved paid scopes and premium-tier constraints.
6. Add atomic budget reservation/settlement for campaign, project and monthly scope; use Decimal.
7. Persist async task IDs and poll through queue jobs. Reconcile uncertain charged submissions
   before retrying; do not assume all provider POSTs are idempotent.
8. Handle missing key, 401/403, 402, 422, quota/rate 429, timeouts and 5xx explicitly.
9. Reject wrong-employer contacts, retain only allowed contact fields and independently verify.
   Vendor phones never acquire publication/consent status automatically.
10. Expose spend, credit/health alerts and degraded-source status. Paid KB waterfall changes require
    existing Gate 4/version/eval treatment.

Primary files: new adapter implementations and contract fixtures, `adapters/registry.py`,
Market Mapper source composition, Contact Finder integration, adapter-call/budget services and health views.

Checks: keyless fixtures, schema mapping, tiers, paging, async restart, wrong employer, double-settlement,
concurrent reservation, credit exhaustion and eligible fallback continuation.

Exit: data-only integration is testable with no real key. Real binding/spend remains separately controlled.
No Explee outreach import/start/send/approve API is part of the integration.

### Phase F — rapid evidence and rolling target approval

Tasks:

1. Add explicit research_mode full/rapid with full as the default. Rapid stays disabled until
   minimum-evidence and report-independent target contracts are approved.
2. Define required measurements by offer. Reuse public findings where sufficient; schedule deeper
   research or a human task where a private measurement is required.
3. Preserve research-before-qualification; expose score/evidence basis and unavailable measurements.
4. Add an approved evidence-summary target handover when a peer Report is not required. Keep Gate 2;
   never forge report rows or silently weaken report/peer-minimum standards.
5. Support rolling batches of approved targets through buyer/contact preparation and drafting.
6. Adapt copy/sequence rules so report-free outreach never promises an absent report or invents pain.
7. Preserve safe optional-agent fallbacks, company locks, send-only and imported campaign behavior.
8. Add per-message pilot review for initial/follow-up/reply messages without waiving qualification.
9. Version/evaluate changed KB and acceptance checks; leave website-only scoring excluded.

Primary files: `orchestrator/pipeline.py`, existing research/target approval services and gates,
campaign options/builder, Qualifier and Copywriter input/acceptance/persistence boundaries.

Checks: full-day fake campaigns reach Gate 2 then Gate 3; insufficient evidence blocks/defers;
all 9 gates run; STOP/DNC/account warning prevents delivery; full/import/send-only paths regressions covered.

Exit: a shorter legitimate path to approved messages, with stronger visibility into missing evidence.

### Phase G — stage view, project inbox and sending readiness

Tasks:

1. Add Learn/Target/Find/Write/Reply stage views with Improve results and underlying agent links.
2. Show accurate progress, current blocker, evidence freshness and next owner action.
3. Add project/segment/campaign filters and ownership to existing inbox/conversation services.
4. Ground reply drafts in pinned approved business facts; unknowns become human tasks.
5. Add preview/edit/approve flows with explicit takeover and exact-version approval binding.
6. Add readiness cards for verified contacts, sender identity/authentication, account warm-up/health,
   review backlog, provider balance and budget. Reuse existing account enforcement.
7. Pause future sends without stopping reply intake/STOP. Resume does not revive invalid approvals.
8. Preserve current booking-link/human-handoff behavior and no unsupported time commitments.

Primary files: campaign/project/inbox services and routes, campaign detail/results templates,
Conversation Manager inputs and existing account health/control surfaces. Keep CSP self-only.

Checks: stage state derivation, project filtering, reply fact isolation, stale draft rejection,
pause/resume safety, handoff, unreadable evidence states and unchanged office detail screens.

Exit: the team can operate a campaign from stages and inbox without navigating twelve agent screens.

### Phase H — honest results and pilot instrumentation

Tasks:

1. Audit existing Analyst outcome events before adding missing ones. Reuse canonical event names.
2. Track spend by data/LLM/verification/sending and allocate shared work once.
3. Calculate cost per interested company reply, meetings per 100 contacted companies and signed-client
   conversion using consistent cohorts and distinct-company counts. Display None when denominator is zero.
4. Record profile, segment, playbook/model, message and research-mode versions with cohort results.
5. Show sample size, observation window, reply lag, negative outcomes and excluded/shared overhead.
6. Track setup effort, snapshot reuse, first-approval latency, verified-contact yield, account capacity
   and human review backlog to identify where speed actually improves.
7. Provide human outcome recording where trusted integration data is unavailable.

Primary files: `services/results_view.py`, Analyst KPI/events, results/campaign/project templates.

Checks: repeated replies/people do not inflate company outcomes; late/corrected events attribute
consistently; costs settle once; zero outcomes render honestly; test events are excluded.

Exit: usable results/readiness cards exist before any live pilot. These are operational measurements,
not guaranteed performance improvements.

### Phase I — qualification and controlled pilot

Tasks, only after implementation is requested and live prerequisites are met:

1. Verify required active agent/playbook/model combinations pass current owner eval rules. Run
   real-model evals serially; never change fixtures/test cases to force qualification.
2. Complete fake/sandbox end-to-end rehearsal for the chosen channel. Explicitly test email and
   LinkedIn transport isolation rather than relying on the WhatsApp test-phone behavior.
3. Record owner-selected one-offer/one-segment/one-channel pilot caps and stop thresholds.
4. Confirm target eligibility, lawful basis, sender readiness and every-message approval workload.
5. The owner separately uses the existing admin GO LIVE path. No alternate activation path.
6. Start with a proposed 20–30-company learning cohort. Monitor spend, identity/evidence correctness,
   bounce/complaint signals, thread ownership and review backlog.
7. Compare rapid/full strategies only with comparable non-overlapping cohorts and recorded differences;
   a small pilot provides qualitative learning, not statistical proof of superiority.

Stop: unexpected real test delivery, suppression loss, unsupported material claim, budget breach,
critical identity error or an account safety incident. Preserve replies and outbox evidence while paused.

Exit: documented operational findings and owner-reviewed next action. No automatic volume increase.

### Phase J — Postgres, semantic retrieval and worker scaling

Tasks:

1. Confirm the deployed database: this reviewed baseline already supplies Postgres 17 and four workers.
   Rehearse additive schema changes and restore on its backup. Convert SQLite only for an actual legacy
   installation; schema migration alone does not copy data.
2. Verify rows/relationships, approvals, suppression salt, outbox IDs and blobs; perform restore rehearsal.
3. Engage go-live hold for controlled production cutover; a fresh database must not become send-ready.
4. Keep rollback backed by a known-consistent backup and cutover journal. After new writes, rollback
   requires reconciliation rather than blindly restoring a stale SQLite copy.
5. Add optional pgvector records tied to Company/snapshot, content hash, embedding model/version/dimension.
6. Add metered embedding capability through the LLM boundary, batch/cache and stop on budget exhaustion.
7. Evaluate semantic retrieval against a fixed representative UAE English/Arabic relevance set before
   enabling it. Apply hard eligibility/geography filters after retrieval as well as where supported.
8. Verify 4-worker queue claiming, identity upserts, budget reservations, global account limits,
   shared pacing/snapshot coordination and cross-campaign reply suppression under races.
9. Increase workers gradually, keeping one scheduler and observing contention/queue age.

Primary files: `deploy/server/`, DB configuration/migrations, queue, shared coordination,
new company semantic-search service/index adapter, LLM embedding interface and CI configuration.

Exit: SQLite/Postgres CI, verified cutover/restore, worker concurrency checks and measured retrieval
quality. Stay with structured search when the index is too small or semantic search adds little value.

### Phase K — outcome-driven improvement proposals

Tasks:

1. Aggregate mature outcomes by segment/industry/channel/copy and evidence strategy.
2. Use existing Analyst statistics and minimum-volume rules; account for reply lag and repeated tests.
3. Generate one idempotent Gate 4 proposal with supporting outcomes, proposed change and cost impact.
4. Preserve exploration so a small early winner does not eliminate every other audience.
5. Apply approved KB changes as new versions; require qualifying evals before live adoption.
6. Track whether approved changes improve their intended metric and downstream client conversion.

Exit: insufficient data yields no proposal; qualifying evidence yields one reviewable proposal;
unapproved/unqualified changes never alter live targeting, messages or spend.

## 7. Dependencies and release slices

```text
A baseline/contracts
  ├─ B snapshots + local company search ── E optional Explee data
  └─ C projects/profile versions ── D onboarding/segments
B + approved research contract ── F rapid evidence
C + F ── G stages/inbox/readiness
A event definitions ── H results (complete before I)
D + F + G + H + qualification/owner readiness ── I controlled pilot
B + C + cost controls + migration approval ── J Postgres/semantic/workers
Attributed mature real outcomes ── K improvement proposals
```

E is optional: no key or vendor approval must not block onboarding or existing-source campaigns.
G/H can land incrementally before F is enabled. J is not required for the first small pilot on
a healthy single-worker deployment; Postgres is required before multiple production workers.

| Release slice | Reviewable result |
|---|---|
| 1 | Two fake campaigns reuse company snapshots with correct evidence, pacing and cost attribution |
| 2 | URL/manual input → editable profile/segments → approved Direction Brief |
| 3 | Local/vendor discovery → sufficient measured evidence → Gate 2 → verified contacts → Gate 3 |
| 4 | Stage view, inbox, readiness and honest results; transport-isolated full-day rehearsal |
| 5 | Separately authorized, qualified pilot and documented findings |
| 6 | Rehearsed Postgres migration, evaluated semantic retrieval and controlled worker scaling |
| 7 | Human-approved learning proposals from sufficient real outcomes |

## 8. Verification and definition of done

Use meaningful existing test patterns, FakeLLM, fake adapters, injected Clock and scratch databases.
Add regression cases for new behavior; do not rewrite owner fixtures to satisfy implementation.

- Unit/contract: identity, freshness, provenance, cost reservations, API mapping and event math.
- Integration: approvals/version invalidation, imports/legacy campaign migration, cache/erasure,
  account capacity and cross-campaign suppression.
- End-to-end: full and rapid campaigns; both target/message approval; draft edits; pause/resume;
  replies/STOP; stale evidence; failed vendor; worker restart and ambiguous outbox recovery.
- Security/guardrails: all 9 gates, existing GO LIVE, no unintended test delivery, prompt injection,
  public-address URL validation, robots/challenge handling, privacy and authorization scopes.
- Postgres: migrations/alembic check and concurrency under four workers after Phase J.
- Real-model evals: new/changed agent versions serially under the unchanged owner pass rule.
- UI: relevant template/route checks and manual review of onboarding, stage view, approvals and inbox.

Run repository lint, relevant tests, locked guardrails and migration checks, then required full CI.
CLAUDE.md requires green CI before claiming all tests pass. Record what was actually run.

Final acceptance: a human can complete the target journey with traceable evidence and costs;
legacy workflows remain usable; missing vendors/deep research degrade visibly; no new code path
can send without the existing approvals, qualification, gates and GO LIVE controls.

## 9. Risks and rollback

| Risk | Required mitigation |
|---|---|
| Faster but generic or unsupported messages | Offer-specific evidence acceptance; retain full research; review qualified outcomes |
| Wrong/stale shared identity | Source timestamps, conflict review, verification and campaign-level provenance |
| Vendor spend/outage | Atomic reservations, uncertain-call reconciliation, explicit caps and eligible fallbacks |
| Human review overload | Bounded cohorts, review backlog visibility and no auto-approval |
| Private data leaking through cache/search | Project scoping, public-data reuse policy and erasure of derived/vector data |
| Concurrent duplicate contact or send | Global identity/contact coordination, reply-lock propagation and outbox race tests |
| Deliverability deterioration | Account readiness, independent monitoring and existing warning/health pauses |
| Misleading learning | Distinct-company cohorts, attribution, sample-size/maturity rules and approved proposals |
| Migration/infra failure | Restore rehearsal, explicit hold, consistent cutover journal and reconciled rollback |

Each release uses reversible feature flags/bindings. Disable new work and queued sends on failure,
preserve inbox/STOP intake and evidence, and fall back only to an approved compatible workflow.
Returning a rapid campaign to full research requires missing evidence/drafts to be rebuilt and
fresh approvals. Never resend an ambiguous outbox attempt. Archive superseded files; don't delete them.

## 10. Supporting evidence and execution boundary

- Earlier detailed roadmap: `/workspace/docs/superpowers/plans/explee-inspired-roadmap.md`.
- Public stack evidence: `/workspace/research/explee-stack/stack-report.md` and artifact manifest.
- Official API schema/reference extracts: `/workspace/research/explee/`.

Known frontend choices include Next.js/React/Turbopack and client monitoring/payment integrations.
Public disclosures describe owned GPU/models and a large mailbox fleet. Exact private backend
technologies remain unknown; none is assumed necessary for this implementation.

This file is the consolidated implementation direction and phase checklist. During execution,
create the required task-level phase plans after checking current repository paths and decisions.
No code, dependency changes, database migrations, paid calls, deployment or live campaign execution
is authorized by creating this file. The next action is user review of this plan.
