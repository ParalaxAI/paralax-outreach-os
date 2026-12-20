# Local verification — demo-inspired strategy and connected workspace

Delivery base: `56f510acc3fb1209376041fd6f1414bbbbe641aa` (agency target-first handoff).
These are local checks, not pushed CI, real-model qualification, provider interoperability or production.

- Complete guardrail suite on the current safety changes: **546 passed**.
- Broad SQLite workspace/strategy/agency/legacy workflow/campaign/send-planner/wave-preview regression:
  **113 passed**. Later focused checks cover the additional cases/fixes below.
- Broad Postgres 17 strategy/workspace/agency/campaign/send-planner regression: **105 passed**.
- Final focused SQLite new unit/web/revision-guard checks: **18 passed, 1 skipped**. The skip is the
  production row-lock race, which runs on Postgres.
- Final focused Postgres new unit/web/revision-guard checks: **19 passed**, including real concurrent
  edit-versus-old-approval locking and the failed-job status endpoint.
- Snapshot/raised-bot-check/creator/new-feature focused regression: **37 passed, 1 skipped** on SQLite;
  that same concurrent approval case is exercised on Postgres above.
- Ruff over `src tests`, whitespace and locked dependency sync passed. SQLite and Postgres `alembic check`
  report no new upgrade operations. No dependency or schema migration was added.
- Built wheel contains the connected workspace assets and no retired Explee connector/archive code or
  Explee API endpoint. Retired materials remain outside the runtime package/test discovery.

## Actual browser checks

An isolated app/database with fictional QA records and the go-live hold engaged was driven through:
strategy sources/opportunity card → normal target brief; campaign companies → scoped people → recipient
message/evidence; edit → new pending sample approval. Desktop and 390px mobile layouts fit with internal
table scrolling; no JavaScript errors were observed. Application screenshots are included.

The standalone design HTML was rendered and exported as a three-page PDF; the artifact has no JavaScript
or external assets. Illustrative examples are labelled. It is a design reference, not live campaign data.

## Checks with practical importance

Tests cover request replay, invalid source citations, unqualified/manual opportunity fallback, bounded
competitor reads, cache reuse, raised BotCheck persistence as blocked, foreign/erased IDs, real query
scoping, stale profiles, edited-message inclusion beyond normal sampling, old approval refusal, waiting
job rebinding, attempted/released/stale edit rejection, person erasure of revision/sample text, and all
nine gates/STOP after editing. A concurrent Postgres test proves the old approver waits for the edit
transaction and cannot release the new text.

A new test caught a raised BotCheck being recorded as generic unavailable by the shared snapshot service.
It now has an explicit blocked branch; no alternate reader or challenge solving was introduced. Other
initial failures were fixed in the new test harness/imports without altering baseline test cases/data.

The complete non-live suite was not repeated for this delivery. Counts overlap across commands and must
not be added into a single claimed test total. Earlier delivery/CI results are historical, not current CI.

## External activation boundary

No real Explee/model/provider request, customer upload, payment, message, production migration/deployment,
qualification waiver, GO LIVE, push or merge occurred. Public source/AI paths were exercised with fakes.
Optional opportunity generation remains governed by the existing model budget/qualification policy.
Actual source coverage and quality require the owner's configured environment and reviewed inputs.

Market sizes, traffic, keyword volumes, conversion probabilities and reply/meeting success are not
fabricated or established by the demo. The application retains measured research, independent contact
verification, existing approvals, outbox and all send gates. Manual editing is not semantic fact verification.
