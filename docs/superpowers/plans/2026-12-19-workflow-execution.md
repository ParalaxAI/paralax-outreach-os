# Workflow execution checklist

Baseline: 81ba410. Branch: feat/explee-workflow. Implements the approved integration roadmap.
No production activation, deployment, paid lookup or qualification waiver is part of this build.

## A/B — data foundation
1. Add internal projects, immutable profiles, resumable creation sessions and snapshot resources.
2. Preserve existing Company identity; migrations add nullable campaign references.
3. Add public URL validation, source provenance, freshness, bounded snapshot collection and negative cache.
4. Check reuse, unsafe input, ownership, transaction/idempotency and migration drift.

## C/D — creator and project workspace
1. New creator with website autocomplete and three-answer modal; preserve legacy/import routes.
2. Queue generation, expose real progress, persist human edits and drafts.
3. Generate evidence-linked hypotheses; missing provider returns editable manual draft, never invented facts.
4. Review selected audiences, complete validated goal/channel/budget, create briefs through existing Gate 1.
5. Add projects, stages, project inbox and results with existing approvals/detail links.
6. Test refresh, duplicate submit, stale revision, errors, unauthorized access and gate preservation.

## E — adapters and economics
1. Implement explicit local/fake/Explee company search and Explee contact adapter from saved official schema.
2. Reserve/settle conservative paid budgets, handle unknown charges, missing key and errors.
3. Keep data-only bindings; never call Explee campaign activation APIs.
4. Contract tests on recorded-shape fixtures and transports; no real credentials.

## F/I — research and pilot constraints
Full measured research stays default. Rapid/report-independent acceptance remains unavailable until
its distinct owner decision is recorded. No scoring bypass or below-eval live exception is implemented.
Exercise the new creation route through existing brief, target and message approval services on fakes.

## H/J/K — outcomes, scaling and learning
Add honest distinct-company cohort metrics and reviewable, evidence-backed learning recommendations.
Provide opt-in Postgres/semantic infrastructure with explicit configuration and migration/rollback runbook.
Run SQLite checks, Postgres checks where available and concurrency checks; no production migration.

## Release
Run ruff, relevant tests, guardrails, migrations/alembic check and required full suite. Inspect rendered
creator and workspace. Update status/runbook with actual results and outstanding external prerequisites.
Commit on the feature branch, push/open a review when access permits, and attach it to this chat.

## Recorded delivery

Core creator, project workspace, snapshot/index foundation, optional data adapters, budget intent,
results, semantic opt-in scaffold and cross-campaign locks are implemented. See
`docs/workflow-verification.md` for local checks and `docs/runbook-workflow.md` for operating limits.
The final Results integration correction passed the complete 319-test web suite.
GitHub writes were denied (403), so the branch remains committed locally and attached to this chat;
no CI run, production deployment or live activation is claimed. Rapid-evidence contracts, real-model
qualification, real provider validation, advanced retrieval benchmarking and mature-outcome learning
remain explicitly gated roadmap work.
