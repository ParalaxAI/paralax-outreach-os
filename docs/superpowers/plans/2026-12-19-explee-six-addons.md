# Six workflow add-ons — corrected scope

Owner clarification: adopt Explee's workflow ideas, never its service, API, data or campaign execution.
The current implementation and upgrade contract is docs/explee-addons/ADD_ON_CONTEXT.md.

- Keep selective profile refresh, owned business context and immutable campaign/profile references.
- Interpret targeting using our existing LLM client and our own validated filter contract; review first.
- Keep hashed exclusions, owned-contact checks, STOP/DNC and independent verification.
- Keep our durable jobs, status, idempotency and receipts. The add-on contact lookup uses only our
  business-scoped local index. New contact acquisition stays in the existing campaign pipeline.
- Retarget into a replacement campaign with fresh approvals; keep original history and conversations.
- Keep row-audited imports, privacy erasure and retention, with no automatic verification or activation.

Retire Explee registry entries, credential setting, adapters, billing presets and installation instructions.
Deactivate persisted bindings on upgrade. Stop old external jobs without discarding unknown charges or
provider receipts. Preserve old material under archive only; official API docs remain research sources.

Validate native filter drafting, local lookup scope, unavailable-provider behavior, migration on existing
bindings/tasks, all send gates, registry contracts, imports, erasure and retention. No production changes
or paid requests are part of this correction.
