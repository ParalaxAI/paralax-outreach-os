# Final context: demo-inspired agency strategy and connected campaign workspace

The final branch also includes the 20 December backend research supplement in
`docs/research/explee/backend-investigation-2026-12-20.md` and its portable evidence folder.
It documents public disclosures and unknowns; its proposed verification follow-ups are not implemented
changes or authorization to use Explee. The runtime remains inspiration-only.

Required correction base for this delivery: `56f510acc3fb1209376041fd6f1414bbbbe641aa` (target-first handoff).
The ZIP also contains the complete source and cumulative alternatives for older delivered bases.

## Product purpose and evidence boundary

Paralax is an agency finding prospective clients. A campaign defines an audience containing many companies.
Agency identity/offer is reusable. No individual prospect website is required for campaign creation.
Explee is workflow/design inspiration only. No Explee service, API, key, database or sending integration is used.

The user's 118-second demo showed seller context, positioning/competitors, opportunity cards, company and
people lists, recipient-specific editable drafts and checkout. It did not establish fresh crawling,
verified market sizes, contact accuracy, real sends/replies, learning or a private backend stack.

## Implemented journeys

### 1. I know who to target

Use `/campaigns/new`. The existing target-first intake and brief-review flow remain. Explicit owner
criteria are preserved; no website/model is required to prepare that draft. Existing Gate 1 starts research.

### 2. Explore opportunities first

Use the creator's opportunity link or `/agency/new` for first setup. Save agency name/offer/description
without inventing a target audience. Existing agency users go to `/projects/{id}/strategy`.

Enter product/service category, target geography/countries, optional positioning and buyer search phrases,
and up to three possible competitor URLs. Optionally include candidate matches from the local company
index. A saved `strategy.prepare` job reads at most three unique candidate sites through the existing
public snapshot reader, preserving cache, robots, pacing, DNS/redirect safety, erasure markers and blocked
status. It never switches readers to get around a refusal.

Source excerpts become stored Findings linked to snapshots and dated URLs. Readable does not mean a
company is a confirmed competitor. The owner can review the candidate relationship, positioning and
search hypotheses. No global competitor database, traffic estimates, keyword volumes or market counts
are manufactured. Local name/category matching is narrower than a general web/company search engine.

Optional AI opportunity cards reuse the existing Brief Drafter engine/schema, sources and qualification
policy (including the existing testing-mode hold behaviour). Missing/unqualified/failed generation leaves the sources and manual-card form available, with
warnings; it never fabricates successful AI output. Normal model budgets still apply. Generation is
separate from the deterministic target-first intake.

Each card shows audience, buyer role, problem hypothesis, rationale, inclusion/exclusion criteria and
source references. Coverage says “not measured”. Choosing a card (with an editable buyer role) creates a
normal saved target brief; it does not create an approved/live campaign. The owner reviews it and supplies
goal/date/channel/budget through the existing creator. Stale agency profiles block card-to-brief creation.

### 3. Connected campaign workspace

Open `/campaigns/{id}/workspace` from the agency workspace or existing campaign detail page.

- Persistent context: agency/offer/pinned profile, campaign links and real recorded stage counts.
- Strategy tab: target audience, problem/offer, geography, roles, criteria, goal and brief state. A newer
  pending brief never masquerades as the active approved one. Agency strategy is shown separately.
- Companies: real campaign rows, source website, location, research/target status, reply-lock indicator,
  links to recorded findings and decision-makers. No fabricated size/traffic column.
- People: actual campaign leads/roles/companies and independent contact verification labels. Erased people
  are excluded. A person links directly to their message view.
- Messages: recipient list beside subject/body and linked findings/source dates. Inbound conversations
  remain in the existing inbox; this view is outgoing drafts/history.

All new reads are owned, scoped and paginated/searchable, with no GET-side network calls or mutation.
Wrong campaign/company/person/message/filter combinations return 404, rather than revealing another item.
Empty views explain the actual prerequisite instead of inserting demo records. Desktop context becomes
stacked content on mobile; tables scroll internally and the message panes stack.

## Editing and approval integrity

Only an admin can edit a draft through this workspace. It must belong to an unreleased batch, have no
send attempt anywhere in that batch, and match an optimistic subject/body hash. Sent/released/attempted
batches stay read-only. Same request identity replays safely; conflicting input fails.

An edit retains contact, claim, evidence and agent/playbook lineage. It returns the old pending sample,
requests a fresh Gate 3 snapshot, and forces EVERY workspace-edited message in the batch into that review,
even when normal sampling would not choose it. Existing waiting send jobs are rebound to the fresh
approval; no new send job is created by the edit. Campaign-level locking serializes message-sample
release with editing. An old approval cannot release revised text.

The edit is not proof of semantic correctness. Existing evidence/content/verification/qualification and
all nine send gates recheck actual content; a human must review factual wording and its sources. There
is no direct send, automatic approval, new GO LIVE path or below-eval exception.

Raw operation data follows the existing erasure/retention hook. New revision payloads carry person identity
for precise scrubbing. Sample snapshot text and strategy source excerpts are scrubbed for a matched erased
person while anonymous accounting/references remain. No unknown paid intent is reset or refunded.

## Files and operation

Services: market_strategy.py, campaign_workspace.py, workspace_drafts.py. Routes: workspace.py. Templates:
agency_setup.html, market_strategy.html, campaign_workspace.html. Styles/script: workspace.css/workspace.js.
The worker imports the new strategy handler through its existing handler registry.

No schema migration or dependency was added. On a scratch copy run `uv sync --locked`, existing migrations
if upgrading from an older package, and `uv run alembic check`. Restart application/workers after approved
installation. Existing source/LLM configuration is reused; no new vendor or key is introduced.

Design files: DESIGN_INSPIRATION.md, DESIGN_REFERENCE.html and the exported PDF in the handoff. The guide
maps visible video moments to our adaptation; the reference contains explicitly illustrative examples.
Application screenshots use fictional QA fixtures under the go-live hold, not live company results.

## Limits and validation

A valid citation reference does not by itself prove that a source supports a generated rationale; owner
review remains necessary. Source coverage depends on supplied URLs and the current index. Strategy hypotheses can be wrong, model
qualification can prevent AI cards, and arbitrary prospect characteristics still need findings and target
review. This release is not Explee's proprietary data layer or a proof of improved lead cost/conversion.

See VERIFICATION.md for exact local tests. No production deployment, real provider/model request, external
send, payment, qualification waiver, auto-merge, push or GO LIVE was performed by this build.
