# Local verification — six workflow add-ons

Branch: `feat/explee-workflow-addons`. Add-on base: `a47cd022440f6c0496a1f22033f3e3ba4831e8eb`.
This records local checks, not a pushed CI result or production qualification.

## Final focused checks

- SQLite: **84 passed, 2 skipped**. Includes all add-on unit/HTTP/web tests, retarget guard,
  adapter-registry contract, Contact Finder regression and existing company-import tests.
  The skipped durable paid-intent cases require Postgres and are exercised below.
- Postgres 17: **43 passed**. Includes all new tests, registry compatibility and company-import regression;
  durable provider-reference recovery, conflicting-body replay and uncertain submission are covered.
- Existing core workflow/safety/Explee adapter regression: **19 passed, 3 skipped** on SQLite.
  These Postgres-specific core paths were also checked in the prior core delivery and earlier add-on runs.
- Final complete guardrail rerun: **544 passed**.
- Ruff over `src tests` and Git whitespace checks passed. Locked dependency sync passed.
- SQLite and Postgres `alembic check`: no new upgrade operations detected after migrations.
  Fresh migrations and a populated legacy SQLite upgrade were checked; the latter retained the existing
  in-flight reservation/provider reference and backfilled its new identity field without changing it.
- Staged-source secret scan: no leaks found. No private `.env`, database, virtual environment or key is
  included in the portable delivery.

## Full-suite finding and follow-up

A broader local run before the last fixes finished with **2,959 passed, 5 skipped, 7 deselected and
1 failed**. The failing unchanged registry test requires every registered capability to expose an
explicit fake implementation. Both new capabilities now have fixture-backed fake adapters; they remain
excluded from implicit fallback. The final SQLite/Postgres runs above pass that unchanged registry test
and test that missing fixtures fail visibly. The entire 21-minute suite was not repeated after this
focused correction. No existing test case or fixture was changed to turn the result green.

Final import-regression fixes are also covered by the focused runs: Industry is persisted correctly,
owner-approved import provenance enters the existing research path, replay does not duplicate research
jobs, and imported contacts remain unverified with no message-send job created.

## Browser verification

The actual local app was driven through login/CSRF, friendly filter preparation, filter approval,
explicit acquisition with an injected fake provider, candidate import with row receipt, selective profile
refresh with a fake model and replacement-campaign retarget approval. Desktop and 390px mobile layouts
were checked; no JavaScript errors or horizontal mobile overflow remained. Screenshots are included.
These checks used an isolated local demonstration database with the go-live hold engaged and no worker
performing external calls. They do not count as real-provider or live-model validation.

## Practical boundary

No real Explee key, paid API call, customer data upload, company message, production migration,
deployment, eval waiver or GO LIVE occurred. Saved official documentation describes vendor contracts;
credentialed interoperability and current billing must be checked before owner-approved live activation.
Incomplete vendor coverage, stale employer data, review workload, upstream billing ambiguity and small
outcome samples remain material risks. Unknown paid submissions deliberately stop for reconciliation.
The complete proprietary Explee backend stack has not been established and is not claimed here.
