# Local verification — agency target-first campaign creation

This release builds on the inspiration-only correction at `a8ba330de76340b32eea2292efdd9214c68a92f4`.
No pushed CI or production result is claimed.

- Final SQLite agency intake, review, approval hashing, repeated campaign/profile reuse, native workflow,
  legacy saved creator, import, ownership, email-volume and existing campaign services/forms/flow checks:
  **106 passed**.
- Focused agency/creator/add-on/ownership/email-volume checks on Postgres 17: **59 passed**.
- Existing campaign services/forms/approval flow, Market Mapper and Copywriter sender regression:
  **91 passed** on SQLite.
- Complete local guardrail suite: **544 passed**.
- Real local browser flow: target audience/criteria → review → goal/channel/budget → existing brief
  approval queue → agency profile reused for the next audience. Desktop/mobile screenshots recorded,
  390px layout fits, and no JavaScript errors. No website, model or provider call was used by this flow.
- Ruff over `src tests`, Git whitespace checks and locked dependency sync passed. SQLite/Postgres
  `alembic check` passed; no new migration or dependency was needed.

Tests caught the existing limits normalizer discarding new targeting before brief persistence. It now
validates/preserves an optional targeting snapshot while retaining the old shape for older briefs.
The snapshot reaches Market Mapper input and participates in existing approval hashes. Retargeting
updates its role/location/criteria for fresh approval. Pending approval rejects changed target criteria.
Goal/budget edits through the legacy brief form preserve targeting in the next approval snapshot.
Stale agency profiles and foreign agency workspaces fail visibly; repeated request identity rejects
conflicting targeting. Explicit owner criteria are formatted locally, never overwritten by model guesses.

The old website-first page test and instructions are retained intact under archive/target-first-creator/.
Legacy service modes/saved drafts and ownership checks remain active. New tests cover the owner-requested
agency specification rather than keeping obsolete website-first labels in the product.

The full suite was not rerun for this change, and these local checks are not live-model qualification or
CI. No research/send, paid request, Explee integration, production migration/deployment, eval waiver or
GO LIVE occurred. Arbitrary company traits remain research guidance requiring findings/target review.
Earlier provider-removal reference material and official API docs are historical/research only.
