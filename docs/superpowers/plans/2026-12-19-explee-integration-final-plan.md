# Paralax Outreach OS — workflow inspiration, no Explee service dependency

> Owner clarification: Explee supplies workflow inspiration only. No Explee API, credential,
> company source, contact vendor, campaign binding or outsourcing is part of this platform.
> This revision supersedes earlier connector recommendations and historical H6 mentions.


Date: 19 December 2026
Status: implementation authorized by the user. Core creator/data/workspace release implemented on
`feat/explee-workflow`; operational results and remaining gated phases are documented in
`docs/runbook-workflow.md`. This roadmap includes follow-up work and is not a claim that every phase is live.
Repository: `ParalaxAI/paralax-outreach-os`
Reviewed baseline: `81ba41042e9847d205279488d8a6cf4b251feb96`

## 1. Outcome

Make Paralax operate as a clear agency workflow: define target clients and reuse the agency offer,
find and research prospects using reusable data, prepare approved outreach, handle replies,
and use results to improve the next campaign. Preserve evidence-led research, internal team
use and the existing multi-channel engine.

The finished product should let the team:

1. Click New campaign and describe the companies your agency wants as prospective clients.
2. Review target industry/type, locations, buyer roles, characteristics, exclusions, agency offer and buyer problem.
3. Reuse the agency identity, complete goal/date/channel/budget and submit a valid Direction Brief for approval.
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
| Discovery | Reusable local data first, existing approved discovery sources for gaps, approved source fallbacks |
| Website reading | Reusable snapshots through the existing web_fetch boundary, with shared pacing and freshness |
| Inspiration boundary | Adopt the workflow; all implementation, data access and campaigns remain ours |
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
  Learn: target criteria + reusable agency offer → reviewed target brief → Gate 1 approval
  Target: local discovery → existing approved discovery → evidence research → qualification → Gate 2
  Find: Buyer Mapper / Contact Finder → independent verification → useful person research
  Write: evidence-linked drafts → Gate 3 → all 9 send gates → existing outbox
  Reply: project inbox → classification → grounded drafts → approved response/human handoff
  Improve: cohort results → Analyst recommendation → Gate 4 → version/eval → approved change
```

Each stage shows progress, blockers, required human action and links to underlying agents/evidence.
Keep the current office/agent detail screens available. The new workflow becomes the primary
campaign view rather than replacing the agent engine.

### 3.1 Agency prospecting comes first

Paralax is an agency finding its own prospective clients. A campaign describes an audience containing
many companies; it is not a campaign for one supplied prospect website. Explee is workflow inspiration
only and its website-first onboarding is not copied when it conflicts with this purpose.

### 3.2 Current creation journey

| Step | Owner provides/reviews | Platform behavior |
|---|---|---|
| Target clients | Company type/industry, locations, countries, buyer roles, characteristics and exclusions | Stores explicit criteria without a prospect URL or an external call |
| Outreach angle | Agency service/offer and buyer-problem hypothesis | Keeps a hypothesis separate from a verified problem at a specific company |
| Agency identity | Reuse approved agency workspace, or enter agency name on first setup | Saves seller context independently of prospects and campaign geography |
| Target brief | Edit the audience/criteria/offer and optionally add separate audiences | Deterministic owner-input draft; no AI replacement of explicit targeting |
| Campaign scope | Goal number/date, channel, sender and budget | Existing valid brief and Gate 1; no automatic research activation |
| After approval | Review research/target list, then evidence-backed messages | Existing discovery finds many companies and their websites, then contacts and evidence |

One audience can contain many matching companies. Different audiences/offers may use separate campaigns
under the same agency workspace. Repeating a campaign does not require setting up the agency again.
There is no forced automatic split into 3–5 audience campaigns.

### 3.3 Implementation contract

`mode=agency` is the creator default. Agency intake uses the existing creation JSON/job/review/submit
boundary. The preparation job formats owner criteria locally; it fetches no website and invokes no model.
Legacy saved website/manual sessions remain compatible. Prospect websites are found after discovery.

Owner-reviewed targeting is saved in campaign.segment and validated brief.limits.targeting. Existing brief
hashing includes those limits, so changes invalidate pending approval. The mapper receives this approved
limits snapshot. These are discovery/research instructions, not proof of company eligibility. Characteristics
still require findings and target-list review; no new automatic firmographic verifier is claimed.

Seller profile versions contain agency identity/offer, not the target audience or campaign geography.
Existing campaign profile references remain pinned. Profile changes during another draft cause a visible
stale-profile refusal. Retargeting copies updated criteria into a replacement brief and requires approval.

See `2026-12-20-agency-target-first-creator.md` for the task-level plan and regression checks.

### 3.4 Demo-inspired strategy and connected workspace — implemented

The user's recorded demo provides direct UI evidence for persistent seller context, positioning/competitor
sources, opportunity cards and Companies → People → Messages navigation. These are now implemented in
our own stack; the audience-first agency entry remains. An independent agency profile can be saved before
opportunity exploration. Qualified existing drafting produces sourced hypotheses; manual cards remain available.

Competitor research is bounded to supplied URLs and local index candidates, with source findings and owner
review. No comprehensive competitor index, fabricated market counts, traffic or keyword volumes are claimed.
A chosen opportunity becomes an ordinary target brief for Gate 1, never a live campaign.

The owned connected workspace shows real rows, contact verification and cited evidence. Admin draft edits
preserve lineage and require a fresh Gate 3 snapshot covering all manually revised messages; released or
attempted batches cannot be edited. Existing waiting work is rebound, not newly sent. Sample release and
edits serialize on the campaign. All nine send gates and typed GO LIVE remain.

Implementation plan: `2026-12-20-demo-inspired-workspace.md`. Current context:
`docs/CONNECTED_WORKSPACE_CONTEXT.md`. Design references: `docs/design/DESIGN_INSPIRATION.md` and
`docs/design/DESIGN_REFERENCE.html`. The original demo does not establish private backend internals.

## 4. Controls and decisions

The user's approval to prepare this plan is not GO LIVE or authorization to buy data, deploy,
change locked conduct rules or waive qualification. Record decisions through existing mechanisms.

| Decision | Proposed implementation stance | What waits |
|---|---|---|
| Explee service use | Excluded by owner clarification; no credential or binding | Never part of campaign execution |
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

### Phase D — target-first agency campaign creation

Implemented: audience/location/country/role/criteria intake, reusable agency context, deterministic draft,
existing goal/channel/budget review, immutable approved targeting snapshot, agency ownership checks and
legacy saved-draft compatibility. No website or model is required for this entry path.

After Gate 1, the existing engine discovers many prospects and collects their websites/details as evidence.
Website-driven business-profile generation remains only a legacy compatibility path, not the default
agency campaign journey. Native filter-preview and research tools remain separate optional tools.

### Phase E — use our own discovery and contact stack

1. Keep OpenStreetMap, approved Places/search/listing sources, owner imports and our reusable index.
2. Keep the existing Contact Finder waterfall and independently configured providers; do not add Explee.
3. Draft filters through our configured model with a Paralax-owned schema and explicit review.
4. Use our queue, local lookup receipts, exclusions, retries and import audit trail.
5. Existing external-provider caps, verification, evidence and approvals still apply in their normal pipeline.
6. Retire any earlier Explee binding; preserve unresolved receipts for manual reconciliation without retry.

The native contact-index lookup is limited to the current business's stored people; it does not enrich
new email addresses or supply a proprietary external company database. New contacts come from the
existing discovery/research/Contact Finder pipeline. No new vendor is silently substituted.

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
  ├─ B snapshots + local company search ── E own discovery/contact stack
  └─ C projects/profile versions ── D onboarding/segments
B + approved research contract ── F rapid evidence
C + F ── G stages/inbox/readiness
A event definitions ── H results (complete before I)
D + F + G + H + qualification/owner readiness ── I controlled pilot
B + C + cost controls + migration approval ── J Postgres/semantic/workers
Attributed mature real outcomes ── K improvement proposals
```

E has no Explee credential or service dependency. Existing source campaigns continue normally.
G/H can land incrementally before F is enabled. J is not required for the first small pilot on
a healthy single-worker deployment; Postgres is required before multiple production workers.

| Release slice | Reviewable result |
|---|---|
| 1 | Two fake campaigns reuse company snapshots with correct evidence, pacing and cost attribution |
| 2 | URL/manual input → editable profile/segments → approved Direction Brief |
| 3 | Local/existing-source discovery → sufficient measured evidence → Gate 2 → verified contacts → Gate 3 |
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
