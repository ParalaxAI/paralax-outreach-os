# Explee stack investigation and implications for Paralax

Reviewed 19 December 2026. Scope: public pages, official API contracts and JavaScript explicitly
referenced by the public homepage. No authenticated session, live campaign, paid data lookup,
private source, server filesystem, hidden-service probing or challenge circumvention was used.

## Findings with confidence

| Layer | Evidence and conclusion | Confidence / remaining limit |
|---|---|---|
| Frontend framework | Homepage script URLs under `/_next/static/chunks/`, Next internal strings, React DOM implementation and RSC-related response Vary headers | High: Next.js/React frontend. Does not identify every backend or exact production version. |
| Frontend build | A referenced `turbopack-18_5df4vs6w4n.js` runtime and Turbopack registrations in chunks | High: these shipped assets use Turbopack. Build filename is not a framework version. |
| API documentation | Public docs initialize Scalar with `_integration: fastapi`, and include the FastAPI favicon URL | High: Scalar/FastAPI integration in the docs; strong inference of a Python/FastAPI API layer. Does not establish that every service uses Python. |
| Public API | Official OpenAPI and agent guide document search/enrichment and a separate AutoGTM outreach API with project/campaign/inbox/budget resources | Confirmed interface contracts; implementation language, topology and data stores behind them remain unknown. |
| Monitoring | Sentry SDK code, browser configuration and a Sentry CSP reporting endpoint | High: client-side Sentry integration shipped/configured. Not proof of all backend monitoring. |
| Product analytics | Plausible script wiring at `plausible.explee.com`, Amplitude configuration/instrumentation, GTM configuration in client bundles | Observed frontend integrations. Actual backend routing, retention and deployment ownership unverified. A custom hostname alone does not prove self-hosting. |
| Payments | Stripe Elements integration, Stripe package references, payment state in homepage chunks; Stripe frames observed in the previous browser review | High: Stripe payment UI integrated. No payment or account action performed. |
| Edge infrastructure | Response headers include `cf-ray`/`cf-cache-status`, Cloudflare static paths and Envoy headers | Evidence of Cloudflare in delivery and Envoy along the observed path. Envoy can be intermediary infrastructure; do not assign it to Explee's application architecture. Origin host/Kubernetes/Vercel unknown. |
| Compute/model hosting | [Jobs page](https://jobs.explee.com/) claims owned hardware: 32 GPUs, 3,000+ CPU cores, 0.6 PB NVMe, own models | First-party disclosure, not hardware inspection. GPU type, model families, weights, training, inference server and current utilization unknown. |
| Sending infrastructure | [Head of Email Infrastructure role](https://jobs.explee.com/email-infra) describes thousands of domains, tens of thousands of mailboxes, vendor spend and fleet experiments | First-party operational disclosure. Exact vendors, fleet health, protocols/MTA implementation and present scale unverified. |
| Engineering process | [Developer role](https://jobs.explee.com/ai-native-developer) and About page claim AI-written code, frequent deployments and agents working on product/support/experiments | Company-described process. Deployment counts and quality outcomes not independently audited. |
| Other providers | [Public developer test brief](https://jobs.explee.com/ai-native-developer/test) says about 15 providers across proxies, LLM APIs, enrichment, ads and infrastructure | Describes operational requirements; its example OpenAI alert does not establish their full provider inventory. No test task/API was run. |

## What remains unknown

- Primary transactional database, analytical database, search/vector engine and database schema.
- Redis/Celery/Kafka or any queue/orchestrator choice; worker topology and scheduler implementation.
- Scraper framework, refresh policy, source inventory, permissions and entity-resolution algorithms.
- Exact LLMs, embedding/reranking models, prompts, inference engine, eval design and training procedure.
- Hosting provider, containers, deployment platform and topology behind the edge.
- Email vendors, verified delivery/inbox performance and current cost per profitable acquisition.

The hiring test mentions ClickHouse as terminology transcription software mishears. That is not
sufficient proof that ClickHouse is in the production database stack. Similarly, homepage chunk
`26db4-2whs0oh.js` contains `supabase.com` as an example domain in a placeholder rotation alongside
Consolto, Linear and others. It is not a Supabase integration finding. Search results about the
older animated-video business named Explee must not be attributed to this AI sales product.

Explee's private implementation cannot be fully reconstructed from frontend code: server-side
algorithms and models are not sent to the browser. Additional tools do not remove this evidence limit.
Public technical disclosures or explicitly supplied server artifacts would be needed to close it.

## Artifact and REA method

Applied the [reverse-engineer-anything skill](https://github.com/morluto/rea/blob/main/.agents/skills/reverse-engineer-anything/SKILL.md)
at repository revision `ca2428d12b91cb6f892c8b21a59aedddca242a05`.
Used published `rea-agents` CLI 7.2.0 in a separate workspace tool folder; no MCP registration,
agent config replacement, native engine installation or target-code execution.

The capture contains homepage HTML, response headers, and 42 directly referenced Next.js chunks.
`artifact-manifest.json` records each downloaded bundle's URL, byte count and SHA-256;
`marker-ledger.json` records supporting literal locations as character offsets, not runtime events.
Public job-page extracts are saved in `public-stack-sources.json` and
`email-infrastructure-sources.json`.

REA analyzed two selected client files (`0p80i0iczuaks.js`, `1u7zg8blh4ql-.js`) using
`semantic_analysis=structure-only`. The immutable Evidence is `rea-evidence.json`, ID:
`ev_42fc052d4266d0640fc191caa8db1a36903ab5ef923e4cedb8255a934b2f26c3`.
It parsed two files / 61,439 text bytes with no parse failures and visited 16,905 AST nodes.
It reported zero recovered modules, 17 findings and incomplete graph coverage; it did not recover
a complete Turbopack application or semantic call graph. The inventory at analysis time contained
28 files, with 26 unselected; the capture subsequently completed to 42 scripts. The Evidence is
therefore an earlier selected snapshot, not a claim to analyze all captured bundles.

Direct text inspection of additional captured bundles and official contracts supports the table.
These observations remain separate from REA's parse output. No static string is treated as proof
that the corresponding code ran or that an endpoint was called. `rea-summary.json` retains the
summary view. No persistent native or browser analysis session was opened by REA.

Question status: frontend stack **partially answered**; API behavior **documented**;
compute/sending operations **first-party disclosed**; entire private backend stack **unresolved**.

## Practical implications

1. Keep Paralax's existing Python/FastAPI backend and Jinja UI. React/Next is not necessary to
   implement this workflow; a rewrite would defer useful behavior and add migration risk.
2. Extend the shared company store and snapshots first. This captures the benefit of index-first
   retrieval without trying to replicate a hundreds-of-millions-row proprietary database.
3. Borrow data services through adapters while preserving local ownership of identity, evidence,
   approvals and spend records. Provider outages must degrade discovery, not disable the platform.
4. Make sending readiness and real spend visible before increasing discovery volume. More leads
   are useless if contacts cannot be verified or healthy accounts cannot send within limits.
5. Test model/data providers on UAE English/Arabic examples and actual outcomes. Buying GPUs or
   adopting a rumored database does not establish better fit or lower total operating cost.
6. Adopt measured product experiments and reversible releases. Explee's claims of unattended
   shipping do not establish that removing Paralax's approvals/evals would be beneficial.
