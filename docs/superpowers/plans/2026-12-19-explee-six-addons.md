# Six Explee workflow additions: implementation plan

Base: a47cd022440f6c0496a1f22033f3e3ba4831e8eb. Additive changes on top of the first delivery.
Implementations follow documented public behavior; no private backend claims, paid calls or live deployment.

1. Add durable owned workflow operations, scoped prospect exclusion lists and per-input import audit rows.
   One request key has one payload digest; changed-payload replays fail. Queue, ownership and CSRF stay.
2. Profile refresh reads fresh permitted sources into a proposed draft. Selected human-reviewed fields create
   a new immutable business profile. Existing campaign/profile references remain pinned. Blocked and erased
   sites are not bypassed. Stale profile acceptance fails.
3. Natural-language planning calls the documented free Explee nl-to-filters endpoint through an explicit
   adapter. Preview structured filters before any paid search. Missing binding is visible, not invented AI.
4. Exclusions are separate from DNC. Explicit company/person identifiers are checked before paid lookup;
   existing verified contacts are reused/skipped. The batch workflow searches people without enrichment,
   filters already-owned/suppressed/excluded candidates locally, then submits only eligible contacts to
   async email enrichment. No automatic upload of suppression lists to a vendor.
5. Async find-and-enrich is a restartable operation with bounded target, candidate paging, persisted child
   task references, conservative durable paid intent, read-only polling and explicit uncertain state.
   No automatic retry of ambiguous paid submissions. Results remain candidates, never verified contacts.
6. Retargeting creates a replacement campaign revision linked to its parent, uses existing brief approval
   and fresh target/message approvals, and blocks new cold outreach in the parent while preserving prior
   sequences/conversations. Old rows/history are archived logically, not deleted. No timed auto-approval.
7. Import CSV rows in an idempotent background operation. Every parsed input row keeps its client reference,
   index and imported/skipped reason. Contacts remain unverified; imports do not start sending. Recheck DNC,
   exclusions, duplicates and existing contacts immediately before persistence.
8. Add an owned web workspace with forms, previews, operation progress/results and per-row audit downloads.
   Expose JSON status for clients; do not expose provider credentials. Record erasure/retention for raw data.
9. Validate meaningful unit, HTTP contract, web, guardrail and Postgres checks; apply migrations and check
   drift. Keep original test cases unchanged. Record actual outcomes and limitations rather than CI claims.
10. Deliver a separate folder/ZIP with changed source paths, migrations/tests, add-on-only patch and bundle,
    ADD_ON_CONTEXT.md (base/install/behavior/limits), EXPLEE_CONTEXT.md (observed vs inferred) and official
    documentation snapshots with origin URLs and capture dates. Existing delivered files remain available.
