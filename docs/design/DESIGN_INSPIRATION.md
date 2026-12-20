# Design inspiration: Explee demo → Paralax agency workspace

This is a design reference for the implemented changes, not a claim that Explee's private technology
or marketing performance has been reproduced. Use alongside DESIGN_REFERENCE.html and workspace.css.

## Evidence from the user's recording

Source: “Explee — 24_7 AI agent that finds clients while you sleep - Google Chrome 2026-12-20 14-02-37.mp4”.
Duration: 118 seconds. Visual review only; soundtrack was not used to infer functionality.

| Visible moment | Observed design | Our adaptation |
|---|---|---|
| 0:11 | Seller company context and compact progress rail | Persistent agency/offer context, pinned profile version, real stage counts |
| 0:24 | Product positioning, search phrases, competitor source list | Editable owner positioning, buyer search hypotheses, bounded source candidates and citations |
| 0:33–0:39 | Audience cards: use case, pain, criteria, example names, market figures | Audience/pain/roles/criteria/source cards, with explicit hypothesis and unmeasured-coverage labels |
| 0:47 | Spacious company rows with aligned columns | Actual campaign company table, location, research status, target approval, evidence/people links |
| 0:59 | Decision-makers with roles and company context | Owned people table with contact-verification labels and lead/message links |
| 1:39 | Recipient list alongside editable subject/body | Split recipient/draft pane with evidence and a fresh-review action, not a send shortcut |
| 1:46 | Separate activation/payment overlay | Existing readiness, brief/target/sample approvals and typed GO LIVE; no copied checkout or vendor credit offer |

Observed UI does not establish fresh scraping, real market coverage, verified contacts, deliveries, replies,
meetings or internal models. Green check marks/progress labels alone are not evidence of backend actions.

## Product structure

Two choices meet the agency's actual job:

- “I know who to target” opens the existing audience-first intake. No prospect website is requested.
- “Explore opportunities first” opens/reuses agency context, prepares bounded strategy research, and
  presents reviewable hypotheses. A selected card becomes a normal editable target brief, not a live campaign.

Agency identity and offer are reusable. Audiences represent many prospective companies. Company websites
are research sources, not a requirement to start each campaign. Explee is inspiration, never a runtime provider.

## Layout and hierarchy

1. Keep the existing global app navigation and Home. Add a local context rail only in the new workspace.
2. Desktop local rail: roughly 240px, agency name/offer, pinned version, numbered workflow links and sibling
   campaigns. Main canvas gets the remaining width; every grid child has min-width:0.
3. Use one large, left-aligned page title, a short explanatory line, and one clear primary action per task.
4. Strategy cards explain “who / problem hypothesis / why / criteria / sources” before a “Build target brief” CTA.
5. Company and people views use calm, wide rows. Contacts are labelled verified/unverified; target approval
   and contact verification are distinct states. Empty fields say “Not recorded”, not invented data.
6. Message view uses a recipient list on the left and content/evidence on the right. Subject/body are editable
   only for eligible drafts. Evidence remains visible; approval and sending stay separate.
7. Search and pagination operate over real scoped rows. Counts mean recorded data, not estimated market size.

## Visual language and tokens

| Token | Value / intent |
|---|---|
| Primary accent | Forest green #17684a; calmer than the demo's bright green, distinct from its branding |
| Accent surface | #e9f5ed for current selections and small status tags |
| Main text | #17251d fallback, with existing app text variables respected |
| Secondary text | #64736b; reserve for labels/help, never as the only indication of a block |
| Border | #dce5de, 1px separators and card outlines |
| Surface | Existing app surface / white fallback |
| Card radius | 12–16px; moderate, not pill-shaped for every component |
| Spacing | 8px rhythm: 8/16/24/32; 18–24px card padding |
| Type | Existing system/app font; 27–42px main titles, 20px card titles, readable 14–16px content |
| Focus / states | Preserve browser/app focus outlines, text labels, selected borders and aria-current |

No Explee logo, copied testimonials, customer photos, bonus offers, market counts or traffic graphics are
included. Colour suggests navigation and emphasis; it never substitutes for verified status or approval.

## Mobile behaviour

Below 900px, the context rail becomes a normal top block and the message panes stack. Recipient lists
remain scrollable within a bounded area. Tables scroll inside their own container, not across the whole
page. Forms and cards fit at 390px. Avoid hover-only actions; use visible links, labels and touch targets.

## Truthful states

- Queued: a saved request waiting for the existing worker. Refresh does not restart research.
- Unreadable/blocked: retain the source status; never swap readers to bypass a challenge.
- Missing/unqualified model: show warnings and manual opportunity input. Do not fabricate cards or progress.
- Coverage: “Market coverage not measured”. Do not copy 40K-company/30%-market labels from the demo.
- Draft saved: “Fresh Gate 3 review required”. Every workspace-edited message must be in the sample.
- Sent/released/attempted: read-only here; route to existing operational review.
- Evidence missing/stale: keep the warning and existing gates; do not imply evidence-cleared copy.

## Implementation map

- Styles: src/paralax/web/static/workspace.css (scoped; no CDN or framework rewrite).
- Templates: agency_setup.html, market_strategy.html, campaign_workspace.html.
- Read models: services/campaign_workspace.py; owned, paginated, no GET side effects.
- Strategy: services/market_strategy.py; our queue, profile versions, index, snapshots/findings and qualified drafter.
- Editing: services/workspace_drafts.py + existing Gate 3 service; no direct send or approval control.
- Standalone visual reference: docs/design/DESIGN_REFERENCE.html, labelled illustrative and with no external assets.

## Review checklist

Can the operator identify the agency versus the target audience? Choose an opportunity or supply their own?
Trace a company to its people and drafts? Inspect the source of a message claim? Tell what is queued,
unknown, unverified or awaiting approval? Complete the flow on mobile without losing context?

The goal is a clear working process and useful intermediate results. Do not hide necessary controls,
present a marketing simulation as real progress, or promise the proprietary data coverage seen in a demo.
