# Demo-inspired agency strategy and connected campaign workspace

Source: the user's 118-second Explee screen recording. Observed at 0:11 seller context; 0:24 positioning,
search phrases and competitor candidates; 0:33 audience/use-case/pain/criteria cards; 0:47 company table;
0:59 decision-makers; 1:39 recipient-specific editable draft; 1:46 payment/activation. No private stack,
verified market counts, real send, replies or learning were established by the recording.

Owner-authorized scope: implement these workflow/UX ideas in OUR stack, retain target-first agency
creation and no Explee service dependency, and deliver complete ZIP plus a separate design inspiration file.

Implementation:
1. Separate owned agency setup from campaigns so opportunity exploration does not first require inventing
   an audience. Store approved owner-provided identity/offer in existing profile versions.
2. Persist bounded strategy runs with our existing WorkflowOperation/job queue. Owner supplies product
   category, value proposition/search phrases, target geography and optional competitor URLs. Reuse local
   indexed competitor candidates and permitted site snapshots, with provenance and blocked-site warnings.
   Competitor candidates remain hypotheses until owner review; no invented traffic, sizes, counts or shares.
3. Optional opportunity generation reuses the existing Brief Drafter/schema and its qualification gate.
   Missing/unqualified model leaves explicit manual opportunity input available, not fabricated output.
   Selecting a card creates an ordinary editable agency target brief; GO LIVE/gates remain unchanged.
4. Build an owned campaign workspace: strategy summary and persistent agency/campaign context, then linked
   Companies/People/Messages tabs. Use real scoped rows, pagination/search, company/person filters, evidence
   and independent verification/status badges. GETs have no external calls or mutation.
5. Editable pre-release draft panel: admin-only, optimistic hash/replay protection, no send attempts in the
   batch, retain claims/playbook lineage, return old pending sample and require a new Gate 3 snapshot that
   MUST include the edited message. Rebind only existing waiting jobs; never send/approve from edit action.
6. Scope erasure/retention to new operation payloads through existing privacy hooks. Link strategy source
   references to stored snapshots/findings; research hypotheses cannot become prospect message evidence.
7. New scoped CSS with persistent context, spacious tables/cards, split draft/evidence pane, truthful loading,
   no copied branding/marketing counts, and stacked mobile views. CSP stays self-only.
8. Deliver DESIGN_INSPIRATION.md plus standalone HTML visual reference, updated context/plan/verification,
   full source and compatible patches/bundles in a new ZIP. Preserve prior handoffs and archive old material.

Verification: owned setup/replay; bounded research/cache/blocked handling; qualified/fake-model citations;
manual opportunities; card-to-Gate1 flow; foreign IDs/erased people; company→person→message filtering;
draft edit stale/attempted/released rejection and forced approval coverage; existing safety/creator/batch
regressions; SQLite/Postgres drift; desktop/mobile browser journey; complete guardrails and secret scans.
No new dependency or schema migration is expected. No production deployment, paid request, real send,
qualification waiver or automatic campaign activation is authorized by this build.
