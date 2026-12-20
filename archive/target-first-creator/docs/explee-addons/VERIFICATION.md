# Local verification — inspiration-only correction

This correction starts at the earlier add-on commit `0635dd77ed5bba3b263ba14e502f3cb82a0b8ded`.
No pushed CI or production result is claimed.

- Final SQLite workflow/native-parser/local-index/registry/Contact Finder/web/import/safety regression:
  **96 passed, 1 skipped**. The skipped row-lock concurrency case requires Postgres.
- Final Postgres 17 native contract, upgrade behavior, add-on services, registry, existing safety and web:
  **44 passed**, including the concurrency path and rejection of retired-provider candidate imports.
- Complete local guardrail run: **544 passed**. All nine gates, STOP/DNC and existing holds remain.
- Ruff over `src tests`, Git whitespace checks and locked dependency sync passed.
- SQLite and Postgres upgrade to `a2b194c63d90`, followed by `alembic check`, passed without model drift.
- Built application wheel inspected: no Explee connector filename or `api.explee.com` endpoint in code.
  Source scan finds no Explee API endpoint or key field in the active application.

The new native contract tests prove that all four Explee selections are unregistered, the credential is
absent from AdapterSettings, local lookup makes no HTTP call, results cannot cross business boundaries,
lookup receipts are local/zero-cost, and upgrade disables only retired bindings while preserving saved
receipts and stopping unfinished legacy operations. The web tests exercise manual filter approval,
confirmed LOCAL background lookup, empty-result completion and a 409 for importing retired-provider data.

A Postgres check caught JSON-column equality in an initial DISTINCT query; the query now uses an owned
person-ID subquery, and the final Postgres checks above pass. No test fixture was changed to hide it.
Provider-specific contract tests and the old paid-search UI test are archived because the owner removed
that feature. Their original cases remain intact. Reusable safety cases remain active; new native/UI/
migration tests cover the replacement specification. Archive is excluded from runtime and test discovery.

The full 21-minute suite was not rerun for this correction. Earlier package results are historical and
are not represented as current CI. No real Explee call, replacement paid data vendor, model inference,
external send, production migration, deployment or GO LIVE occurred during this correction.

Official API reference materials and old implementation files are retained only as research/archive.
They are not imported by the platform, packaged in its wheel or instructions to enable the service.
