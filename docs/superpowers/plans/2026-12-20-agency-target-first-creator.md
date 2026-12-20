# Agency prospecting: target-first campaign creation

Owner correction: Paralax is an agency finding prospective clients. A campaign describes a set of
companies to discover/research/contact. It must not start by requesting one prospect website.

Implementation contract:
1. Make /campaigns/new open an audience-first form: target companies/industry, location, buyer roles,
   company characteristics, inclusions/exclusions, agency offer and buyer-problem hypothesis.
2. Agency/sender identity is reusable workspace context, separate from target companies. Reuse an owned
   approved agency profile when chosen, or create the agency profile alongside the first campaign draft.
3. No website is required or fetched in this path. Keep legacy saved creation sessions compatible.
4. Prepare an editable owner-input draft deterministically. Do not let model guesses overwrite explicit
   targeting. One audience covers many companies; additional audiences are optional, not mandatory splits.
5. Review the target brief, then set existing goal/date/channel/budget and submit to Gate 1. Store target
   criteria in campaign.segment and the immutable brief limits snapshot, which the mapper already reads.
6. Prospect websites are collected after company discovery as evidence. Criteria are targeting guidance
   until supported by findings; unknown company characteristics cannot become fabricated message claims.
7. Reuse the existing pipeline, source eligibility, verification, all nine gates and typed GO LIVE.
8. Update current plan/context, tests and portable delivery. Do not introduce an Explee service dependency.

Checks: form needs no website, owner fields survive prepare/review/submission, profile reuse is owned,
repeated campaign creation retains agency identity while audience/geography vary, targeting appears in
approved brief input, invalid/foreign inputs fail, and no research/send begins before brief approval.
No migration is needed: existing creation JSON, profile versions, campaign.segment and brief limits hold
this versioned data. No knowledge-base/testset edits or new qualification exception.
