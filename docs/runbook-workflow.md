# Explee-inspired workflow: operation and release notes

This change is an internal campaign-creation and data-reuse release. It does not activate outreach,
waive agent qualification, replace measured research, or deploy to the production server.
The final roadmap is in `docs/superpowers/plans/2026-12-19-explee-integration-final-plan.md`.

## Using the workflow — agency prospecting

1. Campaigns → New campaign. Describe your target companies, locations/countries, buyer roles and optional
   company characteristics/exclusions. No single company website or existing prospect list is required.
2. Enter the agency service/offer and buyer-problem hypothesis. Reuse an approved agency workspace or
   provide the sender agency name during first setup. Agency identity is separate from target companies.
3. `creator.prepare` formats the supplied criteria into an editable target brief using our existing queue.
   This entry path makes no website, LLM or external-provider call. It preserves explicit owner targeting.
4. Review/save the target brief, then enter the goal/date, channel, sender and per-campaign budget.
   One audience can cover many companies; optional separate audiences create separate campaigns.
5. Submit to the existing brief approval queue. No research starts until Gate 1 approval. The existing
   discovery pipeline then finds companies and their websites, measures evidence, qualifies targets,
   finds/verifies contacts and prepares evidence-backed messages for the remaining approvals/gates.
6. Use the agency workspace for stage progress, replies and results. Reuse it for later audiences;
   the profile and campaign target geography remain separate. Existing saved legacy drafts still work.

Target criteria are stored in campaign.segment and validated brief.limits.targeting, included in the
existing brief hash and passed to the mapper. They are research guidance, not verified company facts.
Free-text characteristics are not new guaranteed hard filters. Target-list review and evidence remain
necessary. Goal/date and live qualification requirements are unchanged; no new send or GO LIVE path.

## Production preparation

The repository baseline already deploys Postgres 17 with four workers and one scheduler, and has a
Postgres CI lane. Do not perform an unnecessary SQLite-to-Postgres cutover. SQLite remains useful
for local tests/demo, with one worker. No Explee service or key is used.

Before deploying a reviewed build: take the existing verified database/blob backup, engage the
existing go-live hold, stop workers during the schema update, apply `paralax migrate`, verify
`alembic check`, and restart the existing application/worker/scheduler services. Check saved
campaigns, approvals, suppressions, accounts and outbox records before considering activation.
These operations were not performed on production by this implementation.

Migrations are additive: legacy campaigns retain null project/profile references and an empty
segment. No legacy campaign is regrouped or automatically activated. Local rehearsal also applies
these migrations to a populated pre-change SQLite database and checks that its campaign survives.
A production rollback after new writes requires restoring a consistent backup or reconciling writes;
do not downgrade and discard newly created projects/profiles.

## Workflow inspiration only

The owner clarified that Explee is a research reference, not a provider. Its API implementations,
credential setting, bindings, billing presets and setup instructions have been retired. The migration
`a2b194c63d90` disables old bindings and stops unfinished external lookup operations. Saved charges,
provider receipts and audit history remain for manual reconciliation; no new external retry occurs.

The filter preview uses our existing LLM client and our own Pydantic schema. Manual review is available
if the model is unavailable. Background contact lookup reads only the current business's stored index
and charges no enrichment fee. It can yield no candidates because known contacts/exclusions are skipped.
Use existing campaign discovery, approved sources and Contact Finder for new contacts. Existing sources
are not replaced or silently rebound. Official vendor docs remain research-only references.

## Cache, identity, privacy and concurrency

The existing global Company table is reused rather than introducing a competing company identity.
Company sources gain dated observation rows. Market Mapper persistence serializes domain identity
updates on Postgres, including races where two jobs did not initially see the company. Existing
historical duplicate identities are not silently merged by this migration.

New project campaigns read reusable website snapshots through the agent adapter boundary;
only the orchestrator persists newly collected pages. Existing legacy campaigns keep their reader
behavior. Fresh sequential reads reuse sources. Blocked/robots-disallowed pages are negative-cached;
Cloudflare/CAPTCHA is not solved or retried through another fetcher. The public creator reader checks
public DNS/redirect destinations and uses robots/pacing; roots and discovered pages are bounded.
Its refresh identity and host pacing use Postgres transaction locks, including first-row creation.

Limits: URL variants are separate unless actually canonicalized; a simultaneous cache miss in two
agent jobs can still fetch twice before the first writer persists. The read buffer is not a distributed
crawler. Do not claim exactly-once global fetching, infer robots permissions across sites, or increase
workers beyond the existing four based on this change. Snapshot payloads can include personal text:
erasure clears the company's cached payloads and embeddings and prevents automatic re-ingestion.
The daily retention job archives old snapshot payloads under the existing retention window, retaining
metadata; database/blob backups still follow their existing retention policy.

A reply locks the shared company across campaigns. The DNC gate also checks other campaign locks,
including when a new campaign is created after the reply. STOP/suppression remains immediate across
channels. Existing conversation replanning cannot accidentally revive cold outreach in another campaign.

## Search and learning

Structured local company search augments existing Market Mapper discovery
for project campaigns. Mandatory map/research coverage rules have not been bypassed. This release
therefore does not promise that the first campaign avoids every map sweep or reproduces Explee's
proprietary company database.

Optional embeddings use `llm/client.py`, are metered, hash/model cached and require explicit enablement.
The initial semantic implementation scans a bounded pool (1,000 stored embedding versions) with
country filtering and erased-source exclusions. If an existing pgvector extension is available it uses
its distance operator; otherwise it computes cosine distance in that bounded pool. There is no native
ANN index or automatic extension installation. Domain seeds use available company text. Embedding
index population is an explicit operator/service action, not a hidden paid background crawl.

Do not enable semantic retrieval until a representative UAE English/Arabic relevance set demonstrates
an advantage over structured search. Existing monthly embedding budget checks share the LLM boundary;
production-wide atomic embedding reservations and a larger indexed vector store are follow-up scale work.

The existing Analyst already handles maturity windows, uncertainty, minimum samples, result-triggered
reviews and Gate 4 proposals. This release links to those controls instead of adding a second learning
engine or automatically changing Qualifier priors. New audience-specific causal experiments and automatic
cross-campaign prior proposals still require a defined, versioned statistics contract and sufficient mature
outcomes. A 20–30-company pilot cannot establish a statistically reliable winner.

## Results and practical risks

The new headline counts distinct contacted companies and distinct interested/meeting companies,
excludes test sends using existing Analyst facts, and returns no ratio when the denominator is zero.
It displays attributed adapter spend, not vendor marketing performance claims or fully allocated profit.
The cumulative headline is explicitly separate from the Analyst's mature-cohort conversion estimates.
Late/corrected outcome handling inherits existing event semantics; shared overhead and unresolved
ledger charges are not silently assigned as settled campaign spend.

Main risks are incomplete vendor coverage, stale websites/identities, unverified contacts, model-generated
hypotheses mistaken for facts, review workload, queue/network latency, upstream billing uncertainty,
small-sample overfitting and raw-page personal data. Sources, manual review, conservative caps, existing
verification/gates, erasure, retention and visible cohort caveats address these risks without guaranteeing
reply rate, lead price, delivery or revenue. Reusing data and shortening setup reduces repeated work;
it does not by itself prove better targeting or remove the account-health constraint on sending.

## Deliberately gated follow-up

- Live Brief Drafter requires its active KB/model eval to qualify under the existing owner rule.
  Sandbox/model testing is not a production qualification result.
- Rapid/report-independent outreach remains unavailable pending approved measurement and handover
  contracts. No website-only Qualifier scoring or below-eval pilot exception is implemented.
- Validation of the existing independently configured providers, semantic relevance benchmarks, production restore/deployment and a
  controlled live pilot require their actual credentials, approved caps and operational prerequisites.
- No production deployment, payment, external outreach, auto-merge or GO LIVE occurred in this build.

## Workflow add-ons

The six follow-up tools live at `/projects/{id}/addons`: selective profile refresh, reviewed filter
previews, local acquisition exclusions, explicit async people enrichment, replacement-campaign
retargeting, and row-audited CSV imports. See [ADD_ON_CONTEXT.md](explee-addons/ADD_ON_CONTEXT.md)
for installation, budgets, reconciliation, permissions and privacy.

Full saved official API references and the boundary between public observations and unknown Explee
internals are in [EXPLEE_CONTEXT.md](explee-addons/EXPLEE_CONTEXT.md). Local validation and activation
limits are in [VERIFICATION.md](explee-addons/VERIFICATION.md). Explicit fake bindings require fixture
configuration and are never chosen implicitly for these capabilities.

## Strategy and connected workspace

The optional creator link opens `/agency/new` for first setup or an existing `/projects/{id}/strategy`.
An admin queues bounded competitor-source research and optional qualified opportunities. Choosing a
card creates the ordinary editable target brief. No market-size or traffic figure is invented.

Open `/campaigns/{id}/workspace` for strategy, company evidence, people/verification and recipient-specific
drafts. Admin draft edits return the pending sample and request fresh review covering every workspace-edited
message. No released/attempted batch is editable, and no send job is created by editing. All gates remain.

The existing worker loads `strategy.prepare`; no new scheduler or migration is required. Model qualification
and budgets still apply to optional card generation. Read `docs/CONNECTED_WORKSPACE_CONTEXT.md` and the
design guide for current scope, source limitations, privacy and install/restart instructions.
