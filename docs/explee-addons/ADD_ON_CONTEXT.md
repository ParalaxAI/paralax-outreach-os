# Add-on context: our workflow, inspired by Explee

## Owner clarification — supersedes the earlier packages

Explee is inspiration for the user journey and operating structure only. We do not use its service,
API, company database, contacts, campaigns, billing, credentials or sending infrastructure.
This supersedes earlier Explee connector recommendations, including historical H6 mentions.

The correction retires the Explee company-search, contact-vendor, query-parser and async email adapters,
removes their registry entries and API-key setting, and replaces the vendor filter schema with a
Paralax-owned Pydantic contract. Product pages contain no Explee setup or credit-price instructions.
Retired code/tests/instructions are under `archive/retired-explee-provider/`, outside the application
package and pytest collection. Official API docs remain a research reference only.

## Agency creation correction

The owner clarified that Paralax is an agency finding its own clients. The default creator now prepares
an owner-defined target brief locally. It does not analyse one supplied prospect website, require an LLM,
or invent audience segments. Agency identity/offer is separate from prospects and target geography.
Validated targeting is included in the existing brief approval hash and mapper input. No migration is
needed; existing JSON/versioned brief/profile storage is reused. Legacy saved drafts remain compatible.
The master plan and 2026-12-20 agency task plan supersede earlier website-first instructions.

## What remains in the platform

1. Agency target-first campaign creation: company types, locations, buyer roles, characteristics/exclusions,
   agency offer and buyer-problem hypothesis. No prospect website is required. Reuse the agency profile;
   each audience can contain many companies. Websites are discovered later during research.
2. Website snapshots and company index shared through our own database and existing fetch/discovery stack.
3. Profile refresh into an editable draft; accept selected fields into immutable profile versions.
4. Targeting requests become a reviewed filter plan through our existing LLM client. No search runs during
   interpretation. If the configured model is unavailable, the owner can enter structured filters manually.
5. Local hashed exclusions, existing-contact checks and STOP/DNC checks before lookup/import.
6. Durable background operations with status, retry identity, cancellation and local lookup receipts.
7. Retargeting creates a replacement campaign with fresh brief, target and message approval.
8. CSV import produces an outcome for every input row; idempotent retries do not duplicate domain writes.
9. Stage view, project inbox and honest result KPIs, with our existing evidence, qualification and send gates.

## Our own data and contact flow

Company discovery continues through the existing approved OSM/Places/search/listing/import adapters and
our reusable index. Existing credentials/provider choices remain independent of Explee. The existing
research and Contact Finder pipeline handles new people and email/phone discovery; it is not replaced.
Vendor candidates still require our independent verification and eligibility rules.

The add-on's separate background contact-index lookup is now LOCAL ONLY, limited to people already
stored in the current business's campaigns. Its native implementation makes no data-provider HTTP calls
and charges no enrichment fee. It does not invent or discover new emails. Known contacts and exclusions
are skipped, so it can return no new candidates. Use the normal campaign pipeline for fresh prospects.
This is deliberately narrower than Explee's proprietary external database/search/enrichment service.

The local filter interpreter uses the existing LLM provider chain and normal model budgets. A model call
can have its usual inference cost; there is no Explee charge or balance requirement. The owner must
review the proposed countries, descriptions and roles; they are instructions, not verified company facts.
No geographic expansion is accepted beyond the campaign's target countries.

For compatibility, internal operation kind `enrich` and legacy `preset`/`confirm_paid` payload fields
remain in stored operation records/tests. The UI asks to confirm a LOCAL lookup; these names do not
cause a paid call. Production handler resolution explicitly chooses our native parser or local index.
Fixtures remain explicit test-only bindings and are never implicitly selected.

## Upgrade from either earlier delivery

Use the corrected package and its ONE appropriate installation method. Keep a clean separate branch
and back up database/blobs. The correction patch starts at commit 0635dd7 (the earlier add-on delivery).
The package also supplies cumulative alternatives for the first delivery and original repository base.
Do not apply multiple alternatives.

Run `uv sync --locked`, `uv run paralax migrate` and `uv run alembic check` on a backed-up scratch copy
first, then through the existing reviewed deployment procedure. Restart application/workers after update.
No production database or deployment was changed in this correction.

Migration `a2b194c63d90` deactivates existing Explee adapter bindings. Unfinished legacy external lookup
operations stop: an outstanding saved task becomes reconciliation-only; other unfinished operations are
cancelled. Existing reservations, actual spend, provider task references and result history are retained,
not reset or falsely refunded. Downgrading does not reactivate the retired provider. Old completed
candidate data remains subject to erasure/retention, verification and approval controls.

No Explee key is required. Remove any obsolete EXPLEE_API_KEY deployment setting when updating your own
private environment; do not copy secrets into this package. The supplied TinyFish research credential
was always for a different service and is not used by campaign execution.

## Safety, installation and limits

The nine gates, lead-state writer, outbox send-once behavior, current channel policies, evidence rules,
model qualification, owner approvals and typed GO LIVE remain. Testing mode is unchanged. Imported
contacts remain unverified; approved imports enter the existing guarded research path.

No new data vendor is substituted automatically. No paid call, upload, production migration, deployment,
qualification waiver or external send occurred. Local index coverage may be incomplete, LLM drafts may
be wrong, websites may be stale or blocked, and review work remains. These changes improve reuse and
setup flow; they do not guarantee replies, conversion rates or lead costs.

See VERIFICATION.md for current checks. The saved Explee context/API documentation describes research
sources and observed/documented workflow only. It is not configuration or execution guidance for us.

## Final connected workspace extension

The demo-inspired extension adds standalone agency setup, source-backed strategy research/opportunity cards
and the owned Companies → People → Messages workspace. New edits preserve source/playbook lineage and
force fresh Gate 3 review. Read `docs/CONNECTED_WORKSPACE_CONTEXT.md`; this does not restore Explee as a
provider or add a proprietary external company/competitor database.
