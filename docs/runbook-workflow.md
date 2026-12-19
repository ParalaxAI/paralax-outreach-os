# Explee-inspired workflow: operation and release notes

This change is an internal campaign-creation and data-reuse release. It does not activate outreach,
waive agent qualification, replace measured research, or deploy to the production server.
The final roadmap is in `docs/superpowers/plans/2026-12-19-explee-integration-final-plan.md`.

## Using the workflow

1. Campaigns → New campaign. Enter a public website, or answer the three business questions.
2. A `creator.prepare` queue job collects bounded public website sources and prepares a saved draft.
   The existing worker loads this handler. No separate scheduler or new infrastructure is necessary.
3. Review business facts and audience hypotheses. Edit, add or discard audiences; save changes.
   Source references remain controlled by the server. A missing/unqualified model or unreadable
   website returns an editable manual draft rather than invented company facts.
4. Select audiences and enter the goal/date, allowed channel, sender and per-campaign budget.
   Each audience becomes one campaign with an immutable profile-version reference.
5. Submit to the existing brief approval queue. An admin must still approve each valid brief.
   Existing research, target approval, message approval, qualification, send gates and outbox apply.
6. Use the business workspace for five-stage progress, profile context, project replies and results.
   Existing account readiness, detailed agent screens, approvals, Analyst and send-only imports remain.
   A later audience can reuse the same approved business profile.

The creator does not itself approve targets/messages, allocate sending accounts, purchase data or
change lawful basis. Existing campaign settings remain authoritative. Audience hypotheses and
criteria pass into the approved brief as research guidance and remain subject to target-list review;
they are not verified prospect characteristics, automatic eligibility guarantees or conversion odds.

## Production preparation

The repository baseline already deploys Postgres 17 with four workers and one scheduler, and has a
Postgres CI lane. Do not perform an unnecessary SQLite-to-Postgres cutover. SQLite remains useful
for local tests/demo, with one worker. Paid Explee reservations require Postgres.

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

## Optional Explee data binding

The official schema snapshot is `docs/research/explee/openapi-2026-12-19.json`. Only company search,
email enrichment and phone enrichment are allowlisted. Explee outreach/start/send APIs are excluded.
The supplied TinyFish research credential is not an Explee data credential.

Configure `EXPLEE_API_KEY` in the deployment's private `.env`. Never put it in a binding, database,
commit, template or URL. Configure explicit `company_search=explee` and/or `contact_vendor=explee`
bindings through the existing adapter configuration mechanisms. The Contact Finder vendor order
still requires its existing Gate 4/playbook process; this release does not edit that KB.

Each binding requires `budget_scopes`: an array of approved existing `workflow_budgets.scope` keys.
The binding enforces both `campaign:<campaign-id>` and `explee:YYYY-MM` (current UTC month) scopes,
with owner-selected limits. Creating a campaign does not create/approve these paid limits. Missing
key, missing cap or exhausted cap prevents the call; eligible existing discovery sources continue.
Do not use a permanent unbounded month scope across periods: create a new approved month record
and update the explicit binding at month rollover.

Reservations use Decimal amounts and conditional row updates for every scope. On Postgres the
reservation and in-flight status commit independently before HTTP, so a job rollback cannot erase
paid intent. Settlement commits independently too. A repeated identical campaign/query cannot
silently charge again. Network uncertainty, server errors, invalid billing metadata or a crash leave
conservative intent for reconciliation rather than automatic paid retry. Costs shows committed caps
and recent unresolved requests separately from ordinary adapter spend; overlapping scopes must
not be summed. A durable reservation is an audit/cap record, not a cached vendor result.

Reconcile an unresolved lookup against vendor records before any repeat: retain its old record,
record the actual charge/refund and explanation in the operational audit, then explicitly authorize
fresh work if needed. Do not simply delete/reset the intent. This release deliberately has no
one-click force-retry or reconciliation UI. A provider billing above its documented maximum can
exceed an estimate; this is marked for reconciliation, not hidden as a successful capped call.

Vendor verification is not our verification. Wrong-employer email is discarded even when billed;
phone data stays personal/unverified until existing verification and eligibility rules pass.
The adapter performs no contact import into Explee and delegates no sending to Explee.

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

Structured local company search and optional Explee search augment existing Market Mapper discovery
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
- Real paid provider validation, semantic relevance benchmarks, production restore/deployment and a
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
