# Explee backend investigation: scraper, models and verification

Reviewed 20 December 2026. This is a research supplement to the delivered platform, not a claim to have recovered Explee's source code or an instruction to integrate its service.

## Result

Public evidence identifies parts of the data and verification workflow. It does not identify the private crawler implementation, model families/weights/prompts, verification vendors, databases or queues. Browser API reverse engineering cannot reveal server-side implementation that is never returned to the browser.

## What was actually done with Reverse API Engineer

- Read the requested repository's README, skill and browser-capture implementation.
- Installed `reverse-api-engineer==0.17.0` in an isolated workspace tool environment; no Paralax dependencies were changed.
- Ran its version command, Explee history lookup and headless agent dry-run. Version and preflight succeeded; history contained no Explee captures. The default would use Chrome MCP with the Claude SDK; the preflight warned that `ANTHROPIC_API_KEY` was not set. This does not establish whether another authentication method is available.
- No live RAE agent capture, HAR capture or generated API client was produced. No model-generation request was made. This is not a successful private-API reconstruction.
- The skill explicitly says to skip this workflow when an official API covers the task. Explee's official schema already documents the relevant public enrichment and outreach contracts, so it was fetched directly instead of generating another client.
- The inspected manual recorder includes stealth features. They were not run. No challenge was solved or worked around, and no protected/internal route was probed.

Tool sources: [README](https://github.com/kalil0321/reverse-api-engineer), [skill](https://github.com/kalil0321/reverse-api-engineer/blob/main/skills/reverse-api-engineer/SKILL.md), [manual recorder](https://github.com/kalil0321/reverse-api-engineer/blob/main/src/reverse_api/browser.py).

## Evidence, layer by layer

### Scraping and company/contact data

**First-party disclosure:** Explee's [privacy policy](https://explee.com/privacy-policy), updated 14 December 2026, lists business directories and registries, public corporate information, professional publications/announcements, company websites and other public professional sources. It also says professional contact details, roles and employer information may come from data providers.

Their [email infrastructure hiring page](https://jobs.explee.com/email-infra) claims they run a GPU cluster and “scrape the entire internet” to target messages. That wording establishes a company claim, not comprehensive coverage or a reproducible crawler design.

**Unknown:** scraper library, fetch/browser split, proxy vendors, refresh schedules, crawl frontier, robots enforcement implementation, extraction algorithms, entity resolution and named contact-data providers. No evidence establishes Firecrawl, Scrapling, Scrapy, Playwright, Puppeteer or another specific crawler as their backend.

**Search-result trap:** indexed database landing-page snippets described an agent reading at least five pages plus professional networks/maps/registries. Fetching the Kuwait result redirected to the homepage. The snippet was not treated as a current verified workflow or a basis for a five-page requirement in Paralax.

### AI models

The [jobs homepage](https://jobs.explee.com/) claims “our own hardware: 32 GPUs, 3,000+ CPU cores, 0.6 PB NVMe, our own models.” The outreach homepage also claims its own GPU cluster. These are first-party operational disclosures, not an independent infrastructure audit.

**Unknown:** model names, parameter counts, base models, weights, fine-tuning, embeddings, reranker, prompts, inference engine and which task uses which model. “Own models” does not establish training from scratch or that every task runs locally.

**Product separation:** [hire.explee.com/sub-processors](https://hire.explee.com/sub-processors) names Anthropic for its Slack/Microsoft Teams AI employee. That page explicitly covers a different product. It is not proof that the outreach product uses Anthropic, nor proof of any particular Claude model.

### Email enrichment and verification

Fresh source: [official OpenAPI](https://api.explee.com/public/api/openapi.json), also presented in the [official API documentation](https://api.explee.com/public/api/docs).

`POST /public/api/v1/enrich/email` documents lookup by first name, last name and company domain:

| Preset | What Explee documents | Published claim |
| --- | --- | --- |
| basic | Single provider; pattern-based lookup | 1.5 credits; approximately 50% success |
| premium | Six providers with cross-validation | 5 credits; approximately 78% success |

The documented success rates are Explee's figures. They are not independently measured deliverability, precision or inbox-placement rates. Provider names, evaluation sample, cross-validation algorithm and disagreement handling are undisclosed. The endpoint says it charges only when an email is found.

`EnrichEmailResponse.email_status` exposes `valid`, `catch_all` and `catch_all_valid` (or null). The schema names these validation states but does not explain the test that distinguishes `catch_all_valid` from `catch_all`. Do not translate it automatically into “safe to send.”

`POST /public/api/v1/autogtm/campaigns/import` documents:

- Imported contacts have required identity/company fields; LinkedIn URL is recommended for enrichment from their contact base.
- Already-contacted duplicates within the project and do-not-contact entries are dropped.
- The copy brief and a generated sample email undergo moderation before the import is queued; refused checks return 422 and checks unable to finish return 503, with no import in either case.
- **“Emails are verified at send time at Explee's cost.”** This statement applies to the documented imported-lead workflow; it does not prove the exact verification implementation for every other path.
- The import is asynchronous and exposes a task ID, status polling and per-row outcomes. Idempotency behavior is explicitly documented.

**Still unknown:** whether verification uses SMTP probing, historical data, additional providers or a combination; catch-all resolution; retry/greylisting policy; verification TTL; false-positive rate; bounce/suppression propagation details. An email status is not proof that its owner is still at the company or has agreed to receive outreach.

### Sending and deliverability

Their [Head of Email Infrastructure page](https://jobs.explee.com/email-infra) describes thousands of domains, tens of thousands of mailboxes, vendor audits and fleet experiments. It names cost per 1,000 sends as a metric with reply rate as a constraint. Its [Email Infra Engineer page](https://jobs.explee.com/email-engineer) discusses mailbox wear, warm-up and vendor performance. These describe operating practices, not named MTA software or current measured inbox placement.

The pages publish different volume figures and date contexts. They should not be combined into one independently verified present-day scale estimate.

## Existing frontend evidence rechecked

The earlier investigation captured 42 homepage-referenced JavaScript chunks and documented Next.js/React/Turbopack, client monitoring/analytics and Stripe UI. It also found Scalar/FastAPI documentation integration. Those are evidence about the shipped client and public docs, not a complete backend inventory.

A bounded literal scan of those saved chunks found no corroborating named backend scraper, model or verification vendor from the candidate list examined. This is a limited negative observation, not proof that any vendor is absent. Two `clearout` substring matches were the monitoring method `_clearOutcomes`, not the Clearout email-verification service. React's `resolved_model` strings likewise do not identify an AI model.

Earlier evidence: `docs/research/explee/public-stack-evidence.md` in this repository. The chunks were captured previously, not recaptured in this follow-up.

## What this means for Paralax

1. **Keep reusable company records and dated snapshots.** Explee discloses multiple data-source categories; the transferable behavior is aggregating and reusing evidence. Its private data inventory has not been recovered, and the same coverage cannot be promised.
2. **Keep discovery separate from verification.** Paralax already has NeverBounce/ZeroBounce adapters and contact-verification lineage. This is an implementation choice in our code, not a claim those are Explee's vendors. A vendor-found address still needs our checks.
3. **Review verification freshness at the actual send boundary.** Explee explicitly documents send-time verification for imports. Paralax's Contact Finder currently reuses fresh verification and rechecks older results (default 30 days); that function alone does not prove freshness is enforced again after a long wait for approval. Audit the complete send path before claiming equivalent behavior. Any change should use the existing queue and gates, not add network work inside a long database send transaction.
4. **Cross-validation is a benchmark candidate, not a reason to buy six vendors.** Evaluate additional lookups only for unresolved contacts, within budgets, with explicit disagreement handling. Compare cost per independently verified contact and later bounces. Multiple providers may share stale upstream data, so agreement is not necessarily independent evidence. This recommendation is our adaptation of their disclosed premium method, not a recovered proprietary algorithm.
5. **Retain explicit risk states.** Preserve catch-all/unknown status, verifier, timestamp, source and current-employer evidence. Keep existing approval rules. No claimed Explee status should loosen them.
6. **Choose models by our evals.** There is no evidence-based reason to change Paralax's model/provider stack to a guessed Explee model or buy GPUs. Owned inference introduces utilization, maintenance and quality risks without establishing better UAE outcomes.

These are research findings and candidate follow-ups. No platform code, playbook, send policy, active campaign or provider binding was changed during this investigation. Explee remains inspiration only.

## Evidence record and limits

Portable evidence is in `docs/research/explee/backend-followup-evidence/`: the current OpenAPI, capture URL/time/hash, RAE preflight/history, static-marker ledger, and extracted first-party pages. These are research snapshots, not runtime configuration. Only public documentation was requested; no enrichment, verification, import, paid data lookup or send endpoint was called.

An MP4 shows UI states but contains no HTTP request bodies or server implementation. A properly redacted, authorized HAR from the same demo could add actual endpoint ordering, job states, returned fields and visible errors. It would still not disclose private models, crawler source or vendor identities unless the server returns them. No such HAR was supplied or produced here.
