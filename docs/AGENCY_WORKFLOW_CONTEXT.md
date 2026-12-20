# Current product context: agency prospecting campaigns

Paralax is an agency reaching out to prospective clients. Campaigns describe an audience of companies
we want to acquire as clients, not one business website supplied by the operator.

## The default flow

1. Define target company type/industry, locations/countries, buyer roles and optional characteristics/
   exclusions. One audience can include many companies; no website or prospect list is required.
2. Choose the agency offer and buyer-problem hypothesis to investigate. Reuse the agency sender profile,
   or provide the agency name during first setup. Agency identity is separate from prospect identity.
3. Our queue formats an editable owner-input target brief locally. It does not fetch a website or invoke
   a model for this step. Explicit owner criteria are not replaced with AI segment guesses.
4. Review/edit targeting, add goal/date/channel/budget and submit through existing Gate 1 brief approval.
5. Existing discovery sources find matching companies and their websites. Existing research/qualification
   measures evidence, target review approves eligible companies, Contact Finder discovers/verifies people,
   and Copywriter prepares evidence-backed drafts for message approval and all nine send gates.
6. Handle replies in the workspace and review recorded outcomes. New audiences reuse the same agency.

Example: Our agency offers enquiry automation. We target independent dental clinics in Dubai and Abu
Dhabi, reach owners/clinic managers, investigate slow manual follow-up, and exclude hospital chains.
The platform then discovers many clinics and researches their details. We do not supply one clinic's
website to start, and the hypothesis is never claimed to be true without prospect-specific evidence.

## Data and approval contract

CreationSession keeps draft inputs, explicit countries and request identity. ClientProject/ProfileVersion
holds seller identity/offer, not the campaign audience or target geography. Campaign.segment holds the
audience; Brief.limits.targeting holds a validated immutable approval snapshot and is passed to the mapper.
Existing hash validation rejects pending approval after criteria changes. Legacy goal/budget edits preserve
the target snapshot instead of silently discarding it. Stale seller-profile drafts fail
visibly. Retargeted criteria are copied into a replacement brief for fresh approval.

Characteristics/inclusions/exclusions are research guidance; this change does not introduce a general
hard-filter engine for arbitrary company claims. Verify company fit from findings and target-list review.
Existing account eligibility, source permissions, suppression, qualification, evidence, outbox and typed
GO LIVE remain. New company types/geographies still depend on existing source coverage/approval rules.
No research, provider call or message is started by saving/submitting the draft before Gate 1 approval.

## Scope and compatibility

The default is mode=agency. Existing saved website/manual drafts and old service modes remain compatible;
they are not the campaign entry UI. Optional native filter preview is a separate tool, not mandatory here.
No migration or new dependency is needed: existing JSON/profile/brief structures are reused.
Explee is workflow inspiration only, with no service/API/data dependency or replacement paid vendor.

Current implementation plan: docs/superpowers/plans/2026-12-20-agency-target-first-creator.md.
Master roadmap: docs/superpowers/plans/2026-12-19-explee-integration-final-plan.md.
Current operating notes: docs/runbook-workflow.md. Earlier website-first instructions are superseded.

## Demo-inspired refinement

Target-first intake remains the default. “Explore opportunities first” can now start from a standalone
agency profile and bounded positioning/competitor-source research. Qualified or manually supplied audience
cards feed the same target-brief approval flow. `/campaigns/{id}/workspace` connects company evidence,
decision-makers and editable draft review. See `docs/CONNECTED_WORKSPACE_CONTEXT.md` for the final scope.
