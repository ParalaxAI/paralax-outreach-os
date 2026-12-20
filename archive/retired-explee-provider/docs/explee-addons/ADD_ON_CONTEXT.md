# Context: six Explee workflow add-ons

## What this folder is

This is the SECOND implementation delivery for Paralax Outreach OS. It adds six mechanisms documented
in Explee's public API to the first workflow release. It is not a replacement for the first package.

Required base: `a47cd022440f6c0496a1f22033f3e3ba4831e8eb` on `feat/explee-workflow`, or a checkout
with equivalent contents from the first package. New branch: `feat/explee-workflow-addons`.
Original repository: https://github.com/ParalaxAI/paralax-outreach-os .

The first release already supplied website/three-question creation, internal projects and immutable
business profiles, audience drafts, shared snapshots, optional Explee company/contact adapters,
paid reservations, project inbox/stages/results and cross-campaign reply locks. Those files remain.

The user specifically authorized building these six additional documented behaviors:
1. Refresh a business profile into a draft, then accept selected changes.
2. Convert natural-language targeting into explicit filters before running a search.
3. Exclude already-owned/excluded/suppressed prospects before paid enrichment.
4. Find and enrich contacts through a restartable background operation.
5. Re-review targeting after a campaign changes direction.
6. Produce a receipt for EVERY imported input row and make request replay safe.

## Implemented behavior and exact adaptations

### Profile refresh

From the business workspace choose Research and workflow tools → Prepare profile refresh draft.
The existing queue collects fresh permitted website snapshots and asks the existing Brief Drafter to
propose business facts when its KB/model is qualified. Missing or unqualified AI returns an editable
manual draft with warnings. There is no invented successful AI result.

The review shows current and proposed name, description, offer and geography. The admin selects fields,
can edit them, and accepts those fields into a new immutable ProjectProfileVersion. Stale acceptance
fails if another profile was approved in the meantime. Existing campaign profile/brief references stay
pinned. New audience creation can use the latest approved business profile.

This differs intentionally from Explee's in-place profile propagation: our existing approved campaign
facts never change silently. The public reader honors robots and pacing. A forced refresh never retries
around a cached challenge/robots refusal or an erasure marker.

### Search interpretation and review

Bind `search_parser=explee` explicitly. A background operation calls only the documented
`POST /search/nl-to-filters`; it does not search or enrich. The owner reviews/edits the returned JSON
before approving it. When the parser is unavailable, the failed operation still permits a manual filter
plan. Filter countries must be explicit and stay within the selected campaign's target countries.

Filter types/known fields are validated against an extracted copy of official PublicCompaniesFilters
and PublicPeopleFilters. Unknown fields are rejected. Additional billed AI `criteria` are deliberately
refused rather than included silently. Parsing itself is documented as zero-credit, but the provider
can still require a positive account balance and enforce quotas.

### Exclusions and avoiding repeat purchases

The business's lookup exclusion entries support company domain, email and LinkedIn identifiers.
They are salted hashes using the existing suppression salt; labels and scope are local. Archive an
entry to stop using that lookup exclusion. It is NOT a do-not-contact list: removing an exclusion
never removes STOP/DNC. Existing verified contacts are checked before buying the same channel again. Background acquisition also
skips known unverified emails so verification can run before anyone purchases them again. The existing
Contact Finder waterfall retains its own failed/unverified-source handling.
The Contact Finder's normal paid step also consults these checks; its existing playbook is unchanged.

For background enrichment, candidates are checked after discovery and again immediately before paid
email submission. Matching uses available normalized identities, including exact name+employer and
known profile/contact identities; this does not promise perfect real-world identity resolution.
Wrong-employer emails and newly suppressed/excluded results are discarded, even if the vendor billed.

Local exclusion/suppression lists are NOT automatically uploaded to Explee. This is a privacy-preserving
adaptation of its server-side dedup lists. Local exclusions prevent email enrichment purchases; a
candidate can still consume standalone people-search credits before its identity is known locally.

### Restartable find-and-enrich

From an approved filter operation, an admin explicitly approves paid search and enrichment. Choose
up to 500 found-email targets, at most 1,000 search positions, and a basic/premium preset. Both phases
require the existing Postgres durable budget ledger. A missing connector/key/budget never becomes
an implicit fake or an unmetered live call. Explicit fixture-backed fake bindings are available for
controlled tests; a missing fixture fails visibly instead of inventing a parser or lookup result.

The worker searches people in bounded pages, filters local candidates, then submits batches of at most
100 identities to `/enrich/email/batch`. It saves provider references and polls the documented read
endpoint. Smaller final pages preserve the actual API offset, rather than accidentally repeating a
previous slice or billing past the scan cap. It can process further eligible candidates until the email
target or scan pool is exhausted; it does not guarantee that a requested number exists or is found.

Standalone people search is NOT assumed free. The official schema describes free zones/quotas followed
by per-person charges. The implementation reserves the conservative base search price of $0.01 per
requested person; extra paid criteria are disabled. Captured email prices are $0.015 basic / $0.05
premium per found email. Recheck current official prices before live binding.

Paid batch intent, payload hash and eventual provider reference commit independently before the worker
can roll back. A known provider reference is reused instead of resubmitting. An ambiguous submission
is never automatically sent again. Changed payloads cannot reuse a paid intent. Read-only polling can
retry; after bounded read failures, the admin may retry only a saved provider task status. An unknown
submission with no reference requires reconciliation. Cancelling local tracking cannot undo vendor
processing or charges. Failed/unknown batches keep conservative reserved amounts until reconciled.

Results remain UNVERIFIED candidates with provider/source references. The Import these candidates
button queues the same audited importer used for CSV. Nothing is automatically added to an approved
target list, and no vendor verification replaces our verifier or WhatsApp checks.

### Retargeting with fresh approvals

An admin supplies changed name/offer/problem/geography/role/inclusion/exclusion fields. Unknown or
invalid fields fail. Repeating a request key with changed targeting fails; identical retries return the
same replacement. Unchanged targeting does not create a replacement.

Paralax creates a replacement Campaign linked by `replaces_campaign_id`. It shares the selling business
and pinned profile and submits a new validated brief through the existing approval service. Its testing
mode auto-target approval switch and real mystery-shop pilot switch are explicitly off. Normal brief, target-list and message approvals,
evidence research, qualification and all nine send gates remain mandatory. There is no timer approval.

The original campaign keeps its records, sent messages, old brief and conversations. A DNC-gate condition
blocks NEW cold outreach in that original campaign once replaced. Existing contacted sequences and
replies remain subject to their original controls. In-flight research can finish; it cannot make a new
cold send pass that condition. No company/person/message history is deleted to imitate Explee's dropped
uncontacted pool. The replacement retains the original country/channel scope and numeric goal/date;
update an expired goal first. This explicit campaign revision is our adaptation of Explee's re-search
and review behavior, rather than a claim that Explee itself uses replacement campaign IDs.

### Per-row import accounting

CSV columns: first_name,last_name,company_domain,email; optional company_name,client_ref.
Limits: 1 MB / 1,000 parsed input rows. Malformed headers fail before an operation is queued; every
parsed row then receives an ImportRowAudit with input index, client reference, outcome and reason.

Reasons include missing_fields, invalid_column_count, invalid_email, invalid_company_domain,
wrong_employer_domain, duplicate_in_file, do_not_contact, excluded_from_lookup,
already_owned_verified_contact, already_owned_contact, already_contacted, already_in_project and identity_conflict.

The importer rechecks exclusion/suppression immediately before persistence. It reuses existing company
identity, serializes production company/contact decisions and preserves anonymous audit history. New
contacts are unverified, never publicly-listed by default, and never activated for outreach. When the campaign already has an approved brief, imported companies enter the existing guarded
research entry point; the existing research-plan hold still applies. No new research bypass is created.
The receipt
can be read on screen or downloaded as CSV. Spreadsheet-formula prefixes in exported client references
are escaped; the stored client_ref itself remains the submitted value until privacy erasure/retention.

Every queued operation has a scoped request key and payload hash. An identical submission returns the
original operation; changed input with the same key is refused. Browser forms provide the key; the same routes also accept an Idempotency-Key header. A failed
or timed-out client can retry its identical form submission safely. Operation status and results have
an owned JSON endpoint for integrations; writes retain the existing session/CSRF/admin protections.

## Architecture and paths

- Models: db/models/workflow_addons.py; operation, exclusion and row-audit tables.
- Migrations: 683492632be3 (tables), 866499888e70 (paid intent payload hash).
- Adapter: adapters/impl/explee_workflow.py; search_parser and people_enrichment capabilities.
- Schema resource: adapters/schemas/explee_filters.json; official filter types with strict known fields.
- Services: workflow_addons.py, workflow_imports.py, prospect_exclusions.py, workflow_privacy.py.
- Worker: existing worker loads workflow.operation; no additional scheduler/framework is introduced.
- UI: /projects/<id>/addons, /workflow-operations/<id>, owned JSON status and row CSV download.
- Existing changes: Contact Finder pre-purchase check, parent cold-send gate, refresh snapshot option,
  budget payload identity, privacy/retention hooks, model imports, router registration and project link.
- Dependency: jsonschema is declared in pyproject.toml and uv.lock.

Services own mutations. Agents retain their read/result contract. The official schema does not authorize
calling Explee's outreach/import/start/send endpoints on behalf of Paralax: this connector uses data only.

## Installation on the first package

Back up the existing database/blobs. Apply the add-on patch (or copy changed-files preserving paths) to
a separate branch of the first package. Do not do both. Run `uv sync --locked`, `paralax migrate` and
`alembic check` with the intended scratch/deployment DATABASE_URL. Keep a single SQLite worker; the
existing production Postgres setup supports its current workers. Restart the application and workers
so new handlers/schema resources are loaded. No production migration/deployment happened in this build.

An add-on Git bundle requires the stated base commit in history; the patch can also apply to a
content-equivalent checkout created from the first package. A cumulative patch from original 81ba410
is included separately for people who have not installed the first package. Do not apply cumulative
and add-on patches together. See README for the exact delivered layout and final commit identifier.

Set EXPLEE_API_KEY only in private .env. The TinyFish research key is a different service credential.
Bind search_parser=explee explicitly, and people_enrichment=explee for a campaign with approved
`budget_scopes`: `campaign:<campaign-id>` and `explee:YYYY-MM` for the current UTC month.
Those WorkflowBudget rows must already have owner-approved caps. They are not created or raised by
these tools. Existing Costs shows committed scopes and unresolved intent separately from settled spend.

Example configuration using the application's existing session factory (choose real approved limits):

```python
from decimal import Decimal
from paralax.db.session import session_factory
from paralax.db.models import AdapterBinding, WorkflowBudget

# Replace identifiers/month/limits with owner-approved values. Do not place API keys here.
with session_factory()() as session:
    session.add(WorkflowBudget(scope="campaign:CAMPAIGN_ID", limit_usd=Decimal("10")))
    session.add(WorkflowBudget(scope="explee:2026-12", limit_usd=Decimal("30")))
    session.add(AdapterBinding(capability="search_parser", implementation="explee"))
    session.add(AdapterBinding(campaign_id="CAMPAIGN_ID", capability="people_enrichment",
        implementation="explee", config={"budget_scopes": ["campaign:CAMPAIGN_ID", "explee:2026-12"]}))
    session.commit()
```

Do not insert duplicate existing budget scopes; inspect/update the owner's existing limits instead.
At month rollover use the new approved provider-month scope; status reads for old tasks remain reads,
but fresh paid work needs current valid binding/caps. Do not reset/delete unknown intents to force retry.

## Privacy, tests and limits

New raw operation inputs/results follow erasure and the existing retention window. Matching erasure
archives raw data conservatively (sometimes a whole operation) and removes personal row references,
while preserving row accounting, suppression hashes and anonymous history. Pending matched operations
are cancelled; already submitted vendor work still needs charge reconciliation. Vendor-side retention
is governed by its own terms, not falsely erased by clearing our local copy.

See VERIFICATION.md for actual checks. HTTP contract tests use mock transports; no real Explee key,
paid lookup, production activation or real-company send was used to validate this delivery. Real-model
qualification and credentialed vendor interoperability remain external activation prerequisites.

The original roadmap's rapid-research mode, larger vector index and mature-outcome learning work are
not silently enabled by these six additions. All locked rules, STOP/DNC and admin GO LIVE remain.
GitHub writes were previously denied by the available credentials; this delivery is a local branch and
portable folder/bundle unless a later publishing operation explicitly succeeds.
