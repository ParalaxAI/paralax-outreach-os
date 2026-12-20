# Owner clarification: workflow inspiration only

The owner clarified in this conversation that “integrate Explee” means adopting its workflow and
structure, not using its product or APIs. This supersedes earlier recommendations to bind it as a
company/contact source, filter parser or enrichment service, including historical H6 references.

Implementation: retire the four external connectors and credential setting; use the existing LLM client
for reviewed filter drafts, own database/queue for local lookup and progress, and the existing discovery
and Contact Finder pipeline for new prospects. Preserve approvals, verification, evidence and all gates.

Deactivate persisted external bindings and stop unfinished legacy lookup tasks through migration
`a2b194c63d90`. Preserve unknown charges and saved task receipts for manual reconciliation; no silent
reset, refund, external retry or new replacement provider. No production deployment occurred.

Keep official API docs as requested research references and old code/tests under archive, outside runtime
and test discovery. Active package instructions must state no Explee service/key is required.
