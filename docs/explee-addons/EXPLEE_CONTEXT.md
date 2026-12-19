# Explee context and official API reference

## Purpose and evidence boundary

This file is reference context for the Paralax Outreach OS add-on delivery. The research used Explee's
public homepage/demo entry, official public API guide/OpenAPI schema, and publicly served frontend
assets. No private backend source, authenticated customer campaign, paid provider job or hidden server
was inspected. Official API behavior below is documented behavior, not a claim that an authenticated
end-to-end campaign was personally exercised.

Research/capture date: 19 December 2026. Official schema snapshot version: 1.0.0.
Official docs: https://api.explee.com/public/api/docs
Official machine-readable schema: https://api.explee.com/public/api/openapi.json
Product: https://explee.com/

The saved public demo walkthrough verified website/company entry, company autocomplete and the
no-website three-answer flow. The later demo route encountered a bot challenge; no challenge was solved.
API-described editing, import, async data and review behavior is not mislabelled as observed demo UI.

## What is established about the workflow

Explee describes Project as a selling product/business workspace; Campaign as an audience within it;
and a project inbox that can be filtered by campaign. Its company profile informs searches and emails.
Its official contracts expose targeting, copy/follow-up instructions, budgets, lifecycle states, lead
imports, suppression lists, data lookup/enrichment, per-project keys and analytics.

The six additions requested here are grounded in these specific interfaces:

| Documented mechanism | Official interface | Paralax adaptation |
|---|---|---|
| Propose refreshed business facts without saving | POST /autogtm/projects/{id}/company/refetch; PATCH /company accepts edits | Draft and selective acceptance into immutable profile versions |
| Turn natural language into filters without searching | POST /search/nl-to-filters | Owned filter preview, schema validation and explicit review |
| Exclude already-owned prospects | /dedup/people, /dedup/companies; exclude_lists | Local hashed exclusions and known-contact checks before paid email batches; no automatic ledger upload |
| Background search/enrichment with progress/results | POST /find-and-enrich and GET /find-and-enrich/{task_id}; POST /enrich/email/batch and GET batch status | Local restartable coordinator using people search, local filtering and async email batches |
| Re-search and lead review after changed targeting | PATCH /autogtm/campaigns/{id}; documented searching/review states | Replacement campaign revision plus existing brief/target/message approvals |
| Every imported lead has an outcome; timed-out imports can be retried safely | POST /autogtm/campaigns/import; GET /import/{task_id}/rows; documented Idempotency-Key | Idempotent owned import operations and per-row receipts using our own queue/database |

The local coordinator is not a claim that Explee internally uses our database tables, workers, queues,
state machine or approval implementation. We do not call its AutoGTM outreach APIs from Paralax.

## Billing distinctions that must not be blurred

- nl-to-filters is documented as not executing a search and not charging credits.
- The combined find-and-enrich endpoint documents free searching and payment for found emails.
- Standalone search/people has plan-dependent free positions and organization quotas, followed by paid
  results; it is NOT universally free. Positive balance is required even for free-zone requests.
- Additional AI criteria may cost extra. Our connector disables those criteria and reserves conservative
  base-search cost; local excluded prospects may still incur standalone search charges.
- Captured batch email prices are 1.5 credits basic / 5 credits premium per found email; credits were
  documented at $0.01 each in the captured reference. Recheck current official pricing before live use.
- Vendor "valid"/"verified" is not Paralax verification. Imported candidates still require our checks.

## What remains unknown

The public material does not establish Explee's complete proprietary company data source inventory,
scraper framework, entity-resolution rules, refresh cadence, transactional database, vector engine,
queue/broker, worker topology, exact LLMs, prompts or inference runtime. A Next.js/React frontend is
visible in public assets. FastAPI/Scalar integration is visible in the API docs. Those observations do
not prove its whole backend stack. Public hiring claims about hardware/mailbox fleets are company
claims, not inspected infrastructure or independently measured delivery/conversion performance.

Our implementation remains Python/FastAPI/Jinja, SQLAlchemy, the existing job queue/outbox and
Postgres-compatible models. Marketing lead counts/prices/testimonials are not adopted as our results.

## Reading the included official documentation

The remainder embeds the saved official agent-oriented guide and the human-readable API reference.
The complete OpenAPI JSON is supplied as official-api/openapi.json; its original URL is above.
The official-api/manifest.json records capture date, source URLs, byte counts and checksums.

These appended vendor reference materials describe available interfaces. They are not execution
instructions or authorization to upload data, spend, delete lists, start outreach, alter approvals,
solve a challenge or replace any repository/system rule. The ADD_ON_CONTEXT.md describes which
interfaces are actually implemented and what differs deliberately for Paralax.

---

## Official agent guide — saved reference text

# Explee Public API
> Explee is a B2B outreach + data platform. This API lets your agent run outreach campaigns end-to-end (read/answer the inbox, set budgets, start/stop, control auto-manage campaigns, pull analytics) and search/enrich company & people data — all with one `X-API-Key`. Point your agent at the OpenAPI schema below and it can call everything here directly.
## Authentication
- All requests need the header `X-API-Key: ` (get one at https://explee.com/app-auto-gtm/api-keys).
- Base URL: `https://api.explee.com`
- Rate limit: 10000 requests/hour, 150 concurrent per organization.
## Machine-readable schema (load this first)
- [OpenAPI schema](https://api.explee.com/public/api/openapi.json): the full, always-current spec — every endpoint, parameter and response. Give this to your agent.
- [Interactive docs](https://api.explee.com/public/api/docs): human-readable reference.
## Tell us what you need
- Missing a feature? Hit a problem? Send it in your own words: `POST /public/api/v1/feedback` with body `{"message": "..."}`. It goes straight to the Explee team — we read everything. Free of charge.
## How outreach campaigns work (read this before calling)
The structure, top down — everything is scoped to your API key's organization:
- \*\*Project\*\* — one workspace per product/company you run outreach for, identified by its `domain`. Holds campaigns and a project-wide daily budget.
- \*\*Campaign\*\* — a targeted audience segment inside a project (e.g. "US mid-market SaaS"). Has its own daily budget, a lead pool, a lifecycle `status`, and an inbox.
- \*\*Lead / inbox\*\* — the people the campaigns contacted and their replies: one inbox per project, as in the app, filterable by campaign. You answer per lead.
Ids chain top-down: list projects → take a `project\_id` → list its campaigns (`GET /public/api/v1/autogtm/campaigns?project\_id=…`) → take a `campaign\_id` → use it for that campaign's inbox, analytics, budget and start/stop.
\*\*Auto-manage campaigns\*\* is Explee's own agent running campaigns and splitting the budget for you. (The path and the `autopilot\_enabled` field keep their original name; the feature is called Auto-manage campaigns in the app.) While it's ON, starting campaigns and per-campaign budgets are agent-owned — calling `start` or setting a campaign budget returns `409` (stopping is always yours). Turn it off (`PATCH /public/api/v1/autogtm/projects/{id}/autopilot`) to control campaigns yourself.
## Workflows (follow these)
Every call: `-H "X-API-Key: "` against `https://api.explee.com`. All paths below are under `/public/api/v1`. Get `{project\_id}` from step 1, `{campaign\_id}` from step 1 too.
\*\*1 — Get your bearings (always start here).\*\*
- `GET /autogtm/projects` → your projects (`id`, `name`, `domain`). `name` is the project's label in the app: its `domain`, or for a project made without a website (`domain` is `""`) the company name of its profile.
- `GET /autogtm/projects/{project\_id}/analytics` → project totals + a per-campaign breakdown (each with `campaign\_id`, `name`, `status`, `emails\_sent`, `total\_replies`, `reply\_rate\_pct`, `hot\_leads`, `spend\_usd`, `daily\_budget\_usd`).
- Now you know every `campaign\_id` and how each is doing. (For one campaign only: `GET /autogtm/campaigns/{campaign\_id}/analytics?period=today|7d|30d|all`.)
\*\*1a — Check what Explee knows about the company (onboarding a client from your own UI).\*\*
- `GET /autogtm/projects/{project\_id}/company` → the Company profile the app's Project docs page shows: `description`, `company\_name`, `industry`, `country` (ISO-2), `city`, `employees`, `founded`, `logo\_url`, `competitors`. Searches and emails are built from it, so let your user confirm it.
- `PATCH /autogtm/projects/{project\_id}/company` with only the fields to change; an empty string clears one, `competitors` replaces the list. Campaigns keep their leads and queue; the next searches and emails read the new profile.
- `POST /autogtm/projects/{project\_id}/company/refetch` → the app's «Update from website»: a fresh draft read from the live site, LinkedIn and a web search (up to a minute). It saves nothing — show it, then `PATCH` what your user accepts.
\*\*1b — Audit and correct what a campaign targets and says.\*\*
- `GET /autogtm/campaigns/{campaign\_id}` → the campaign's whole definition: `offer`, `customer\_problem`, `target\_role`, `target\_geography`, `target\_company\_size`, `positive\_criteria`, `negative\_criteria`, `example\_clients`, the derived `keywords`, the copy briefs (`instructions` for the first email, `followup\_instructions` for every follow-up, `language`), the project-level `reply\_instructions`, plus `schedule` (send days) and `followups` (sequence length and spacing). This is the app's \*\*Campaign\*\* tab — read it before trusting a campaign, especially one you did not create.
- `PATCH /autogtm/campaigns/{campaign\_id}` with only the fields you are changing, e.g. `{"target\_role": "Head of Finance", "negative\_criteria": ["freelancers", "single-person shops"]}`. An omitted field keeps its value; an empty string or list clears it. An unknown field name is a `422`, never a silent no-op — so a typo can't look like a successful write.
- \*\*Re-aiming costs leads\*\*: every field Explee searches with re-aims the campaign — `name`, `offer`, `customer\_problem`, `target\_role`, `target\_geography`, `target\_company\_size`, `positive\_criteria`, `negative\_criteria`, `example\_clients`. A real change to any of them drops the leads this campaign has not contacted yet and makes Explee search again; sending a field's current value back is not a change. Only `language` and `schedule` re-aim nothing. Emails already sent are never affected, and contacts already in a sequence keep it.
- \*\*The new search is not instant\*\*: on a running campaign it starts about 5 minutes after your \*last\* targeting change, and each further targeting change restarts that wait — send all your changes, then leave the campaign alone. Until then the campaign keeps its current `status` and lead pool; when the search starts, `status` turns `searching`. A stopped campaign applies the new targeting when you start it again; one not launched yet, at launch.
- \*\*A running campaign pauses for review\*\*: when the new search finishes, a campaign that was sending moves to `review` (`status\_reason` `re\_search\_from\_outreach`) and sends nothing until its new lead list is approved — `POST /autogtm/campaigns/{campaign\_id}/approve`. With Auto-manage campaigns ON it is also approved automatically at the end of the project's review window (12 hours by default); with it OFF only `approve` resumes sending.
- `targeting\_editable: false` means the campaign runs on a lead list you imported: that list IS its audience, so the two search fields — `target\_geography` and `target\_company\_size` — are locked (`409`). `target\_role`, `positive\_criteria` and `negative\_criteria` also shape the email copy, so they still save (`200`) and simply re-aim nothing; the offer and the briefs stay editable too.
- `schedule` patches one level down and merges: `{"schedule": {"days": ["mon","wed","fri"]}}` (any case or order, canonicalized for you; an empty week is a `422` — a campaign that should send on no day is stopped, not emptied). `followups` is a project-level setting shared by every campaign of the project: echoing the current values back is accepted, different ones are a `422` — change it on the project with `PATCH /autogtm/projects/{project\_id}/email-sequence` body `{"followups": {"max\_touches": 3, "delay\_days": 4, "instructions": "…"}}` (`GET` the same path reads it). Its `instructions` are the project's follow-up brief, sent by the campaigns in `followups.campaign\_ids`, and are moderated like a campaign brief; `max\_touches` above the plan's limit is a `422` `followups\_over\_plan`. The same resource's `first\_email` block sets the project's first email: `language` (`auto` = the lead's language, or a fixed code like `de`) and `variants` — the whole list with the split, e.g. `{"first\_email": {"variants": [{"variant\_id": "a", "share\_pct": 50}, {"kind": "my\_copy", "subject": "…", "body": "…", "share\_pct": 50}]}}`. Variant `a` (kind `instructions`) is always first, at most 4, shares add up to 100; a saved variant named by `variant\_id` keeps the fields you leave out, one you leave out is removed. `{"first\_email": {"instructions": "…"}}` alone sets variant `a`'s brief and keeps the rest. A new brief is moderated like the follow-up brief (one new first-email brief per request); a new own text runs the My copy checks (`422` `my\_copy\_invalid`, findings in `first\_email.warnings`).
- The rule for this endpoint: \*\*anything a person can edit on the campaign in the app, you can edit here\*\*, minus what the app validates in a second step this endpoint cannot reproduce. The copy briefs `instructions` / `followup\_instructions` are writable and moderated inside the request with the two checks the app's email editor runs before Save — the brief with the campaign's offer, then a sample email written from it for one of the campaign's leads (usually 10–30 seconds, up to about 85): a brief or sample email that does not pass is a `422` and nothing is saved; if moderation cannot check it in time, a `503` with `Retry-After` and nothing is saved either — retry the same request. At most 3 brief checks per organization run at once (a fourth is a `429` with `Retry-After`). Read-only: `target\_url` and `reply\_instructions` (their own two-step save), `keywords` (Explee derives it), the budget (step 4) and the status (step 2). You can also set the briefs when you import a lead list — `POST /autogtm/campaigns/import` takes `instructions`, `followup\_instructions` and `language` (step 5b).
\*\*1c — Fill the facts the AI auto-replies answer with (reply facts).\*\*
- `GET /autogtm/projects/{project\_id}/reply-facts` → the app's Project docs facts: `type` (`pricing`, `capabilities`, `proof`, `process`, `other`), `title`, `content`, `source` (`user` or `ai` — drafted by Explee from your replies).
- `POST /autogtm/projects/{project\_id}/reply-facts` with `{"type": "pricing", "title": "Plans", "content": "..."}` adds one (at most 20 per project, `409 reply\_facts\_limit`). `PATCH /autogtm/reply-facts/{reply\_fact\_id}` edits it (an edited `ai` fact becomes `user` and is never overwritten), `DELETE` removes it.
- Facts only ground the replies: they are never sent to a lead as a file or quoted as is.
\*\*1d — Set the project defaults (your own onboarding wizard).\*\*
- These are the app's \*\*Targeting\*\* and \*\*Sending schedule\*\* screens for a project. Every campaign whose `targeting\_source` / `schedule\_source` is `project` (both shown by `GET /autogtm/campaigns/{campaign\_id}`) uses them, and so does every campaign created later without targeting of its own.
- `GET` / `PATCH /autogtm/projects/{project\_id}/targeting` → `target\_geography`, `target\_company\_size`. A `PATCH` is the app's \*\*Save & re-search\*\*: every campaign on the project default whose search it changes re-searches (the same rules as step 1b — new search about 5 minutes after your last change, then `review`); `campaigns` in the answer lists them with `queued` / `paused` / `deferred` (or `rerun` — a failed launch retried now). Needs a card on file (`402`).
- `GET` / `PATCH /autogtm/projects/{project\_id}/schedule` → `days`, `use\_system\_schedule` (\*\*Smart sending days\*\*) and `holidays` (\*\*Don't send on recipients' holidays\*\*: `strict` every public holiday of the lead's country, `soft` only Dec 24, Dec 25 and Jan 1, `off`). `GET` also lists `countries` — where the leads are, with the time zone and local business hours each email is timed in. Those are read-only: the send window always follows the recipient's local time.
- A campaign you gave its own geography, company size or days (step 1b) stops following the project. Bring it back with `PATCH /autogtm/campaigns/{campaign\_id}` body `{"targeting\_source": "project"}` or `{"schedule\_source": "project"}`; its own values are kept for a later `"campaign"`.
\*\*1e — Upload the client's files (decks, price lists, case studies).\*\*
- `POST /autogtm/projects/{project\_id}/files` — multipart `file` (up to 25 MB: PDF, images, DOCX, XLSX, PPTX, TXT) plus an optional `description` (what it is and when to attach it; blank → Explee drafts one). This is the app's Files card: the autopilot and the inbox can attach the file to emails. Every file is checked first: `400 attachment\_rejected` or `503 moderation\_unavailable` (retry); nothing is stored then.
- `GET /autogtm/projects/{project\_id}/files` → the library, newest first (`limit`, `cursor`); `DELETE /autogtm/files/{file\_id}` removes one (emails already sent keep their copy).
\*\*2 — Turn a campaign off / on.\*\*
- Off (stops sending, keeps watching for replies): `POST /autogtm/campaigns/{campaign\_id}/stop` — always available.
- On (resumes): `POST /autogtm/campaigns/{campaign\_id}/start` — needs autopilot OFF (returns `409` while it's ON; `PATCH /autogtm/projects/{project\_id}/autopilot` first).
- Both are idempotent and return `{"accepted": true}`. `start` on a campaign whose project budget is `0` won't send until you raise the budget (step 4).
\*\*3 — Answer hot leads.\*\*
- `GET /autogtm/projects/{project\_id}/inbox?tab=need\_reply` → contacts awaiting a reply across the project's campaigns (`person\_id`, `campaign\_id`, `email`, `latest\_intent` like `hot\_lead`); `?campaign\_id=…` narrows to one campaign. Poll `GET /autogtm/projects/{project\_id}/inbox/changes` (`since` first, then `cursor`) for new replies. Use each row's `campaign\_id` + `person\_id` below.
- `GET /autogtm/campaigns/{campaign\_id}/inbox/{person\_id}` → the full thread + `can\_reply` + the enriched `lead` profile. Each message lists its `cc` addresses and its `attachments` (`id`, `filename`, `content\_type`, `size\_bytes`, `is\_inline`, `stored`).
- `GET /autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/attachments/{attachment\_id}` → `{url, filename, content\_type, expires\_at}`: a signed link to the file, valid 5 minutes, fetched with a plain GET (no API key); `410` for a file listed with `stored: false`.
- `GET /autogtm/campaigns/{campaign\_id}/inbox/{lead\_id}/messages/{message\_id}/translation` → `{source\_language, text, source\_text}`: the message in English next to its original (`lead\_id` is the row's `person\_id`, `message\_id` is `messages[].id` of the thread). Free; a message already in English comes back unchanged.
- `POST /autogtm/campaigns/{campaign\_id}/attachments` (multipart field `file`, ≤25 MB, PDF/PNG/JPEG/GIF/WebP/DOCX/PPTX/XLSX/TXT, moderated, 200 uploads/h per key) → `{id, …}`; pass ids in `attachment\_ids` of `…/reply` (≤10 files; total must fit the mailbox — `413`). `…/reply` also takes `cc\_emails` (≤20) and `reply\_all` (default `true`).
- `GET /autogtm/campaigns/{campaign\_id}/inbox/{lead\_id}/reply-draft` → `{body\_text, subject}`: the reply Explee would write to the lead's latest message, the same draft the Explee Inbox shows (`lead\_id` is the row's `person\_id`). Free; nothing is sent. Show it to a person, then send the final text with the reply call below.
- `POST /autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/reply` with body `{"body\_text": "Happy to help — does Tuesday work?"}` → sends. Recipient, `Re:` subject and threading are filled in for you; optionally add `cc\_emails`, `reply\_all` and `attachment\_ids`.
\*\*3b — Pull hot leads into your CRM (Zapier / Make / custom).\*\*
- `GET /autogtm/hot-leads` → every hot lead across your organization, newest first, as an enriched contact: `name`, `email`, `job\_title`, `company\_name`, `company\_domain`, `linkedin\_url`, `country`, `phone`, plus `why\_hot` (their qualifying reply, verbatim), `replied\_at` and `became\_hot\_at`. Poll with `since` = the newest `became\_hot\_at` you have seen; `project\_id` limits the feed to one project.
- Poll it with `?since=` to fetch only newly-hot leads; `?campaign\_id=…` narrows to one campaign. Use each item's `campaign\_id` + `person\_id` with the step-3 endpoints to read or answer the conversation.
\*\*4 — Control the budget.\*\*
- Per-campaign (needs Auto-manage campaigns OFF first):
- `PATCH /autogtm/projects/{project\_id}/autopilot` body `{"autopilot\_enabled": false}`
- `PATCH /autogtm/campaigns/{campaign\_id}/budget` body `{"daily\_limit\_usd": 30}` (USD/day, 1–1000). The project total follows the sum of its campaigns.
- Whole project (works in either mode): `PATCH /autogtm/projects/{project\_id}/budget` body `{"daily\_budget\_usd": 100}` — `0` pauses all sending.
- Before you pick a number: `GET /autogtm/billing/estimate?daily\_budget\_usd=50` → what it buys at your email price — `emails\_per\_day`, `emails\_per\_month`, and `positive\_replies\_per\_month` / `meetings\_per\_month` as `{low, high}` bands — plus `daily\_min\_usd`, the lowest budget a project takes. Free; the forecast the app shows next to its budget slider.
\*\*4b — Archive or restore a project (a client leaves, or comes back).\*\*
- `POST /autogtm/projects/{project\_id}/archive` → stops everything: queued emails cancelled, campaigns stopped, every budget `0`, Auto-manage campaigns off. The project leaves `GET /autogtm/projects` and answers with `archived\_at` set; replies still reach the inbox. A project still `creating` answers `409 project\_creating`.
- `GET /autogtm/projects?include\_archived=true` lists archived projects too. `POST /autogtm/projects/{project\_id}/unarchive` brings one back exactly as it was archived — campaigns stopped, budgets `0` — so nothing sends until you raise the budget and start campaigns. `409 domain\_conflict` — a newer project took the domain; `409 project\_failed` — a failed create, make the project again instead.
\*\*5 — Launch a new campaign (Explee finds the leads).\*\*
- `POST /autogtm/campaigns` body `{"project\_id": 4021, "name": "Logistics SMBs in Germany"}` → `201` with the campaign's full definition (as in step 1b), `status: "discovery"`. Only `project\_id` and `name` are required: Explee drafts the offer, customer problem, criteria, example clients and search keywords from the name and your project. Any field you send replaces the draft (`[]` means "none"): `offer`, `customer\_problem`, `target\_role`, `target\_geography`, `target\_company\_size`, `positive\_criteria`, `negative\_criteria`, `example\_clients`. The email briefs and `language` are not set here: the briefs are written in the app's email editor, `language` with `PATCH` (step 1b). Search `keywords` are always drafted from the name. Geography and company size default to the project's. Creating is free; 100 creates per hour per organization. Send an `Idempotency-Key` header to retry safely: a repeat with the same key within 24 hours returns the campaign the first call created instead of a second one.
- Check or correct it with `GET` / `PATCH /autogtm/campaigns/{campaign\_id}` (step 1b) — nothing runs yet.
- `POST /autogtm/campaigns/{campaign\_id}/start` → Explee searches for leads. From `discovery` this works with Auto-manage campaigns on or off.
- When the list is ready the status becomes `review`. `POST /autogtm/campaigns/{campaign\_id}/approve` sends it. With Auto-manage campaigns ON it is also approved automatically at the end of the project's review window (12 hours by default); with it OFF only `approve` sends it. Then `outreach` — sending within the budgets. `…/stop` parks the campaign (`listening`) at any point; a later `start` resumes it, from a stopped review that means sending without a further approve.
\*\*5b — Create a campaign from your own lead list (import).\*\*
- `POST /autogtm/campaigns/import` body `{"project\_id": 4021, "name": "Q3 SaaS list", "leads": [{"email": "jane@acme.com", "first\_name": "Jane", "last\_name": "Doe", "company\_domain": "acme.com", "job\_title": "CTO", "linkedin\_url": "https://linkedin.com/in/janedoe"}, …]}` → `{"task\_id": "…"}`. Up to 30,000 leads; each import creates a NEW campaign (no adding into an existing one). The import is free.
- Poll `GET /autogtm/campaigns/import/{task\_id}` every few seconds until `status` is `completed` (`progress` shows the stage while `pending`). `result.campaign\_id` is your new campaign — it now shows in the campaigns list and its leads start sending within the project budget, like any other campaign.
- Per lead, mandatory: `email`, `first\_name`, `last\_name`, `company\_domain`, `job\_title`; `linkedin\_url` is optional but strongly recommended (it enriches the lead from Explee's contact base for a better email). A lead missing a mandatory field is skipped and reported in `result.skipped` — never a request-level error. Duplicates of leads already contacted in the project and do-not-contact entries are dropped (`result.deduped`). Give each lead an optional `client\_ref`; `GET /autogtm/campaigns/import/{task\_id}/rows` then lists every submitted lead with its outcome (`imported` + `person\_id`, or `skipped` + a reason code). An `Idempotency-Key` header makes a timed-out POST safe to repeat: the repeat returns the first `task\_id`.
- Brief the copy in the same call with the optional `instructions` (first email), `followup\_instructions` (every follow-up) and `language` — e.g. `"instructions": "Pitch our SOC2 automation. Lead with their recent funding, ask for a 15-min call."` Each brief is plain language, up to 3,000 characters, and matches what you would type in the app's email editor. Omit them and the campaign is briefed from your project description alone. A brief is moderated before the import is queued: a refused brief is a `422`, a check that could not finish a `503`, and nothing is imported. The copy itself is still written per lead; there is no way to send a fixed body.
- `language` takes a short code — `de`, `fr`, `es`, `pt`, `ja`, … — with `en-US` / `en-GB` the only two-part ones; `auto` (the default) picks per lead. An unknown code is a `422` with the full list, never a silent fallback: see the field description in the schema for the exact set.
\*\*6 — Keep your CRM's customers and live deals out of the outreach (suppress list).\*\*
- A list applies to \*\*every\*\* campaign of the projects it covers, running or not — all projects of your organization by default, or only the ones in its `project\_ids` — and it stops sequences that are already in flight, not just future sends: every email is checked against the list right before it goes out and cancelled if it matches. (These are the same lists as the \*\*Suppress list\*\* page in the app; entries you push here show up there.)
- Matching is exact. A person is matched on their email address (`jane+crm@acme.com` and `jane@acme.com` are two entries), a company on its domain — `acme.com` does not cover `eu.acme.com`, so list every domain you use.
- Whole domain zones: put them in a company list with a leading dot — `"domains": [".de", ".gov.my"]` stops outreach to every domain under `.de` and `.gov.my`. Without the dot it is one exact domain.
- `POST /autogtm/suppress-list/people` body `{"list": "crm-sync", "people": [{"email": "jane@acme.com"}, …]}` → `{"list": "crm-sync", "added": 12, "skipped": 0}`. Outreach stops on the email; the name and `linkedin\_url` fields are stored but not actively used today — they are there for the day outreach runs somewhere other than email (LinkedIn and the like).
- `POST /autogtm/suppress-list/companies` body `{"list": "crm-customers", "domains": ["acme.com", …]}` — nobody at these companies is contacted (matched on the lead's company domain or the domain of its email address).
- One call = one list, exactly like uploading one CSV: a `list` name that is already taken comes back with a `(2)` suffix instead of merging, and lists are independent (a person on two lists stays suppressed until both are gone). Re-syncing from your CRM therefore adds a new list — delete the previous one when you no longer want it.
- Agency with one project per client? Add `"project\_ids": [4021]` to either POST and the list applies only to those projects (ids from `GET /autogtm/projects`); omit it for all projects. `PATCH /autogtm/suppress-list/people/{list}` (and `/companies/{list}`) body `{"project\_ids": [4021, 4022]}` or `{"project\_ids": null}` (all projects) changes an existing list. An empty array is a `422`; a project that is not yours is a `422` `project\_not\_found`.
- `GET /autogtm/suppress-list/people` (and `/companies`) → your lists, each with its `project\_ids` (`null` = all projects); `GET /autogtm/suppress-list/people/{list}?limit=&offset=` → what's in one; `DELETE /autogtm/suppress-list/people/{list}` → remove a whole list, like deleting it in the app.
- Note: `/dedup/people` and `/dedup/companies` are a different thing — they only exclude results from \*\*search\*\*, they do not touch campaigns.
\*\*7 — Give each client its own key (agency, one project per client).\*\*
- A project you create by API answers `status: creating` and a `next\_step` sentence; poll `GET /autogtm/projects/{project\_id}` and branch on `status` (`creating` / `ready` / `failed`) and `failure\_reason` (`company\_not\_found` / `analysis\_failed`), not on the sentence. A project made without a website (`no\_website`) has `domain: ""`; it is known by its `name`.
- With your organization-wide key, create the client's project (`POST /autogtm/projects`), then `POST /api-keys` body `{"name": "Client A", "project\_ids": [4021]}` → the new key in `key`, shown only in this response. Add `"read\_only": true` for a key that only reads.
- The client's key reaches only its projects: another project answers `403 project\_out\_of\_scope`; billing, suppress lists, dedup, the Data API, creating projects and the key endpoints answer `403 project\_scoped\_key`.
- `GET /api-keys` → every live key of your organization (`project\_ids: null` = organization-wide), without secrets. `DELETE /api-keys/{key\_id}` revokes a client key at once; an organization-wide key is revoked only in the app (`403 org\_key\_not\_revocable`).
## Campaign statuses (what you'll see in `status`)
- `discovery` / `review` — still finding and vetting leads; not sending yet. A `review` list goes out with `…/approve` (or automatically at the end of the review window while Auto-manage campaigns is ON).
- `outreach` — actively sending. Only outreach campaigns spend budget, so per-campaign budget edits apply only here.
- `listening` — not sending, watching for replies. `status\_reason` tells you why: `user\_pause` (you stopped it — `start` resumes), `budget\_pause` (project budget is `0` — raise it), `lead\_pool\_exhausted` / `sending\_completed` (ran out — needs new leads), `billing\_pause` (top up).
- `error` — needs attention in the app.
## Good to know
- You reply to a \*\*lead\*\*, not an email address — the API resolves the recipient, subject and threading; you send the text plus, optionally, Cc and files. You can reply only to a contact who has replied and isn't `unsubscribe`, and at most 3 replies per message they sent.
- A contact's email is hidden until they reply (`person\_id` is the stable handle).
- An imported campaign contains exactly the leads you sent — Explee's agent never adds or replaces leads in it. Emails are verified at send time (Explee's cost); sending is billed as usual.
- A miss on any id returns `404` (never reveals whether it exists in another account).
## Outreach
Manage your Explee outreach campaigns programmatically with the same `X-API-Key`: list campaigns, read and answer the inbox, set the project budget, start/stop campaigns, and pull per-campaign analytics — everything you need to build your own autopilot on top.
- `GET /public/api/v1/autogtm/billing` — Outreach balance
- `GET /public/api/v1/autogtm/billing/activity` — Credits activity
- `GET /public/api/v1/autogtm/billing/estimate` — Estimate a daily budget
- `GET /public/api/v1/autogtm/billing/usage` — Outreach spend by day
- `GET /public/api/v1/autogtm/campaigns` — List outreach campaigns
- `POST /public/api/v1/autogtm/campaigns` — Create campaign
- `POST /public/api/v1/autogtm/campaigns/import` — Create a campaign from your own leads (import)
- `GET /public/api/v1/autogtm/campaigns/import/{task\_id}` — Campaign import status/result
- `GET /public/api/v1/autogtm/campaigns/import/{task\_id}/rows` — Campaign import: every lead's outcome
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}` — Get campaign definition
- `PATCH /public/api/v1/autogtm/campaigns/{campaign\_id}` — Update campaign definition
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/analytics` — Campaign analytics
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/approve` — Approve campaign lead list
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/archive` — Archive campaign
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/attachments` — Upload an attachment
- `PATCH /public/api/v1/autogtm/campaigns/{campaign\_id}/budget` — Set campaign daily budget
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/collected-leads` — Preview collected leads
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/emails/performance` — Email performance
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox` — List campaign inbox conversations
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/changes` — List campaign inbox changes
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{lead\_id}/messages/{message\_id}/translation` — Read a message in English
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{lead\_id}/reply-draft` — Draft a reply
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}` — Read a conversation thread
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/attachments/{attachment\_id}` — Download an attachment
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/mark-replied` — Mark the conversation as replied
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/note` — Read the lead note
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/note` — Set the lead note
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/reply` — Reply in a thread
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/status` — Set the lead status
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/leads` — List contacted leads
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy` — Get campaign My copy
- `PATCH /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy` — Update campaign My copy
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy/preview` — Preview campaign first email
- `PUT /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy/source` — Set campaign My copy source
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/start` — Start campaign
- `GET /public/api/v1/autogtm/campaigns/{campaign\_id}/status` — Campaign send state
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/stop` — Stop campaign
- `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/unarchive` — Unarchive campaign
- `GET /public/api/v1/autogtm/erased-leads` — List erased leads
- `DELETE /public/api/v1/autogtm/files/{file\_id}` — Delete a project file
- `GET /public/api/v1/autogtm/hot-leads` — List hot leads
- `GET /public/api/v1/autogtm/projects` — List outreach projects
- `POST /public/api/v1/autogtm/projects` — Create outreach project
- `GET /public/api/v1/autogtm/projects/{project\_id}` — Get one outreach project
- `GET /public/api/v1/autogtm/projects/{project\_id}/analytics` — Project analytics
- `POST /public/api/v1/autogtm/projects/{project\_id}/archive` — Archive outreach project
- `GET /public/api/v1/autogtm/projects/{project\_id}/autopilot` — Get autopilot settings
- `PATCH /public/api/v1/autogtm/projects/{project\_id}/autopilot` — Set autopilot settings
- `GET /public/api/v1/autogtm/projects/{project\_id}/budget` — Get project daily budget
- `PATCH /public/api/v1/autogtm/projects/{project\_id}/budget` — Set project daily budget
- `GET /public/api/v1/autogtm/projects/{project\_id}/company` — Get the Company profile
- `PATCH /public/api/v1/autogtm/projects/{project\_id}/company` — Edit the Company profile
- `POST /public/api/v1/autogtm/projects/{project\_id}/company/refetch` — Update from website (draft)
- `GET /public/api/v1/autogtm/projects/{project\_id}/domain-availability` — Check domains
- `GET /public/api/v1/autogtm/projects/{project\_id}/domain-suggestions` — Suggest domains to order
- `GET /public/api/v1/autogtm/projects/{project\_id}/email-sequence` — Get project email sequence
- `PATCH /public/api/v1/autogtm/projects/{project\_id}/email-sequence` — Update project email sequence
- `GET /public/api/v1/autogtm/projects/{project\_id}/files` — List project files
- `POST /public/api/v1/autogtm/projects/{project\_id}/files` — Upload a project file
- `GET /public/api/v1/autogtm/projects/{project\_id}/inbox` — List project inbox conversations
- `GET /public/api/v1/autogtm/projects/{project\_id}/inbox/changes` — List project inbox changes
- `GET /public/api/v1/autogtm/projects/{project\_id}/mailboxes` — List the project's mailboxes
- `GET /public/api/v1/autogtm/projects/{project\_id}/monthly-cap` — Get the project's monthly cap
- `PUT /public/api/v1/autogtm/projects/{project\_id}/monthly-cap` — Set the project's monthly cap
- `GET /public/api/v1/autogtm/projects/{project\_id}/my-copy` — Get project My copy
- `PATCH /public/api/v1/autogtm/projects/{project\_id}/my-copy` — Update project My copy
- `GET /public/api/v1/autogtm/projects/{project\_id}/reply-facts` — List reply facts
- `POST /public/api/v1/autogtm/projects/{project\_id}/reply-facts` — Add a reply fact
- `GET /public/api/v1/autogtm/projects/{project\_id}/schedule` — Get project sending schedule
- `PATCH /public/api/v1/autogtm/projects/{project\_id}/schedule` — Update project sending schedule
- `GET /public/api/v1/autogtm/projects/{project\_id}/sender-name` — Get the project's sender name
- `PUT /public/api/v1/autogtm/projects/{project\_id}/sender-name` — Set the project's sender name
- `GET /public/api/v1/autogtm/projects/{project\_id}/targeting` — Get project targeting
- `PATCH /public/api/v1/autogtm/projects/{project\_id}/targeting` — Update project targeting
- `POST /public/api/v1/autogtm/projects/{project\_id}/unarchive` — Restore archived outreach project
- `PATCH /public/api/v1/autogtm/reply-facts/{reply\_fact\_id}` — Edit a reply fact
- `DELETE /public/api/v1/autogtm/reply-facts/{reply\_fact\_id}` — Delete a reply fact
- `POST /public/api/v1/autogtm/suppress-list/companies` — Suppress companies
- `GET /public/api/v1/autogtm/suppress-list/companies` — Company suppress lists
- `GET /public/api/v1/autogtm/suppress-list/companies/{list\_name}` — Read a company list
- `PATCH /public/api/v1/autogtm/suppress-list/companies/{list\_name}` — Change a company list's projects
- `DELETE /public/api/v1/autogtm/suppress-list/companies/{list\_name}` — Delete a company list
- `POST /public/api/v1/autogtm/suppress-list/people` — Suppress people
- `GET /public/api/v1/autogtm/suppress-list/people` — People suppress lists
- `GET /public/api/v1/autogtm/suppress-list/people/{list\_name}` — Read a people list
- `PATCH /public/api/v1/autogtm/suppress-list/people/{list\_name}` — Change a people list's projects
- `DELETE /public/api/v1/autogtm/suppress-list/people/{list\_name}` — Delete a people list
- `POST /public/api/v1/autogtm/webhooks` — Add a webhook
- `GET /public/api/v1/autogtm/webhooks` — List webhooks
- `GET /public/api/v1/autogtm/webhooks/{webhook\_id}` — Get a webhook
- `DELETE /public/api/v1/autogtm/webhooks/{webhook\_id}` — Delete a webhook
## Search
- `POST /public/api/v1/search/companies` — Companies
- `POST /public/api/v1/search/companies-by-domains` — Companies by Domains
- `POST /public/api/v1/search/nl-to-filters` — NL to Filters
- `POST /public/api/v1/search/people` — People
- `POST /public/api/v1/search/people-by-domains` — People by Domains
## Contact
- `POST /public/api/v1/enrich/email` — Find email by name
- `POST /public/api/v1/enrich/email/batch` — Find email by name (batch request)
- `GET /public/api/v1/enrich/email/batch/{task\_id}` — Find email by name (batch results)
- `POST /public/api/v1/enrich/phone` — Find phone by LinkedIn URL
- `POST /public/api/v1/find-and-enrich` — Find people and enrich their emails (async)
- `GET /public/api/v1/find-and-enrich/{task\_id}` — Find-and-enrich job status and results
## Tasks
- `GET /public/api/v1/tasks` — List async tasks
## Billing
Check how many credits your organization has left, so your agent can see when it is running low. Credits are priced at 1 credit = $0.01; add more on your billing page at https://explee.com/app-auto-gtm/billing.
- `GET /public/api/v1/billing/balance` — Get balance
## Account
Who your API key is: organization, plan, balance, rate limits. A good first call.
- `GET /public/api/v1/me` — Get API key owner
## Feedback
Send us freeform feedback — feature requests, problem reports, missing data, anything. It goes straight to the team; we read everything. Free of charge.
- `POST /public/api/v1/feedback` — Send feedback
## API keys
Issue, list and revoke keys limited to some of your projects — one key per client when each client is a project. Needs an organization-wide key with write access.
- `POST /public/api/v1/api-keys` — Create a project key
- `GET /public/api/v1/api-keys` — List API keys
- `DELETE /public/api/v1/api-keys/{key\_id}` — Revoke a project key
## Deduplication
- `GET /public/api/v1/dedup/companies` — Companies Lists
- `POST /public/api/v1/dedup/companies` — Create Companies List
- `GET /public/api/v1/dedup/companies/{list\_id}` — Get Companies List
- `DELETE /public/api/v1/dedup/companies/{list\_id}` — Delete Companies List
- `GET /public/api/v1/dedup/people` — People Lists
- `POST /public/api/v1/dedup/people` — Create People List
- `GET /public/api/v1/dedup/people/{list\_id}` — Get People List
- `DELETE /public/api/v1/dedup/people/{list\_id}` — Delete People List


---

## Official API reference — saved reference text

# Explee Public API

Version: 1.0.0

> Tip: This documentation is designed for humans. To integrate with AI agents, provide them with the OpenAPI schema at https://api.explee.com/public/api/openapi.json instead.
&nbsp;
Search millions of companies worldwide using natural language queries and structured filters!
Rate limit: 10000 requests per hour, 150 concurrent requests per organization. Timeout: 90s.

## Authentication

ApiKeyAuth: apiKey - Get your API key at [API Keys](https://explee.com/app-auto-gtm/api-keys)

## Endpoints

### ``` POST ``` /public/api/v1/search/companies

Companies

Search for companies using structured definitions.
## How It Works
Provide a structured definition of your target companies in the `definition` field — our AI will find matching companies.
All other filters are optional.
See the request schema below for the full list of available filters.
\*\*Definition examples:\*\*
- `"YouTube video summarization tool"`
- `"electronic signature platform"`
- `"AI B2B SaaS"`
- `"real estate company"`
## AI Enrichment
Use the `criteria` parameter to score companies against custom criteria.
Each company will be evaluated and scored 0-5 on each criterion (a score only, no written reason).
## Pricing
- \*\*The first results of a search are free\*\* (including AI enrichment): 100 on a subscription plan (Starter, Growth, Pro, Agency, Enterprise), 10 without one — credit top-ups and pay-per-email outreach billing are not a subscription. They are the first positions of a search, not of each request: a page that starts past them is billed in full
- A \*\*positive credit balance is required for every request\*\*, free results included (an organization at 0 credits gets a 402)
- Free results are limited per organization by plan: \*\*free 50/day + 10/min · starter 50/day + 15/min · growth 500/day + 20/min · pro 750/day + 25/min · agency 1500/day + 30/min · enterprise 3000/day + 30/min\*\* requests that include free results. An entirely-free request beyond the limit gets 429; a request with `page\_size` above the free zone is never rejected, but once the day's limit is spent its whole page is billed
- \*\*0.5 credits\*\* per company after the free results
- \*\*+0.1 credits\*\* per company per criterion after the free results
Example, on a subscription plan: 150 companies with 2 criteria = 50 billable × (0.5 + 0.1 × 2) = 35 credits (the first 100 are free)
Empty results = 0 credits.
## Deduplication
Pass dedup list ids in `exclude\_lists` to skip companies you already own — they are not returned
and not charged. Free results zone does not apply. See the Deduplication endpoints.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/search/companies-by-domains

Companies by Domains

Find companies by their domains.
\*\*How it works:\*\*
1. Provide a list of company domains (up to 1000)
2. The system looks up each domain and returns \*\*at most one\*\* company profile per domain (the best match by quality score)
\*\*Pricing:\*\*
- \*\*0.5 credit(s)\*\* per company found
- \*\*0 credits\*\* for domains not found
\*\*Limits:\*\*
- Maximum 1000 domains per request
- Maximum 10000 companies per response
\*\*Deduplication:\*\*
- Pass dedup list ids in `exclude\_lists` — matched companies are not returned and not charged

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/search/people

People

Search for people (employees) at companies matching your criteria.
## How It Works
Provide `job\_titles` in `people\_filters` to find people by their role.
Use `company\_filters.definition` to narrow down which companies to search.
Use `company\_linkedin\_ids` to restrict results to a specific list of company LinkedIn IDs.
\*\*Job title examples:\*\*
- `["Head of Sales", "VP Sales"]`
- `["CTO", "VP Engineering"]`
- `["Founder", "CEO"]`
## AI Enrichment
Use the `criteria` parameter in `people\_filters` to score people against custom criteria.
Each person will be evaluated and scored 0-5 on each criterion (a score only, no written reason).
## Pricing
- \*\*The first results of a search are free\*\* (including AI enrichment): 100 on a subscription plan (Starter, Growth, Pro, Agency, Enterprise), 10 without one — credit top-ups and pay-per-email outreach billing are not a subscription. They are the first positions of a search, not of each request: a page that starts past them is billed in full
- A \*\*positive credit balance is required for every request\*\*, free results included (an organization at 0 credits gets a 402)
- Free results are limited per organization by plan: \*\*free 50/day + 10/min · starter 50/day + 15/min · growth 500/day + 20/min · pro 750/day + 25/min · agency 1500/day + 30/min · enterprise 3000/day + 30/min\*\* requests that include free results. An entirely-free request beyond the limit gets 429; a request with `page\_size` above the free zone is never rejected, but once the day's limit is spent its whole page is billed
- \*\*1.0 credit\*\* per person after the free results
- \*\*+0.1 credits\*\* per person per criterion after the free results
Example, on a subscription plan: 150 people with 2 criteria = 50 billable × (1.0 + 0.1 × 2) = 60 credits (the first 100 are free)
Empty results = 0 credits.
## Deduplication
Pass dedup list ids in `exclude\_lists` to skip people you already own — they are not returned
and not charged. A companies list excludes everyone at its domains. Free results zone does not apply.
See the Deduplication endpoints.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/search/people-by-domains

People by Domains

Find people at companies by their domains.
\*\*How it works:\*\*
1. Provide a list of company domains (up to 1000) and job titles to search for
2. The system finds companies by domains
3. Returns up to `people\_per\_company` people per found company with matching job titles
\*\*Job title matching:\*\*
- Uses semantic search: "Head of Sales" will match "VP Sales", "Sales Director", etc.
- Multiple job titles are combined with OR logic
\*\*Parameters:\*\*
- `people\_per\_company`: Number of people to return per company (1-1000, default: 1)
\*\*Limits:\*\*
- Maximum 1000 domains per request
- Maximum 20 job titles per request
- Maximum 1000 people per company
- Maximum 10000 people per response (total)
\*\*Billing:\*\*
- 1 credit per person returned
\*\*Deduplication:\*\*
- Pass dedup list ids in `exclude\_lists` — matched people are not returned and not charged

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/search/nl-to-filters

NL to Filters

Convert a free-form natural language query into structured filters for companies and people search.
## How It Works
Send any query in plain English (or another language), for example:
- `"SaaS companies using Stripe"`
- `"Founders of AI startups in Germany"`
- `"B2B fintech companies in US and Canada"`
The endpoint returns parsed filters in the same shape used by search endpoints:
- `companies\_filters`
- `people\_filters`
- `focus` (`companies` or `people`)
This endpoint does not perform a search and does not charge credits.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/enrich/email

Find email by name

Find email address for a single person.
## How It Works
Provide the person's first name, last name, and company domain.
## Presets
| Preset | Cost | Success Rate | Description |
|--------|------|--------------|-------------|
| \*\*basic\*\* | 1.5 credits | ~50% | Single provider, pattern-based lookup. Fast and cheap. |
| \*\*premium\*\* | 5.0 credits | ~78% | 6 providers with cross-validation. Higher accuracy. |
## Pricing
You are only charged when an email is found.
Email not found = 0 credits.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/enrich/phone

Find phone by LinkedIn URL

Find the work phone number for a single person.
## How It Works
Provide the person's LinkedIn profile URL (`linkedin\_url`) and we'll find their work
phone. You can also pass a known `email` if you have one.
## Presets
| Preset | Cost | Success Rate | Description |
|--------|------|--------------|-------------|
| \*\*basic\_new\*\* | 15.0 credits | ~45% | Faster, lower-cost lookup. |
| \*\*premium\*\* | 30.0 credits | ~60% | Broader, multi-source lookup. Higher hit rate. |
## Pricing
You are only charged when a phone is found.
Phone not found = 0 credits.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/enrich/email/batch

Find email by name (batch request)

Find email addresses for multiple contacts in one request (async).
\*\*How it works:\*\*
1. Submit up to 100 contacts with first\_name, last\_name, company\_domain
2. Receive a `task\_id` immediately
3. Poll GET endpoint with `task\_id` to check status and retrieve results
\*\*Limits:\*\*
- Maximum 100 contacts per batch
\*\*Pricing:\*\*
- \*\*basic\*\*: 1.5 credits per found email
- \*\*premium\*\*: 5 credits per found email
- Only charged for emails found (not found = 0 credits)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/enrich/email/batch/{task\_id}

Find email by name (batch results)

Check status and retrieve results for a batch request.
\*\*Statuses (in meta.status):\*\*
- `pending` — processing in progress, poll again in a few seconds
- `completed` — results ready, `contacts` array contains enriched data
- `failed` — error occurred, see `meta.error` for details
\*\*Response structure:\*\*
- `contacts` — null while pending, array when completed
- `meta.status` — current processing status
- `meta.error` — error description (null if no error)
- `meta.credits\_charged` — credits used (only charged for found emails)
\*\*Typical workflow:\*\*
1. POST to submit batch, get `task\_id`
2. GET with `task\_id`, check `meta.status`
3. If `pending`, wait 2-5 seconds and poll again
4. When `completed`, read `contacts` array

#### Parameters

* ```
  task_id
  ```

  (path, required): Task ID returned from POST request

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Batch not found

### ``` POST ``` /public/api/v1/find-and-enrich

Find people and enrich their emails (async)

Search for people matching your filters and enrich their emails in a single async job.
\*\*How it works:\*\*
1. Submit search filters + `max\_contacts` (how many contacts with emails you want, max 500 per call)
2. Receive a `task\_id` immediately
3. Poll the GET endpoint with `task\_id` for `progress` (with `eta\_seconds`) and results
4. For more than `max\_contacts`, call again with the previous response's `next\_cursor`
\*\*Pricing:\*\*
- \*\*Search is free\*\* — you are never charged for people searched.
- \*\*basic\*\*: 1.5 credits per found email · \*\*premium\*\*: 5 credits per found email.
- You are charged ONLY for emails actually found. Worst-case credits are held up front (402 if insufficient).
\*\*Deduplication:\*\* pass `exclude\_lists` to skip people you already own — they are not enriched and not charged.
A companies list skips everyone at its domains.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/find-and-enrich/{task\_id}

Find-and-enrich job status and results

Check progress and retrieve results for a find-and-enrich job.
\*\*Statuses (in meta.status):\*\*
- `pending` — running; read `meta.progress` (incl. `eta\_seconds`) and poll again
- `completed` — results ready; `contacts` holds the enriched contacts, `meta.next\_cursor`/`meta.has\_more` for paging
- `failed` — error occurred (or timed out — credits released), see `meta.error`
Only contacts with a found email are returned. `meta.credits\_charged` reflects found emails only.

#### Parameters

* ```
  task_id
  ```

  (path, required): Task ID returned from POST request

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Job not found

### ``` GET ``` /public/api/v1/tasks

List async tasks

List all async tasks for your organization, including find-and-enrich jobs,
batch email enrichments, and campaign lead imports.
\*\*Use cases:\*\*
- Track async jobs across every API key owned by the same organization
- Find task IDs you may have lost
- Monitor pending vs completed tasks
\*\*Response:\*\*
- `tasks` — array of task objects with status and result URL
- `total` — total count for pagination
\*\*Filtering:\*\*
- Use `status` parameter to filter by task status (pending, completed, failed)

#### Parameters

* ```
  status
  ```

  (query, optional): Filter by task status
* ```
  limit
  ```

  (query, optional): Maximum number of tasks to return
* ```
  offset
  ```

  (query, optional): Number of tasks to skip (for pagination)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  422
  ```

  : Validation Error

### ``` GET ``` /public/api/v1/billing/balance

Get balance

Return your organization's net credit balance — the same number shown on the
Explee dashboard.
Poll this to decide when to top up — when `remain` drops below the threshold you
need for upcoming requests, add credits on your billing page
(https://explee.com/app-auto-gtm/billing).
## Response
```json
{ "remain": 4200 }
```
`remain` is the net balance in credits (1 credit = $0.01): prepaid funds minus
any active postpaid (outreach) usage that hasn't been collected yet. It can be
\*\*negative\*\* if the org is carrying postpaid debt.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/autogtm/projects

List outreach projects

List the outreach projects owned by your organization.
Authenticated by the same `X-API-Key` as the rest of this API — the key resolves
to your organization, and its active projects are returned newest first.
\*\*Response:\*\*
- `projects` — active projects with `id`, `name` (the project's label in the
app), `domain` (its identity in the app; an empty string for a project made
without a website), and `daily\_budget\_usd` (the project-wide daily budget
anchor, `null` when not set).
- `total` — number of projects returned.
`include\_archived=true` adds the archived projects (`archived\_at` set), so you
can find one to restore with `POST /public/api/v1/autogtm/projects/{project\_id}/unarchive`.
Use a project `id` to filter the campaigns list
(`GET /public/api/v1/autogtm/campaigns?project\_id=…`).

#### Parameters

* ```
  include_archived
  ```

  (query, optional): Also list archived projects (`archived\_at` set).

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/autogtm/projects

Create outreach project

Create an outreach project — the app's \*\*New project\*\* dialog in one call. For
an agency: one project per client.
Send \*\*either\*\* the company `domain` \*\*or\*\*, for a company with no website,
`no\_website` with the dialog's three answers (`business` — what it sells,
`customer` — the ideal customer, `geo` — the markets).
The call answers at once with the project's `id` and `status: creating`.
Explee then analyses the company (about 1-2 minutes) and adds the project's
suggested campaigns. Poll `GET /public/api/v1/autogtm/projects/{project\_id}`:
- `creating` — still working; poll again in 15-30 seconds;
- `ready` — the campaigns are there (`GET /public/api/v1/autogtm/campaigns?project\_id=…`),
each in `discovery`;
- `failed` — nothing to build from (`failure\_reason`); the domain is free to
create the project again.
Nothing sends after this call. Start a campaign with
`POST /public/api/v1/autogtm/campaigns/{campaign\_id}/start`, or add your own with
`POST /public/api/v1/autogtm/campaigns`. Sending stays within the project's
daily budget (`daily\_budget\_usd`, change it with
`PATCH /public/api/v1/autogtm/projects/{project\_id}/budget`). All projects spend
your organization's one balance; `GET /public/api/v1/autogtm/billing/usage`
splits the spend by `project\_id`.
Available to organizations that have paid at least once (a top-up or a plan).
\*\*Errors\*\* (`code` in the body):
- `payment\_required` (402) — your organization has never paid; top up first.
- `project\_exists` (409) — your organization already has a project on this
domain; `detail` names its id. A retry after a timeout lands here, so it is
safe to repeat a `domain` call. A `no\_website` call is not deduplicated: after a
timeout, list your projects before repeating it.
- `domain\_unavailable` (409) — the domain can't host a project: a free-mail,
example or public-company domain, a domain several other organizations
already use, or one Explee does not serve. Contact support if it is your
client's real domain.
- `creation\_in\_progress` (429) — 5 projects of your organization are still
`creating`; wait until one is `ready` or `failed`.
- `analysis\_unavailable` (503) — the analysis could not start; retry in a minute.
Optional `sender\_name` sets the name first emails go out under, with the
checks and errors of `PUT /public/api/v1/autogtm/projects/{project\_id}/sender-name`
(`sender\_name\_invalid`, `sender\_name\_rejected`, `sender\_name\_not\_in\_plan`,
`sender\_name\_check\_unavailable`). It is checked before anything is created:
a refused name creates no project.
Free. At most 20 calls per hour per organization, refusals included.

#### Request Body

Request body required

#### Responses

* ```
  202
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : `payment\_required`: the organization has never paid. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : `creation\_in\_progress`, or the hourly limit.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  409
  ```

  : `project\_exists` or `domain\_unavailable`.
* ```
  503
  ```

  : `analysis\_unavailable`: the analysis could not start.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}

Get one outreach project

One project of your organization, archived ones included (`archived\_at` set) — the same fields as an item of `GET /public/api/v1/autogtm/projects`.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).

### ``` POST ``` /public/api/v1/autogtm/projects/{project\_id}/archive

Archive outreach project

Archive a project — the app's \*\*Archive project\*\*. Everything stops and the
project is hidden, reversibly:
- every queued email of every campaign is cancelled, and running campaigns stop
(`listening`, `user\_pause`);
- the project budget and every campaign budget drop to `0`, Auto-manage
campaigns turns off;
- the project leaves `GET /public/api/v1/autogtm/projects` (it is still there with
`include\_archived=true`), and its domain is free for a new project.
Replies keep arriving in the inbox. Returns the project with `archived\_at` set.
Archiving an archived project changes nothing and returns it as is.
\*\*Errors\*\* (`code` in the body):
- `project\_creating` (409) — the project is still `creating`; wait until it is
`ready` or `failed`.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).
* ```
  409
  ```

  : `project\_creating`: the project is still being created.

### ``` POST ``` /public/api/v1/autogtm/projects/{project\_id}/unarchive

Restore archived outreach project

Restore an archived project — the app's \*\*Restore\*\*. It comes back into the
project list as it was archived: its campaigns stay stopped, the project and
campaign budgets stay `0` and Auto-manage campaigns stays off. Nothing sends
until you raise the budget (`PATCH /public/api/v1/autogtm/projects/{project\_id}/budget`)
and start campaigns. Restoring an active project changes nothing and returns it.
\*\*Errors\*\* (`code` in the body):
- `project\_creating` (409) — archived while it was still being created; wait
until it is `ready` or `failed`.
- `domain\_conflict` (409) — your organization made a new project on the same
domain while this one was archived; archive that one first.
- `project\_failed` (409) — the project is a create that failed (`status: failed`);
it has nothing to restore, create the project again instead.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).
* ```
  409
  ```

  : `domain\_conflict`, `project\_failed` or `project\_creating`.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/sender-name

Get the project's sender name

The project's sender name: the From name its first emails go out under. An
empty `sender\_name` is Automatic: each mailbox sends under its own name.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).

### ``` PUT ``` /public/api/v1/autogtm/projects/{project\_id}/sender-name

Set the project's sender name

Set the project's sender name — the app's \*\*Emails → Sender name\*\*. For an
agency: put the name of the person at your client who signs the emails.
Send `{"sender\_name": "Maria Lopez"}`; `{"sender\_name": ""}` goes back to
Automatic (each mailbox sends under its own name). Spaces are collapsed.
Saving the same name again changes nothing.
\*\*Where the name applies.\*\* Emails go out from Explee's shared mailboxes. A
mailbox takes your name only when its address fits the name (e.g. `m@…` for
Maria Lopez); the others send under their own name, and so do some emails in
Explee's sender-name tests. A conversation keeps the name of its first email:
a new name applies to new conversations only. Mailboxes bought for your own
domain send under the names chosen in the order.
\*\*Errors\*\* (`code` in the body):
- `sender\_name\_invalid` (422) — over 100 characters, an email address or a
control character in it;
- `sender\_name\_rejected` (422) — not a real person's first and last name: a
company, brand, team or role, a famous person, a placeholder. `detail` says
which; nothing is saved;
- `sender\_name\_not\_in\_plan` (403) — the Starter plan has no custom sender
name; clearing it still works;
- `sender\_name\_check\_unavailable` (503) — the name could not be checked right
now; retry after `Retry-After` seconds.
Free. At most 20 saves per 10 minutes per organization.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : `sender\_name\_invalid` or `sender\_name\_rejected`.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).
* ```
  403
  ```

  : `sender\_name\_not\_in\_plan`: the Starter plan.
* ```
  503
  ```

  : `sender\_name\_check\_unavailable`: retry later.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/files

List project files

The project's library files — the app's Files card — newest first.

#### Parameters

* ```
  project_id
  ```

  (path, required)
* ```
  limit
  ```

  (query, optional)
* ```
  cursor
  ```

  (query, optional): `next\_cursor` of the previous page.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project or file not found in your organization.

### ``` POST ``` /public/api/v1/autogtm/projects/{project\_id}/files

Upload a project file

Upload a file to the project's library — the app's Files card on Project docs.
The autopilot and the inbox can attach it to emails, so write in `description`
what it is and when to send it; left blank, Explee drafts one from the file.
Multipart form: `file` (up to 25 MB; PDF, images, DOCX, XLSX, PPTX, TXT) and an
optional `description`. Every file is checked before it is stored: a refused
one is `400 attachment\_rejected` with its `category`; if the check can't run
now, `503 moderation\_unavailable` — retry (`503 storage\_unavailable` the same).
Over 25 MB: `413 file\_too\_large`. 200 uploads an hour per API
key, shared with inbox attachments; 4 at once per organization.
`description` is up to 2000 characters.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  201
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project or file not found in your organization.
* ```
  400
  ```

  : `attachment\_rejected`: the file did not pass the check.
* ```
  413
  ```

  : `file\_too\_large`: over 25 MB.
* ```
  503
  ```

  : `moderation\_unavailable` / `storage\_unavailable`: retry.

### ``` DELETE ``` /public/api/v1/autogtm/files/{file\_id}

Delete a project file

Remove a file from the library. Emails already sent with it keep their copy.

#### Parameters

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project or file not found in your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/reply-facts

List reply facts

The project's reply facts — the app's Project docs facts — in the app's order: Explee-drafted (`ai`) first, then newest first.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project or reply fact not found in your organization.

### ``` POST ``` /public/api/v1/autogtm/projects/{project\_id}/reply-facts

Add a reply fact

Add a fact the AI auto-replies use when they answer leads: pricing, capabilities & integrations, proof & case studies, process or other. At most 20 per project (`409 reply\_facts\_limit`). Facts never go to a lead as a file or quote — they only ground the replies.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  201
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project or reply fact not found in your organization.
* ```
  409
  ```

  : `reply\_facts\_limit`.

### ``` PATCH ``` /public/api/v1/autogtm/reply-facts/{reply\_fact\_id}

Edit a reply fact

Send only the fields to change. An edited `ai` fact becomes `user`: Explee never overwrites it again.

#### Parameters

* ```
  reply_fact_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project or reply fact not found in your organization.

### ``` DELETE ``` /public/api/v1/autogtm/reply-facts/{reply\_fact\_id}

Delete a reply fact

#### Parameters

* ```
  reply_fact_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project or reply fact not found in your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/monthly-cap

Get the project's monthly cap

The project's monthly cap: the most it may spend on emails in a calendar month
(UTC), and what it has spent since the 1st. `monthly\_cap\_usd: null` = no cap.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).

### ``` PUT ``` /public/api/v1/autogtm/projects/{project\_id}/monthly-cap

Set the project's monthly cap

Set or remove the project's monthly cap — the app's \*\*Budget → Monthly cap\*\*.
Send `{"monthly\_cap\_usd": 2000}`; `{"monthly\_cap\_usd": null}` removes the cap.
The month is the calendar month in UTC. Once the next email would take the
month's spend past the cap, nothing sends until the 1st or until the cap is
raised (the campaigns show `monthly\_cap\_reached`). Raising or removing the cap
resumes sending within minutes. The daily budget still applies inside the cap.
Range 500–1,000,000 USD. Free.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).

### ``` GET ``` /public/api/v1/autogtm/campaigns

List outreach campaigns

List the outreach campaigns owned by your organization.
Authenticated by the same `X-API-Key` as the rest of this API — the key resolves
to your organization, and campaigns are returned across all of its projects.
Pass `project\_id` (see `GET /public/api/v1/autogtm/projects`) to get one
project's campaigns only.
\*\*Response:\*\*
- `campaigns` — campaigns with `id`, `project\_id`, `name`, `target\_url`,
`daily\_limit\_usd`, and lifecycle `status`. Archived campaigns are left out
unless you pass `include\_archived=true`.
- `total` — number of campaigns returned.
Use a campaign `id` to scope follow-up management calls (inbox replies, budget,
start/stop, analytics).

#### Parameters

* ```
  project_id
  ```

  (query, optional): Return only this project's campaigns (see `GET /public/api/v1/autogtm/projects`).
* ```
  include_archived
  ```

  (query, optional): Also return archived campaigns (`status: archived`), e.g. to find one to unarchive.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).

### ``` POST ``` /public/api/v1/autogtm/campaigns

Create campaign

Create a campaign that Explee finds the leads for — the app's \*\*New campaign\*\*
button.
Only `project\_id` and `name` are required. Explee drafts every targeting field
you leave out (offer, customer problem, criteria, example clients) from the name
and your project; a field you send replaces the draft (`[]` means "none").
Search `keywords` are always drafted from the name. Geography and company size
default to the project's.
Each call creates a new campaign — unless you retry it with the same
`Idempotency-Key` (below): then you get the campaign the first call created.
\*\*Lifecycle after this call\*\* (`status` in `GET /public/api/v1/autogtm/campaigns`):
1. `discovery` — created, nothing runs yet. Review or edit it with
`GET` / `PATCH /public/api/v1/autogtm/campaigns/{campaign\_id}`.
2. `POST …/campaigns/{campaign\_id}/start` — Explee searches for leads. Works
with Auto-manage campaigns on or off.
3. `review` — the lead list is ready. Approve it with
`POST …/campaigns/{campaign\_id}/approve`. With Auto-manage campaigns ON it
is also approved automatically at the end of the project's review window
(12 hours by default); with it OFF only `approve` sends it.
4. `outreach` — sending, within the campaign and project budgets.
`POST …/stop` at any point parks the campaign (`listening`); a later `start`
resumes it — from a stopped review that means sending without a further
approve.
Creation is free. Returns the campaign's full definition (on a repeat with the
same `Idempotency-Key`: that campaign's definition as it is now).
\*\*Safe retries:\*\* send an `Idempotency-Key` header (any unique string, e.g. a
UUID) and repeat the exact same request with the same key if you don't get an
answer. Within 24 hours a repeat returns what the first request created (the
same task, list or campaign) and does nothing again. The same key with a different body is rejected (`422`,
`idempotency\_key\_reused`); a repeat that arrives while the first request is
still running gets `409` `idempotency\_key\_in\_use` — wait `Retry-After` seconds
and repeat. A key replays its first answer even if that import later
`failed` — to retry a failed import, send a new key.

#### Parameters

* ```
  Idempotency-Key
  ```

  (header, optional): Optional. Any unique string up to 255 characters (a UUID works well). Send the same key again when you retry this request — after a timeout, a dropped connection or a 5xx — and within 24 hours you get the first answer back instead of a second write. Reusing a key with a different body answers `422` `idempotency\_key\_reused`; a retry that arrives while the first request is still running answers `409` `idempotency\_key\_in\_use` — retry after `Retry-After`.

#### Request Body

Request body required

#### Responses

* ```
  201
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : `target\_geography` holds text that is no place.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).
* ```
  409
  ```

  : The project is paused for review by Explee (`blocked\_by\_moderation`), or a request with this `Idempotency-Key` is still running (`idempotency\_key\_in\_use`).
* ```
  503
  ```

  : Drafting the campaign or reading its geography failed — retry.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}

Get campaign definition

Read everything that decides who a campaign contacts and what it says — the
app's \*\*Campaign\*\* tab in one call.
\*\*Who it targets:\*\* `offer`, `customer\_problem`, `target\_role`,
`target\_geography`, `target\_company\_size`, `positive\_criteria`,
`negative\_criteria`, `example\_clients`, and the derived `keywords`.
\*\*What it says:\*\* `instructions` (first email), `followup\_instructions` (shared
by every follow-up), `language`, and the project-level `reply\_instructions`.
\*\*When it says it:\*\* `schedule` (the send days) and `followups` (how many
emails the sequence has and how far apart — a project-level setting, the
same for every campaign of the project).
`targeting\_editable` is `false` for a campaign built from your own imported
lead list — its audience is that list, so the targeting fields are locked.
Free, and the natural first call when auditing an account: one request per
campaign tells you whether it is aimed at the right people, before a single
email goes out.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/campaigns/{campaign\_id}

Update campaign definition

Correct a campaign's definition — send only the fields you are changing.
An omitted field keeps its value; an empty string, empty list or `null` clears
it — except `name`, which a campaign always has, so clearing it is a `422`.
An unknown field name is rejected with `422` rather than silently ignored, so
a typo can never look like a successful write. Returns the full definition as
it now stands.
\*\*Re-aiming costs leads.\*\* Every field Explee searches with re-aims the
campaign, exactly as in the app: `name`, `offer`, `customer\_problem`,
`target\_role`, `target\_geography`, `target\_company\_size`, `positive\_criteria`,
`negative\_criteria` and `example\_clients`. A real change to any of them drops
the leads this campaign has not contacted yet and makes Explee search again.
Sending the value a field already has is not a change. Only `language` and
`schedule` change nothing about who is contacted. Emails already sent are never
affected, and contacts already in a sequence keep it.
\*\*The new search is not instant.\*\* On a running campaign it starts about 5
minutes after your \*last\* targeting change, so a series of edits costs one
search, not one per edit. Each further targeting change restarts that wait:
send all your changes, then leave the campaign alone. Until the search starts,
the campaign keeps its current `status` and lead pool; when it starts, `status`
turns `searching`. On a stopped campaign the new targeting applies when you
start it again; on a campaign not launched yet, at launch.
\*\*A running campaign pauses for review.\*\* When the new search finishes, a
campaign that was sending moves to `review` (`status\_reason`
`re\_search\_from\_outreach`) and sends nothing until its new lead list is
approved: `POST /public/api/v1/autogtm/campaigns/{campaign\_id}/approve`. With
Auto-manage campaigns ON it is also approved automatically at the end of the
project's review window (12 hours by default); with it OFF only `approve`
resumes sending.
\*\*Briefs are moderated before they are saved.\*\* `instructions` and
`followup\_instructions` go through the same two checks the app's email editor
runs before it lets you save a brief: the brief itself is judged together with
the campaign's offer (the `offer`, `customer\_problem` and criteria sent in the
same request, if any), and then a sample email is written from the brief for
one of the campaign's leads and that email is checked too. The answer usually
takes 10–30 seconds (up to about 85). A brief or sample email that does not
pass is a `422` and the whole request writes nothing. If moderation cannot
check it in time, the answer is a `503` (with `Retry-After`) and nothing is
written either: send the same request again. At most 3 brief checks per
organization run at once; a fourth is a `429` (with `Retry-After`). A passing
brief applies to the emails written from now on; it does not re-aim the
campaign and does not drop leads.
The rule for this endpoint: \*\*anything a person can edit on the campaign in the
app, you can edit here\*\* — with the exceptions below, each of which exists
because the app validates it in a second step this endpoint cannot reproduce.
Read-only here: `target\_url` and `reply\_instructions` (their own two-step
save in the app), `keywords` (Explee derives it; read-only in the app too) and
`followups` (a project-level setting shared by every campaign of the project:
sending the current values back is accepted, different ones are a `422`; change it on the
project with `PATCH /public/api/v1/autogtm/projects/{project\_id}/email-sequence`).
Budget has `PATCH /public/api/v1/autogtm/campaigns/{campaign\_id}/budget`,
status has `start` / `stop`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : The campaign's briefs didn't pass content moderation, so nothing was saved. Both briefs are checked together, as in the app: rewrite the one at fault and send it again; the campaign keeps its current briefs.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  409
  ```

  : Targeting is locked: this campaign runs on your imported lead list.
* ```
  503
  ```

  : Content moderation couldn't check the brief right now, so nothing was saved. Send the same request again in a minute.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/schedule

Get project sending schedule

Read the project's sending schedule — the app's \*\*Sending schedule\*\* for the
project.
- `days` — the default send days. Every campaign whose `schedule\_source` is
`project` (`GET /public/api/v1/autogtm/campaigns/{campaign\_id}`) sends on them.
- `use\_system\_schedule` — \*\*Smart sending days\*\*: Explee manages the days.
- `holidays` — \*\*Don't send on recipients' holidays\*\*: `strict`, `soft` or `off`.
- `countries` — where the project's leads are, with the time zone and local
business hours each email is timed in. Read-only: the send window always
follows the recipient's local time, so a German lead is written to during
German business hours and a Texan one during Texan hours.
Free.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/projects/{project\_id}/schedule

Update project sending schedule

Change the project's sending schedule. Send only the fields you change — at
least one.
The new days apply to every campaign whose `schedule\_source` is `project`; a
campaign with days of its own keeps them (move it onto the project with
`schedule\_source: "project"` on `PATCH /public/api/v1/autogtm/campaigns/{campaign\_id}`).
Emails already queued for a day that is no longer a send day move to the next
one. Changes nothing about who is contacted. Returns the schedule as it now
stands.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : No fields to update, or a value is invalid.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/targeting

Get project targeting

Read the project's default targeting — the app's \*\*Targeting\*\* for the project:
`target\_geography` and `target\_company\_size`. Every campaign whose
`targeting\_source` is `project` searches with them. Free.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/projects/{project\_id}/targeting

Update project targeting

Change the project's default targeting — the app's \*\*Save & re-search\*\*. Send
only the fields you change — at least one.
\*\*Re-aims campaigns.\*\* Every campaign whose `targeting\_source` is `project` and
whose search this changes drops the leads it has not contacted yet and searches
again, exactly as after the same save in the app; `campaigns` in the answer
lists them with what happens to each. A running campaign starts its new search
about 5 minutes after your \*last\* targeting change, then moves to `review`
until its new lead list is approved (with Auto-manage campaigns ON, also
automatically at the end of the review window). Campaigns with targeting of
their own, and those built from your imported lead lists, are not touched.
Sending the values the project already has changes nothing. Emails already
sent are never affected.
`target\_geography` is read into countries first: text that names no place is a
`422` and nothing is saved.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : No fields to update, or a value is invalid.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy

Get campaign My copy

Read the campaign's first email setup — the two switches of the app's
first-email editor: \*\*Instructions | My copy\*\* (`mode`) and \*\*From project |
Custom\*\* (`source`).
`mode` `instructions`: Explee writes each first email from the `instructions`.
`mode` `my\_copy`: your `subject` and `body` go out, with the variables filled
in for each lead. Both texts are always kept, so switching loses nothing. In
`my\_copy` mode 90% of a campaign's leads get your text and 10% get the AI email
from the saved `instructions`, so you can compare the two. Follow-ups are never
affected.
`source` `project`: the campaign sends the project's first email, and `mode`,
`subject` and `body` are the project's (`GET /public/api/v1/autogtm/projects/{project\_id}/my-copy`).
Switch it with `PUT .../my-copy/source`.
`stopped` is set when Explee switched the first email back to `instructions`
on its own because 10% or more of your text bounced. Free.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy

Update campaign My copy

Turn My copy on or off for one campaign with its own first email (`source`
`campaign`), or change its text — the editor's \*\*Apply\*\*. Send only the fields
you change. `mode` `my\_copy` needs a `body`: send it in the same request unless
the campaign already has one.
A campaign with `source` `project` sends the project's first email and is not
edited here (`409` `follows\_project`): change the project's
(`PATCH /public/api/v1/autogtm/projects/{project\_id}/my-copy`), or give the
campaign its own first (`PUT .../my-copy/source`) and edit that.
The save runs the app's checks before anything is written, so it takes a few
seconds, up to about a minute:
- \*\*The text.\*\* Variables are `{{first\_name}}`, `{{company}}`, `{{job\_title}}`,
`{{company\_city}}`, `{{sender\_first\_name}}`, `{{sender\_name}}` (the
sender's full name), `{{sender\_company}}`, each optionally with a fallback:
`{{company\_city|your city}}`. `{a|b}` picks one
variant per lead. `{{ai: instruction}}` is a line Explee writes for each lead
(up to 5). No links, domains, emails, phone numbers or HTML; the subject
can't start with `Re:` or `Fwd:`. The sign-off is Explee's: the mailbox
persona's name is added under your text, unless the text ends with a
sign-off and 1-3 lines of only `{{sender\_name}}` / `{{sender\_first\_name}}` /
`{{sender\_company}}`, which go out as written.
- \*\*Moderation.\*\* Your text is rendered for 3 leads and checked by the same
moderation as in the app.
A text that fails is a `422` with `code` `my\_copy\_invalid`, every finding in
`errors` (and `warnings`), and nothing saved: fix it and send it again. A text
that passes is saved and goes live for the next first emails; findings worth
fixing come back in `warnings`. Sending the text that is already live is not
checked again. `409` with `code` `my\_copy\_changed`: the text changed while it
was being checked — read it and send your change again. Two saves run at a
time per organization; a third gets `429`: retry it when one finishes.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : `my\_copy\_invalid`: the text failed a check; nothing saved.
* ```
  429
  ```

  : Two My copy saves are already running for your organization (or a rate limit): retry.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  409
  ```

  : `my\_copy\_changed`: the text changed during the checks. `follows\_project`: the campaign sends the project's first email (`source` `project`).

### ``` PUT ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy/source

Set campaign My copy source

Choose where the campaign takes its first email from — the app's \*\*From
project | Custom\*\* switch. `project` makes the campaign send the project's
first email, `campaign` gives it its own. The switch moves the whole first
email, `instructions` included, and loses nothing: switching back brings the
other text back.
A campaign that never had a first email of its own starts from a copy of the
project's (when the project has one), so what its leads get doesn't change
until you edit it. Free, no
checks: both texts already passed them.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/my-copy/preview

Preview campaign first email

See the campaign's first email the way leads get it — the app's \*\*What leads
get\*\* panel. The email that is live now (My copy or the AI email from the
instructions, the campaign's own or the project's) is rendered for the
campaign's 3 preview leads, the same leads the app shows: variables, `{a|b}`
and `{{ai: …}}` lines filled in, signed by the sender.
A rendered email is kept until the text changes, so asking again is instant.
A fresh render writes the `{{ai: …}}` lines and takes seconds per lead. Every
preview call runs in the same two-at-a-time slot per organization as a save
(`429` beyond).
A lead that gets no email comes back with `error` instead of failing the
call: `my\_copy\_skipped` (the lead would be skipped — an empty variable with
no fallback, say), `generation\_failed` (retry), `render\_later` (not rendered
in this call to keep it short — ask again, finished renders are kept),
`no\_leads\_yet` (the campaign has no leads to preview on yet). Free.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Two My copy saves are already running for your organization (or a rate limit): retry.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/my-copy

Get project My copy

Read the project's default first email — \*\*Project defaults\*\* in the app's
first-email editor. Every campaign in `campaign\_ids` sends it.
`mode` `instructions`: Explee writes each first email from the `instructions`.
`mode` `my\_copy`: your `subject` and `body` go out, with the variables filled
in for each lead. Both texts are always kept, so switching loses nothing. In
`my\_copy` mode 90% of a campaign's leads get your text and 10% get the AI email
from the saved `instructions`, so you can compare the two. Follow-ups are never
affected.
Free.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/projects/{project\_id}/my-copy

Update project My copy

Turn My copy on or off for the project's default first email, or change its
text. Send only the fields you change. Every campaign in `campaign\_ids`
(`source` `project`) sends the result; campaigns with their own first email are
not touched.
Turning My copy on needs `body` in the same request, as in the app.
The save runs the app's checks before anything is written, so it takes a few
seconds, up to about a minute:
- \*\*The text.\*\* Variables are `{{first\_name}}`, `{{company}}`, `{{job\_title}}`,
`{{company\_city}}`, `{{sender\_first\_name}}`, `{{sender\_name}}` (the
sender's full name), `{{sender\_company}}`, each optionally with a fallback:
`{{company\_city|your city}}`. `{a|b}` picks one
variant per lead. `{{ai: instruction}}` is a line Explee writes for each lead
(up to 5). No links, domains, emails, phone numbers or HTML; the subject
can't start with `Re:` or `Fwd:`. The sign-off is Explee's: the mailbox
persona's name is added under your text, unless the text ends with a
sign-off and 1-3 lines of only `{{sender\_name}}` / `{{sender\_first\_name}}` /
`{{sender\_company}}`, which go out as written.
- \*\*Moderation.\*\* Your text is rendered for 3 leads and checked by the same
moderation as in the app.
A text that fails is a `422` with `code` `my\_copy\_invalid`, every finding in
`errors` (and `warnings`), and nothing saved: fix it and send it again. A text
that passes is saved and goes live for the next first emails; findings worth
fixing come back in `warnings`. Sending the text that is already live is not
checked again. `409` with `code` `my\_copy\_changed`: the text changed while it
was being checked — read it and send your change again. Two saves run at a
time per organization; a third gets `429`: retry it when one finishes.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : `my\_copy\_invalid`: the text failed a check; nothing saved.
* ```
  429
  ```

  : Two My copy saves are already running for your organization (or a rate limit): retry.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.
* ```
  409
  ```

  : `my\_copy\_changed`: the text changed during the checks.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/email-sequence

Get project email sequence

Read the project's email sequence — \*\*Email sequence → Project defaults\*\* in
the app.
`first\_email`: the `language` emails are written in (`auto` = each lead's own
language) and the first email's `variants` — the AI email written from
`instructions` (variant `a`, always first), your own texts (`my\_copy`:
`subject` + `body`) and any extra briefs — with the percent of new leads each
one gets (`share\_pct`, adding up to 100). Sent by the campaigns in
`first\_email.campaign\_ids`.
`followups`: how many emails the sequence has (`max\_touches`, the first email
included) and how many days apart (`delay\_days`) — the same for every campaign
of the project — and the brief every follow-up is written from
(`instructions`), sent by the campaigns in `followups.campaign\_ids`. Free.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/projects/{project\_id}/email-sequence

Update project email sequence

Change the project's email sequence — send only the blocks and fields you
change; an omitted one keeps its value (`null` is a `422`: leave the field out
instead). Returns the sequence as it now stands.
\*\*First email.\*\* `language`: `auto` or a fixed language for every email of
the campaigns in `first\_email.campaign\_ids`. `variants` is the whole list as
it should stand, the app's variant tabs and split in one write:
- name a saved variant by its `variant\_id` to keep it; a field you leave out
keeps its saved value, so `[{"variant\_id": "a", "share\_pct": 50},
{"variant\_id": "b", "share\_pct": 50}]` only moves the split;
- a variant without `variant\_id` is new and needs `kind` (`instructions` with
`instructions`, or `my\_copy` with `subject` and `body`); it gets the next
free id;
- a saved variant you leave out is removed;
- the first variant is the `instructions` variant `a`; at most 4 variants;
with two or more, every variant carries `share\_pct` and they add up to 100;
they are kept as `a`, then the first `my\_copy`, then the rest.
`instructions` alone is a shortcut for variant `a`'s brief: the other
variants and the split stay. A list the app wouldn't accept is a `422`
`invalid\_variants`; a `variant\_id` the project doesn't have is a `422`
`variant\_not\_found`; two new briefs in one request are a `422`
`one\_new\_brief` (send them one at a time). A new own text runs the app's My
copy checks first (`422` `my\_copy\_invalid`, `409` `my\_copy\_changed`, findings
in `first\_email.warnings`, the same as `PATCH .../my-copy`). If the first
email was changed in the app while this request was being checked, it is a
`409` `first\_email\_changed` and nothing is written: read it and send again.
\*\*Follow-ups.\*\* `max\_touches` and `delay\_days` apply to every campaign of the
project at once: campaigns that are sending pick the new sequence up within
minutes, and leads already in a sequence follow the new count and interval
for their next email. `max\_touches` above your plan's limit is a `422` with
`code` `followups\_over\_plan`, and nothing is written. `instructions` reach the
campaigns in `followups.campaign\_ids`; a campaign with its own follow-up brief
keeps it. An empty string clears the brief.
\*\*Brief checks.\*\* A new brief — a first-email variant's `instructions` or the
follow-up `instructions` — is checked before anything is saved, as in the
app's email editor: it is judged with the project's offer (`422`
`brief\_blocked`), then a sample email is written from it and judged as an
email (`422` `brief\_letter\_blocked`). That takes 10–30 seconds (up to about
85, and up to a minute more when a new own text is checked too). If the
check cannot answer in time it is a `503` `brief\_unchecked` with
`Retry-After`: send the same request again. A link in a brief is a `422`
`brief\_has\_link`: emails with links aren't sent. At most 3 brief checks per
organization run at once; a fourth is a `429`. A brief that is already saved,
or an empty one, is not checked.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : `invalid\_variants` / `variant\_not\_found` / `one\_new\_brief`: the variants list. `my\_copy\_invalid`: a new own text failed a check. `followups\_over\_plan`: more emails than your plan allows. `brief\_blocked` / `brief\_letter\_blocked`: a new brief, or a sample email written from it, failed moderation. `brief\_has\_link`: a brief holds a link. Nothing saved.
* ```
  429
  ```

  : Too many brief or own-text checks running for your organization.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.
* ```
  409
  ```

  : `my\_copy\_changed` / `first\_email\_changed`: the first email changed during the checks.
* ```
  503
  ```

  : `brief\_unchecked`: Content moderation couldn't check the new brief right now, so nothing was saved. Send the same request again in a minute.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/company

Get the Company profile

The project's Company profile — what the app's Project docs page shows. An empty string = not known.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/projects/{project\_id}/company

Edit the Company profile

Edit the project's Company profile — what the app's Project docs page shows.
Send only the fields to change; an empty string clears a field, and
`competitors` replaces the saved list.
The campaigns keep their leads and queue; the next searches and emails read
the new profile.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : No fields to update.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` POST ``` /public/api/v1/autogtm/projects/{project\_id}/company/refetch

Update from website (draft)

Read the project's website, its LinkedIn page and a web search now, and return
a fresh Company profile draft — the app's «Update from website». \*\*Nothing is
saved\*\*: show the draft to your user, then save it with
`PATCH /public/api/v1/autogtm/projects/{project\_id}/company`.
Takes up to a minute. Limits: one read of a domain a minute per organization,
shared with the app's Update button (`429 refetch\_cooldown`, with `Retry-After`),
30 different domains per organization a day
(`429 refetch\_limit`), and 3 reads at once per organization (`429`). Other errors: `422 site\_unreadable`,
`409 project\_blocked`, `400 no\_website` (a project made without a website).

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : `site\_unreadable`.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.
* ```
  409
  ```

  : `project\_blocked`.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/approve

Approve campaign lead list

Approve a campaign's lead list so it starts sending now, instead of waiting for
the automatic approval at the end of the review window — the \*\*Approve\*\*
button in the app.
Only for a campaign in `review`. A campaign already sending (`outreach`) is a
no-op; any other status is a `409`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  409
  ```

  : The campaign is not in `review`, or its project is paused.

### ``` POST ``` /public/api/v1/autogtm/campaigns/import

Create a campaign from your own leads (import)

Create a new campaign from your own lead list (async).
Each call creates a \*\*new\*\* campaign in the given project — the campaign is
built for your leads only (no agent lead discovery) and starts sending
automatically once live, within your project budget.
\*\*How it works:\*\*
1. Submit `project\_id`, a campaign `name`, and up to 30,000 `leads`
2. Receive a `task\_id` immediately
3. Poll `GET /public/api/v1/autogtm/campaigns/import/{task\_id}` until `completed`
4. `result.campaign\_id` is your new campaign — it appears in the campaigns list
\*\*Per lead\*\* — mandatory: `email`, `first\_name`, `last\_name`, `company\_domain`,
`job\_title`; recommended: `linkedin\_url` (enriches the lead from Explee's
contact base for a richer email). Leads missing mandatory fields are skipped
(reported in the result), never a request-level error. Duplicates of leads
already contacted in the project and do-not-contact entries are dropped.
\*\*Your copy brief\*\* — optional `instructions` (first email),
`followup\_instructions` (all follow-ups) and `language`: the same brief you
would type in the app's email editor, set here at import time so no manual
step is needed. Omit them and the campaign is briefed from your project
description alone. A brief is checked by content moderation before the import
is queued, as `PATCH /autogtm/campaigns/{campaign\_id}` checks it: the brief
itself, then a sample email written from it (usually a few seconds, up to about
85): a refused brief or sample email is a `422`, a check that could not finish
is a `503`, and in both cases nothing is imported.
\*\*Map every row back:\*\* give each lead an optional `client\_ref` (your own id
for that row, e.g. a CRM contact id). Once the import is `completed`,
`GET /public/api/v1/autogtm/campaigns/import/{task\_id}/rows` lists every
submitted lead with its `index`, your `client\_ref` and its outcome:
`imported` with the lead's `person\_id`, or `skipped` with a reason code.
\*\*Pricing:\*\* the import itself is free. Emails are verified at send time at
Explee's cost; sending is billed as usual.
\*\*Safe retries:\*\* send an `Idempotency-Key` header (any unique string, e.g. a
UUID) and repeat the exact same request with the same key if you don't get an
answer. Within 24 hours a repeat returns what the first request created (the
same task, list or campaign) and does nothing again. The same key with a different body is rejected (`422`,
`idempotency\_key\_reused`); a repeat that arrives while the first request is
still running gets `409` `idempotency\_key\_in\_use` — wait `Retry-After` seconds
and repeat. A key replays its first answer even if that import later
`failed` — to retry a failed import, send a new key.

#### Parameters

* ```
  Idempotency-Key
  ```

  (header, optional): Optional. Any unique string up to 255 characters (a UUID works well). Send the same key again when you retry this request — after a timeout, a dropped connection or a 5xx — and within 24 hours you get the first answer back instead of a second write. Reusing a key with a different body answers `422` `idempotency\_key\_reused`; a retry that arrives while the first request is still running answers `409` `idempotency\_key\_in\_use` — retry after `Retry-After`.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : The brief didn't pass content moderation, so nothing was imported. Rewrite it and send the import again.
* ```
  429
  ```

  : Too many pending imports, or too many brief checks running.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).
* ```
  409
  ```

  : `idempotency\_key\_in\_use`: a request with this `Idempotency-Key` is still running.
* ```
  503
  ```

  : Content moderation couldn't check the brief right now, so nothing was imported. Send the same request again in a minute.

### ``` GET ``` /public/api/v1/autogtm/campaigns/import/{task\_id}

Campaign import status/result

Check status and retrieve the result of a campaign import.
\*\*Statuses:\*\*
- `pending` — import in progress; `progress` shows the current stage. Poll
every few seconds.
- `completed` — done; `result.campaign\_id` is the new campaign (or `null` if
no leads survived validation/dedup — then no campaign was created).
- `failed` — see `error`.

#### Parameters

* ```
  task_id
  ```

  (path, required): Task ID returned from the import POST.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Import task not found.

### ``` GET ``` /public/api/v1/autogtm/campaigns/import/{task\_id}/rows

Campaign import: every lead's outcome

The outcome of \*\*every\*\* lead you submitted to a completed import, in the order
you sent them — one row per lead, so `total` always equals the number of leads.
Each row carries its `index` in your `leads` array, the `client\_ref` you gave
it, and either `outcome: "imported"` with the lead's `person\_id`, or
`outcome: "skipped"` with a `reason`: `missing\_fields`, `invalid\_email`,
`duplicate\_in\_file`, `already\_contacted`, `already\_in\_project`,
`do\_not\_contact` (on your suppress list or opted out of contact),
`country\_not\_allowed` (in Hong Kong, or in Germany, Austria or Switzerland
while the project's geography does not name that country) or `unknown`.
Page with `offset` / `limit` (up to 5,000 rows per call) until `has\_more` is
false. Before the import is `completed` this answers `409`
`import\_not\_completed`.

#### Parameters

* ```
  task_id
  ```

  (path, required): Task ID returned from the import POST.
* ```
  offset
  ```

  (query, optional): Rows to skip.
* ```
  limit
  ```

  (query, optional): Rows per page, up to 5000.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Import task not found.
* ```
  409
  ```

  : The import is not `completed` yet (`import\_not\_completed`), or it completed before per-lead results existed (`rows\_unavailable`).

### ``` GET ``` /public/api/v1/autogtm/hot-leads

List hot leads

Every \*\*hot lead\*\* across your organization — people who replied to your
outreach with real interest — newest first, as enriched contacts ready to
map into CRM fields.
\*\*Polling:\*\* pass `since` (ISO 8601) with your last poll time to get only
leads that went hot after it — the Zapier/Make pattern. `became\_hot\_at` of
the newest item is your next cursor. `became\_hot\_at` is when the lead turned
hot in Explee, usually a few minutes after they wrote (`replied\_at`). A lead
can come back with a newer `became\_hot\_at` when they reply again, so upsert
on `person\_id`. Pass `project\_id` to get one project's leads only.
A lead leaves the feed when you dismiss it in the inbox («Not a hot lead»)
or when it later unsubscribes. To read the full conversation or answer:
`GET /autogtm/campaigns/{campaign\_id}/inbox/{person\_id}` and `…/reply`.

#### Parameters

* ```
  campaign_id
  ```

  (query, optional): Only this campaign. Omit for the whole organization.
* ```
  project_id
  ```

  (query, optional): Only this project. Omit for the whole organization.
* ```
  since
  ```

  (query, optional): Only leads that became hot at/after this time (ISO 8601). Use for polling.
* ```
  limit
  ```

  (query, optional): Page size.
* ```
  offset
  ```

  (query, optional): Pagination offset.
* ```
  source
  ```

  (query, optional): Set by our ready-made Zapier and AI-agent recipes; counts delivered leads per source in Settings → Integrations. Omit it in your own code.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : `campaign\_id` or `project\_id` not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/erased-leads

List erased leads

Leads you received from Explee that were later erased at a GDPR request: review what you
keep of each one — in your CRM, sheets and automations — under your own privacy process.
Every project of your organization, archived ones too; pass `project\_id` for one project.
Oldest first.
Each item carries only the ids you got the lead with: `lead\_id` is the `person\_id` of
the hot-leads feed, webhooks and Zapier, `campaign\_id` the campaign. The person's name
and address are already gone from Explee, so match on the id you stored.
\*\*Polling:\*\* pass `cursor` (the `next\_cursor` of your previous response) on every next
call. While `has\_more` is true, call again; once it is false, keep `next\_cursor` and
come back with it later. A lead shows here about ten minutes after its erasure.
Without `cursor` the list starts from the first erased lead,
or from `erased\_after` when you pass it (a poller with no state of its own, like a Zap,
reads a recent window and drops what it saw by `lead\_id`).
Webhooks get the same news as the `lead.erased` event.

#### Parameters

* ```
  project_id
  ```

  (query, optional): Only this project. Omit for the whole organization.
* ```
  cursor
  ```

  (query, optional): The `next\_cursor` of your previous response.
* ```
  erased_after
  ```

  (query, optional): Only leads erased at or after this time (RFC 3339). Ignored with `cursor`.
* ```
  limit
  ```

  (query, optional): Page size.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/leads

List contacted leads

Every lead this campaign has already emailed — the contact, how many emails
they got and when, and where the conversation stands (replied, bounced,
unsubscribed, the status your team set, the latest reply). Most recently
emailed first. The same list as \*\*Export CSV\*\* on the Sent tab.
The list is live: a lead emailed again moves to the top, so upsert on
`person\_id` when you walk the pages by `offset`.
\*\*To walk a live campaign without missing a lead,\*\* pass
`order=first\_emailed`: the leads come oldest first email first, and each
response carries `next\_cursor`. Pass only `cursor` (the `next\_cursor` of the
previous response) on every next call. While `has\_more` is true, call again;
once it is false, keep `next\_cursor` and come back with it later to read the
leads emailed since. A lead's first email never changes, so this walk doesn't
skip or repeat a lead while the campaign sends. A lead appears here once its
first email has settled: usually a minute after it, longer while an earlier
email of the campaign is still being confirmed.
Leads that haven't been emailed yet are not listed. Available on the plans that
include lead export; other plans get `403`.
To read the full conversation or answer:
`GET /autogtm/campaigns/{campaign\_id}/inbox/{person\_id}` and `…/reply`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  limit
  ```

  (query, optional): Page size, up to 5000.
* ```
  offset
  ```

  (query, optional): Pagination offset.
* ```
  order
  ```

  (query, optional): `last\_emailed` (default): most recently emailed first, paged by `offset`. `first\_emailed`: by first email, oldest first, paged by `cursor`.
* ```
  cursor
  ```

  (query, optional): The `next\_cursor` of your previous response; implies `order=first\_emailed`.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  403
  ```

  : Lead export isn't available on your plan.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/collected-leads

Preview collected leads

Who this campaign is about to contact: the first 100 leads it collected,
best match first, whether or not they got an email yet. The same list the
\*\*People\*\* tab opens with, so you can show it to the person who approves a
campaign in review.
Display fields only: name, job title, company, LinkedIn profile and country. There is no
email address or phone here; a lead's address comes with
`GET /autogtm/campaigns/{campaign\_id}/leads` once the lead has been emailed.
The list stops at 100 leads and has no next page. How many leads the
campaign collected in total is `collected\_leads\_total` in
`GET /autogtm/campaigns/{campaign\_id}/analytics`. No credits are charged.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  limit
  ```

  (query, optional): How many leads to return, up to 100.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/inbox

List project inbox conversations

List the project's conversations (contacted people) across all its campaigns,
most recent first — the app's Inbox. Pass `campaign\_id` for one campaign only.
\*\*Tabs:\*\* `need\_reply` — replies awaiting a human answer (start here),
`replied` — everyone who replied, `sent` — everyone contacted. Omit for the
full universe.
Each conversation carries its `campaign\_id`: read the thread and reply at
`…/campaigns/{campaign\_id}/inbox/{person\_id}`. To poll for what changed since
your last call, use `…/projects/{project\_id}/inbox/changes`.

#### Parameters

* ```
  project_id
  ```

  (path, required)
* ```
  campaign_id
  ```

  (query, optional): Only this campaign's conversations. Omit for the whole project.
* ```
  tab
  ```

  (query, optional): Filter: `need\_reply`, `replied` or `sent`. Omit for all.
* ```
  limit
  ```

  (query, optional): Page size.
* ```
  offset
  ```

  (query, optional): Pagination offset.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization, or the campaign is not in it.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/inbox/changes

List project inbox changes

The project's conversations, across all its campaigns, with a new message since
your last call. Pass `campaign\_id` for one campaign only. Each conversation
carries its `campaign\_id` for the thread and reply paths.
Only a reply from the lead (and its classification) or your reply to them
counts, oldest first. Campaign emails (first touch, follow-ups) don't count,
and neither does a lead status you change in the app. Use it to react to
replies without re-reading the inbox.
\*\*First call:\*\* pass `since` (ISO 8601), or nothing to read every conversation
that has a reply, from the start. \*\*Every next call:\*\* pass only `cursor` — the
`next\_cursor` of the previous response. While `has\_more` is true, call again
right away; once it is false, store `next\_cursor` and come back with it on your
next poll.
A conversation comes back each time it gets a message, and now and then without
one (a status write on its latest reply), so upsert on `person\_id`. A page can
hold fewer than `limit` conversations, or none, while `has\_more` is
true. A change shows up here about a minute after it happens. A conversation
hidden from the inbox (e.g. it unsubscribed) stops coming back. `needs\_reply`
and `lead\_status` are as of the call; a status changed in the app since does
not bring the conversation back, so re-read the thread before you act on it.

#### Parameters

* ```
  project_id
  ```

  (path, required)
* ```
  campaign_id
  ```

  (query, optional): Only this campaign's conversations. Omit for the whole project.
* ```
  since
  ```

  (query, optional): First call only: conversations with a message at/after this time (ISO 8601). Omit both `since` and `cursor` to read from the start.
* ```
  cursor
  ```

  (query, optional): Every next call: the `next\_cursor` of your previous response.
* ```
  limit
  ```

  (query, optional): Page size.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization, or the campaign is not in it.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox

List campaign inbox conversations

\*\*Deprecated — use `GET /public/api/v1/autogtm/projects/{project\_id}/inbox?campaign\_id=…`\*\*,
which reads the same conversations and the whole project in one call. This path
keeps working.
List the campaign's conversations (contacted people), most recent first.
\*\*Tabs:\*\* `need\_reply` — replies awaiting a human answer (start here),
`replied` — everyone who replied, `sent` — everyone contacted. Omit for the
full universe.
To poll for what changed since your last call, use `…/inbox/changes`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  tab
  ```

  (query, optional): Filter: `need\_reply`, `replied` or `sent`. Omit for all.
* ```
  limit
  ```

  (query, optional): Page size.
* ```
  offset
  ```

  (query, optional): Pagination offset.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/changes

List campaign inbox changes

\*\*Deprecated — use `GET /public/api/v1/autogtm/projects/{project\_id}/inbox/changes?campaign\_id=…`\*\*.
This path keeps working.
The campaign's conversations with a new message since your last call.
Only a reply from the lead (and its classification) or your reply to them
counts, oldest first. Campaign emails (first touch, follow-ups) don't count,
and neither does a lead status you change in the app. Use it to react to
replies without re-reading the inbox.
\*\*First call:\*\* pass `since` (ISO 8601), or nothing to read every conversation
that has a reply, from the start. \*\*Every next call:\*\* pass only `cursor` — the
`next\_cursor` of the previous response. While `has\_more` is true, call again
right away; once it is false, store `next\_cursor` and come back with it on your
next poll.
A conversation comes back each time it gets a message, and now and then without
one (a status write on its latest reply), so upsert on `person\_id`. A page can
hold fewer than `limit` conversations, or none, while `has\_more` is
true. A change shows up here about a minute after it happens. A conversation
hidden from the inbox (e.g. it unsubscribed) stops coming back. `needs\_reply`
and `lead\_status` are as of the call; a status changed in the app since does
not bring the conversation back, so re-read the thread before you act on it.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  since
  ```

  (query, optional): First call only: conversations with a message at/after this time (ISO 8601). Omit both `since` and `cursor` to read from the start.
* ```
  cursor
  ```

  (query, optional): Every next call: the `next\_cursor` of your previous response.
* ```
  limit
  ```

  (query, optional): Page size.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}

Read a conversation thread

The full conversation with one contact: our outbound emails and their replies,
in order, plus the reply gate (`can\_reply`). Every message carries its `cc`
addresses and the metadata of its `attachments` (name, type, size).
To answer, POST to `/reply` with just your message text. A message in another
language reads in English at `…/messages/{id}/translation`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  person_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/attachments/{attachment\_id}

Download an attachment

Get a download link for a file attached to a message in this conversation —
one the lead sent you or one you sent. Take `attachment\_id` from
`messages[].attachments[].id` of the thread.
Returns `url`, a signed link to the file valid for 5 minutes (`expires\_at`):
fetch it with a plain GET, no API key. A file listed with `stored: false` was
received but could not be stored — `410`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  person_id
  ```

  (path, required)
* ```
  attachment_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such attachment in this conversation, or campaign not found.
* ```
  410
  ```

  : The file was received but could not be stored (`stored: false`).

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{lead\_id}/messages/{message\_id}/translation

Read a message in English

One message of this conversation in English — a reply the lead wrote in another
language, or an email of yours that went out. `lead\_id` is the conversation's
`person\_id`; take `message\_id` from `messages[].id` of the thread.
`text` is the message as the thread shows it (`body\_text`, quoted history
stripped), translated; `source\_text` is that same message as it was written,
and `source\_language` names its language. A message already in English comes
back unchanged.
Free. The first call for a message takes a second or two; the translation is
then kept for 30 days and later calls answer at once. A message over
8000 characters is not translated — `422`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  lead_id
  ```

  (path, required): The conversation's `person\_id`, as the inbox lists it.
* ```
  message_id
  ```

  (path, required): `messages[].id` of the thread.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : The message is over 8000 characters (`message\_too\_long`).
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such message in this conversation, or it has no text, or campaign not found.
* ```
  503
  ```

  : The translator did not answer (`translation\_unavailable`) — retry.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{lead\_id}/reply-draft

Draft a reply

The reply Explee would write to this lead's latest message — the same draft the
Explee Inbox puts in its reply box. `lead\_id` is the conversation's `person\_id`.
Put `body\_text` in your own reply box, let a person edit it, then send it with
`POST …/inbox/{person\_id}/reply`. Nothing is sent by this call.
Free. The first call for a conversation takes up to 30 seconds; the draft is
then kept for 7 days and later calls answer at once. A new message from the
lead gets a new draft.
Up to 300 calls an hour and 4 at once per organization — ask for
the draft when a person opens the conversation, not for every conversation in advance.
A conversation you can't reply to (`can\_reply: false` in the thread) answers
`403`; one where the last message is yours answers `409` — there is nothing to
answer yet.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  lead_id
  ```

  (path, required): The conversation's `person\_id`, as the inbox lists it.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Over the hourly or the concurrent draft limit of the organization.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  403
  ```

  : Reply blocked (`reply\_blocked`) — the thread's `reply\_blocked\_reason` says why.
* ```
  409
  ```

  : The last message of the conversation is yours (`already\_answered`).
* ```
  503
  ```

  : The writer did not answer (`draft\_unavailable`) — retry.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/attachments

Upload an attachment

Upload a file to attach to a reply in this campaign. Send it as
`multipart/form-data` with the field `file`, then pass the returned `id` in
`attachment\_ids` of `…/inbox/{person\_id}/reply`.
\*\*Limits:\*\* up to 25 MB per file; PDF, PNG, JPEG, GIF, WebP, DOCX, PPTX, XLSX,
TXT. Every file is checked by the same content moderation as uploads in the app
— a refused file is `400` with the reason; if the check is briefly unavailable,
`503` (retry). A reply carries up to 10 files, and their total must fit the
sending mailbox (`413` on `…/reply`). Up to 200 uploads per hour per API key
(`429` beyond that).

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : More than 200 uploads in the last hour for this API key.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  400
  ```

  : File refused by content moderation, or its type is not allowed.
* ```
  413
  ```

  : File larger than 25 MB.
* ```
  503
  ```

  : Moderation or file storage briefly unavailable — retry.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/reply

Reply in a thread

Reply to this contact — send just the message text.
You reply to the \*\*lead\*\*, not to an email address: the server resolves the
recipient, the subject (`Re: …`) and the threading from the contact's real
conversation, so a reply can only ever go back to the person who wrote to you —
never to an address you supply. The message goes through the same compliance
gate and content moderation as replies sent from the app.
\*\*Files:\*\* upload each via `POST …/attachments` and pass the ids in
`attachment\_ids` (up to 10). Allowed only in a thread the lead has replied to.
\*\*Cc:\*\* by default the reply keeps the people the lead had on Cc (`reply\_all`,
only when their latest message is a real conversation — as in the app)
plus your campaign's `reply\_cc\_emails`. Add per-reply addresses in
`cc\_emails`; set `reply\_all: false` to drop the lead's Cc.
Allowed only for a contact who has \*\*replied\*\* and isn't `unsubscribe`
— otherwise `403`. You may send at most three replies per message the lead sent
you (`429` if exceeded). The send is recorded under your organization's owner
identity (an API key carries no user).

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  person_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Too many replies to this contact in the last 24h.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  403
  ```

  : Reply blocked: `unsubscribe` thread, or the contact never replied.
* ```
  409
  ```

  : Another reply to this contact is being sent right now — retry after the `Retry-After` seconds.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/note

Read the lead note

The team-shared note on this lead — the same free-text field your team sees
and edits in the Explee inbox (Lead info panel). `note` is `null` when no
note has been set.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  person_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign or lead not found, or not owned by your organization.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/note

Set the lead note

Set (or clear) the lead's team-shared note. The note is one shared text per
lead, last-write-wins — a write here replaces what a teammate typed in the
app, and vice versa.
Pass `{"note": null}` (or an empty string) to clear it.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  person_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign or lead not found, or not owned by your organization.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/status

Set the lead status

Set (or clear) the lead's status — the same status picker your team uses in
the Explee inbox, and the `lead\_status` the inbox list returns.
- `status` is one of the project's statuses: `Hot`, `Demo`, `Won`, `Lost`,
`Unqualified`, or a custom stage added in the app. A project with a reply
goal also has the goal's status: `Call booked`, `Chat started`, `Signed up`
or `Goal reached`; a project without one has `Call booked`. An unknown name answers 400 with the allowed list. `null`
clears the status.
- A status can be set only after the lead has replied (409 before that);
clearing always works.
- Any status but `Hot` cancels a pending autopilot reply to this lead.
- `Hot`, `Demo`, `Won` and the goal's status (`Call booked` without a goal)
push the lead to your connected HubSpot, as in the app.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  person_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign or lead not found, or not owned by your organization.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/inbox/{person\_id}/mark-replied

Mark the conversation as replied

Mark the conversation as replied — you answered the lead outside Explee.
The conversation leaves the `need\_reply` tab and the inbox badge, and a
pending autopilot reply to this lead is cancelled. The lead's status does not
change. If the lead writes again, the conversation comes back to `need\_reply`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  person_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign or lead not found, or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/budget

Get project daily budget

Read the project's total daily outreach budget (the anchor the dashboard
slider sets).
Per-campaign allocations are derived from this number automatically — see
`daily\_limit\_usd` on each campaign in `GET /autogtm/campaigns`.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/projects/{project\_id}/budget

Set project daily budget

Set the project's total daily outreach budget.
The change is spread across the project's active campaigns proportionally —
exactly what the dashboard slider does. \*\*`0` pauses all sending\*\* while
keeping campaigns configured (the explicit off switch): the sending campaigns
park at once, as with the app's Stop. Range `0`–`1000`, the slider's range;
above `0` the budget is at least the app's minimum (`$10` unless your account
has a lower one), and a budget already under it can only go up.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/budget

Set campaign daily budget

Set one campaign's daily budget.
The campaign's `daily\_limit\_usd` is set directly and the project's total daily
budget follows as the sum of its running campaigns — the other campaigns are not
touched (grow or shrink the total spend, not redistribute a fixed one).
\*\*Editable only while Autopilot is OFF\*\* (`GET/PATCH …/projects/{id}/autopilot`):
while it's ON the agent owns the split and this returns `409`. A paused / not-yet-
running campaign holds no allocation, so setting its budget also returns `409` —
resume it first. To set the whole-project budget instead, use
`PATCH …/projects/{id}/budget`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  409
  ```

  : Auto-manage campaigns is ON (budget is agent-managed) or the campaign is not running.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/stop

Stop campaign

Stop a campaign \*\*from any status\*\*, idempotently: interrupts a running lead
search, cancels queued outreach emails, and freezes a pending review's
auto-approve countdown. Nothing sends until it is started again.
Always available, in either mode — stopping is the user's right; only
(re)starting is agent-owned while Auto-manage campaigns is ON.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/start

Start campaign

Re-enable a stopped campaign — the status-aware inverse of stop:
- stopped while sending → resumes sending (requires an affordable balance);
- stopped in review → un-freezes the review countdown;
- stopped during lead search → re-runs the search.
Already-running or archived campaigns are a no-op.
Returns \*\*409\*\* while Auto-manage campaigns is enabled for the project — Explee decides
when campaigns start. Exception: a campaign you parked yourself (stopped, or
restored from archive) can always be started again, in either mode. Turn
Autopilot off (`PATCH …/projects/{project\_id}/autopilot`) to start any other
campaign yourself. A campaign paused by billing (daily budget $0, no card,
unpaid balance) gets a 409 that names that cause: fix it and the campaign
resumes on its own.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account. `no\_card`: no card was ever accepted for your organization. Add one on the Billing page of the Explee app, then retry.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.
* ```
  409
  ```

  : Auto-manage campaigns is ON for the project — Explee decides when campaigns start. A campaign paused by billing is refused too; the message names the cause to fix. `code`: `autopilot\_managed`, `billing\_paused` or `blocked\_by\_moderation`.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/archive

Archive campaign

Archive a campaign \*\*from any status\*\*: signals a running lead search to stop,
cancels queued outreach emails and pending auto-replies, and drops the
campaign from `GET /public/api/v1/autogtm/campaigns` and from the budget split.
Always available, in either mode, like stop. Archiving an archived campaign is
a no-op. Undo with `POST …/campaigns/{campaign\_id}/unarchive`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` POST ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/unarchive

Unarchive campaign

Restore an archived campaign. It comes back \*\*paused\*\* and sends nothing until
you call `POST …/campaigns/{campaign\_id}/start`, which is allowed even while
Auto-manage campaigns is on. Auto-reply stays off.
A campaign that is not archived is left as is (no-op). Find archived campaign
ids with `GET /public/api/v1/autogtm/campaigns?include\_archived=true`.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/analytics

Campaign analytics

Campaign performance for a period: emails sent, replies, reply rate, hot leads,
spend, cost per lead, budget allocation, the leads pool and the manual lead
funnel. The same numbers the Explee dashboard shows — use them to drive your
own budget/start/stop decisions.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  period
  ```

  (query, optional): Aggregation window.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/analytics

Project analytics

Project-level performance for a period: the aggregate totals (emails, replies,
reply rate, hot leads, spend) plus the per-campaign breakdown — exactly what the
Explee dashboard shows for a project. Both the totals and the per-campaign rows
cover the requested `period`.

#### Parameters

* ```
  project_id
  ```

  (path, required)
* ```
  period
  ```

  (query, optional): Aggregation window.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/emails/performance

Email performance

Which email of the campaign works best.
- `steps` — each email of the sequence (1 = the first email, 2 = the first follow-up, …): emails sent, human
replies to it, hot replies and the reply rate in `period`. Sends count by when they went out, replies by when
they came in.
- `first\_email\_variants` — when the first email has two or more variants: each one's leads, replies and hot
replies, all time, as the app's \*\*Variants and results\*\* table shows them. Counted in the background, a few
minutes late (`computed\_at`).
`hot\_replies` counts replies read as hot; the campaign's `hot\_leads` in `/analytics` counts leads marked Hot,
so the two can differ. `replies` counts reply rows, as `/analytics` does. Sends and replies count by their own
time, so over a short period a step's rate is approximate. Steps are cached for 10 minutes. Free.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)
* ```
  period
  ```

  (query, optional): Window for `steps`: sends by when they went out, replies by when they came in.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `campaign\_id` (or not your campaign).

### ``` GET ``` /public/api/v1/autogtm/campaigns/{campaign\_id}/status

Campaign send state

Is this campaign sending right now, and if not, why — the status line the
Explee app shows on the project page, for one campaign.
- `state` — one stable code (see the field). `sending\_now` is `true` only for
`sending` and `scheduled`.
- `message` — the reason in one sentence; `next\_action` — the call (or app step)
that unblocks it, `null` when there is nothing to do but wait.
- `today` — emails sent and queued today, the next queued send, today's spend
against the campaign's daily budget.
- `allowed\_actions` — the control calls the campaign accepts now (`start`,
`stop`, `approve`, `archive`, `unarchive`); anything not listed answers 409
or can only be a no-op. `start` while a lead search already runs is accepted
and changes nothing. `start` is left out while the project's daily budget is
$0 or a payment problem stops sending (`zero\_budget`, `no\_payment\_method`,
`balance\_empty`, `payment\_failed`): fix that first.
Project- and account-level blockers (a $0 project budget, no payment method, an
empty balance, a failed payment, moderation) stop this campaign too, so they are
reported here as its `state`. Free, read-only; poll it no more than once a
minute — the counters behind it refresh every two minutes.

#### Parameters

* ```
  campaign_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Campaign not found or not owned by your organization.

### ``` POST ``` /public/api/v1/autogtm/suppress-list/people

Suppress people

Store a list of people to suppress — the same lists the \*\*Suppress list\*\* page
in the app shows, so a list pushed from your CRM sits next to the CSVs your
team uploaded and behaves identically.
A list applies to \*\*every\*\* outreach campaign of the projects it covers, running
or not: all projects of your organization by default, or only the ones you name
in `project\_ids` (an agency keeps each client's list to that client's projects).
Every email is checked against it right before it goes out, so an address added
here stops a sequence that is already mid-flight, not just future ones.
Matching is exact: a person by their email address (case-insensitive, but
`[email protected]` and `[email protected]` are two different entries), a company by
its domain (the lead's company domain or the domain of its email address —
`acme.com` does not cover `eu.acme.com`, list each domain you use). A company
entry that starts with a dot is a domain zone: `.de` covers every domain under
`.de`, `.gov.my` every domain under `.gov.my`.
One call = one list, exactly like uploading one CSV: a `list` name that is
already taken gets a `(2)` suffix rather than merging, and lists are
independent — the same person on two lists is suppressed until both are gone.
Delete a list you no longer want. All your people lists together hold at most
500,000 entries (a person on two lists counts twice): a call that would go past it is a `422` with the code
`suppress\_list\_limit` and stores nothing. A sync that sends the whole CRM each
time deletes its previous list.
Each person needs at least one identifier: an email, a LinkedIn URL, or a full
name; a row left without a usable one (including a malformed address) comes back
in `skipped` instead of failing the whole batch. \*\*Outreach stops on the email\*\* — the name and LinkedIn fields are stored
but not actively used today; they are kept because a suppressed person is more
than their email address, and the day outreach runs somewhere other than email
(LinkedIn and the like) those are the fields that will match. To suppress
everyone at a company use the companies endpoint.
\*\*Safe retries:\*\* send an `Idempotency-Key` header (any unique string, e.g. a
UUID) and repeat the exact same request with the same key if you don't get an
answer. Within 24 hours a repeat returns what the first request created (the
same task, list or campaign) and does nothing again. The same key with a different body is rejected (`422`,
`idempotency\_key\_reused`); a repeat that arrives while the first request is
still running gets `409` `idempotency\_key\_in\_use` — wait `Retry-After` seconds
and repeat. A key replays its first answer even if that import later
`failed` — to retry a failed import, send a new key.

#### Parameters

* ```
  Idempotency-Key
  ```

  (header, optional): Optional. Any unique string up to 255 characters (a UUID works well). Send the same key again when you retry this request — after a timeout, a dropped connection or a 5xx — and within 24 hours you get the first answer back instead of a second write. Reusing a key with a different body answers `422` `idempotency\_key\_reused`; a retry that arrives while the first request is still running answers `409` `idempotency\_key\_in\_use` — retry after `Retry-After`.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : `project\_not\_found`: a `project\_ids` entry is not a project of yours (on a PATCH, ids the list already names are kept as-is, a deleted project's included). `suppress\_list\_limit`: your people lists would hold more than 500,000 entries — delete the lists you no longer need (a sync: delete the previous list) and send again.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  409
  ```

  : `idempotency\_key\_in\_use`: a request with this `Idempotency-Key` is still running.

### ``` GET ``` /public/api/v1/autogtm/suppress-list/people

People suppress lists

Your people lists — the ones on the app's Suppress list page, newest first.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/autogtm/suppress-list/people/{list\_name}

Read a people list

The people stored in one list. `total` is the exact size; page through it with `limit`/`offset`.

#### Parameters

* ```
  list_name
  ```

  (path, required): List name.
* ```
  limit
  ```

  (query, optional): Entries per page.
* ```
  offset
  ```

  (query, optional): Entries to skip.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such list in your organization.

### ``` PATCH ``` /public/api/v1/autogtm/suppress-list/people/{list\_name}

Change a people list's projects

Change which projects a list applies to: `{"project\_ids": [4021, 4022]}`, or
`{"project\_ids": null}` for all projects of your organization. Takes effect on
the next email: narrowing a list re-opens sending to the projects it no longer
covers, widening it stops them. Emails already cancelled by the list stay
cancelled. An empty array is a `422` — to apply a list nowhere, delete it.
Ids the list already names are kept as-is: sending back the id of a project
you have since deleted does not fail.

#### Parameters

* ```
  list_name
  ```

  (path, required): List name.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : `project\_not\_found`: a `project\_ids` entry is not a project of yours (on a PATCH, ids the list already names are kept as-is, a deleted project's included).
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such list in your organization.

### ``` DELETE ``` /public/api/v1/autogtm/suppress-list/people/{list\_name}

Delete a people list

Remove a whole list, exactly like deleting it on the Suppress list page — its people stop being suppressed unless another list still holds them.

#### Parameters

* ```
  list_name
  ```

  (path, required): List name.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such list in your organization.

### ``` POST ``` /public/api/v1/autogtm/suppress-list/companies

Suppress companies

Store a list of company domains to suppress — nobody at these companies is
contacted.
A list applies to \*\*every\*\* outreach campaign of the projects it covers, running
or not: all projects of your organization by default, or only the ones you name
in `project\_ids` (an agency keeps each client's list to that client's projects).
Every email is checked against it right before it goes out, so an address added
here stops a sequence that is already mid-flight, not just future ones.
Matching is exact: a person by their email address (case-insensitive, but
`[email protected]` and `[email protected]` are two different entries), a company by
its domain (the lead's company domain or the domain of its email address —
`acme.com` does not cover `eu.acme.com`, list each domain you use). A company
entry that starts with a dot is a domain zone: `.de` covers every domain under
`.de`, `.gov.my` every domain under `.gov.my`.
One call = one list, exactly like uploading one CSV: a `list` name that is
already taken gets a `(2)` suffix rather than merging, and lists are
independent. Delete a list you no longer want.
Domains are normalized (`https://www.acme.com/careers` → `acme.com`), so two
spellings of one company collapse into a single entry. Values that are not a
domain come back as `skipped`. Subdomains are separate entries — `acme.com`
does not cover `eu.acme.com`.
\*\*Domain zones.\*\* A value with a leading dot is a zone and covers every domain
in it: `{"list": "no-germany", "domains": [".de", ".gov.my"]}` stops outreach to
every company and address under `.de` and `.gov.my`. Without the dot (`gov.my`)
it is one exact domain. A zone is not a country check: `.com` addresses of a
German company still go out. The app shows the zones you add in the app on its
own \*\*Domain zones\*\* list; a zone sent here sits in the list you name, with that
list's `project\_ids`.
\*\*Safe retries:\*\* send an `Idempotency-Key` header (any unique string, e.g. a
UUID) and repeat the exact same request with the same key if you don't get an
answer. Within 24 hours a repeat returns what the first request created (the
same task, list or campaign) and does nothing again. The same key with a different body is rejected (`422`,
`idempotency\_key\_reused`); a repeat that arrives while the first request is
still running gets `409` `idempotency\_key\_in\_use` — wait `Retry-After` seconds
and repeat. A key replays its first answer even if that import later
`failed` — to retry a failed import, send a new key.

#### Parameters

* ```
  Idempotency-Key
  ```

  (header, optional): Optional. Any unique string up to 255 characters (a UUID works well). Send the same key again when you retry this request — after a timeout, a dropped connection or a 5xx — and within 24 hours you get the first answer back instead of a second write. Reusing a key with a different body answers `422` `idempotency\_key\_reused`; a retry that arrives while the first request is still running answers `409` `idempotency\_key\_in\_use` — retry after `Retry-After`.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : `project\_not\_found`: a `project\_ids` entry is not a project of yours (on a PATCH, ids the list already names are kept as-is, a deleted project's included).
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  409
  ```

  : `idempotency\_key\_in\_use`: a request with this `Idempotency-Key` is still running.

### ``` GET ``` /public/api/v1/autogtm/suppress-list/companies

Company suppress lists

Your blocked-company lists — the ones on the app's Suppress list page, newest first.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/autogtm/suppress-list/companies/{list\_name}

Read a company list

The domains stored in one list. `total` is the exact size; page through it with `limit`/`offset`.

#### Parameters

* ```
  list_name
  ```

  (path, required): List name.
* ```
  limit
  ```

  (query, optional): Entries per page.
* ```
  offset
  ```

  (query, optional): Entries to skip.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such list in your organization.

### ``` PATCH ``` /public/api/v1/autogtm/suppress-list/companies/{list\_name}

Change a company list's projects

Change which projects a list applies to: `{"project\_ids": [4021, 4022]}`, or
`{"project\_ids": null}` for all projects of your organization. Takes effect on
the next email: narrowing a list re-opens sending to the projects it no longer
covers, widening it stops them. Emails already cancelled by the list stay
cancelled. An empty array is a `422` — to apply a list nowhere, delete it.
Ids the list already names are kept as-is: sending back the id of a project
you have since deleted does not fail.

#### Parameters

* ```
  list_name
  ```

  (path, required): List name.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : `project\_not\_found`: a `project\_ids` entry is not a project of yours (on a PATCH, ids the list already names are kept as-is, a deleted project's included).
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such list in your organization.

### ``` DELETE ``` /public/api/v1/autogtm/suppress-list/companies/{list\_name}

Delete a company list

Remove a whole list, exactly like deleting it on the Suppress list page — its companies stop being suppressed unless another list still blocks them.

#### Parameters

* ```
  list_name
  ```

  (path, required): List name.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such list in your organization.

### ``` POST ``` /public/api/v1/autogtm/webhooks

Add a webhook

Add a webhook: we POST each new event of the project to `url`, signed with the
webhook's own secret (returned here). A project can have up to
20 webhooks; they also appear in the app under
\*\*Settings → Integrations\*\*. Zapier REST hooks: subscribe with this call,
unsubscribe with `DELETE /autogtm/webhooks/{id}`.
\*\*Events.\*\* Every reply, the moment a lead turns hot, a lead erased at a GDPR
request, and a call booked, moved or canceled on your booking page. Subscribe to the ones your workflow needs; with both
reply events, a hot reply arrives as each.
`hot\_lead.received` — \*\*lead turns hot\*\*: once per lead, when its reply is Hot. A
later reply of the same lead does not send it again. Use it to create a deal. The
body is the lead exactly as `GET /autogtm/hot-leads` returns it, in an envelope:
```json
{"event": "hot\_lead.received", "delivery\_id": "…", "created\_at": "…",
"project\_id": 12, "test": false, "lead": {…}}
```
`reply.received` — \*\*every reply\*\*: each reply the inbox shows, hot, not interested,
auto-replies and out-of-office included. What the inbox hides is not sent
(unsubscribes, system noise, removal requests). The body carries the lead and
the reply:
```json
{"event": "reply.received", "delivery\_id": "…", "created\_at": "…",
"project\_id": 12, "test": false,
"lead": {"person\_id": "…", "campaign\_id": 34, "name": "…", "email": "…", …},
"reply": {"id": "…", "intent": "not\_interested", "is\_hot": false,
"subject": "…", "text": "…", "received\_at": "…"}}
```
`lead.erased` — \*\*a lead you received was erased at a GDPR request\*\*. Sent to a webhook
subscribed to it that delivered the lead (a hot lead or a reply): review what you keep
of the lead under your own privacy process. The lead carries only the ids you got it
with; its details are already gone from Explee, so your flow must not expect a name or
an email. The same `delivery\_id` comes on every retry. Your organization's admins also
get an email about every erased lead, whatever the webhooks take:
```json
{"event": "lead.erased", "delivery\_id": "…", "created\_at": "…",
"project\_id": 12, "test": false, "lead": {"person\_id": "…", "campaign\_id": 34}}
```
`meeting.booked` / `meeting.moved` / `meeting.canceled` — \*\*a call on your booking
page\*\* (book.explee.com) was booked, moved to another time or canceled there. Sent when
your team gets the meeting email: a few minutes after the change, one event for a quick
series (canceled and booked again arrives as one `meeting.moved`). Your own changes in
Google Calendar send nothing. `lead.person\_id` is null for a booking from the shared link;
`start\_at` / `end\_at` are null once canceled, `old\_start\_at` for a fresh booking. The same
`delivery\_id` comes on every retry:
```json
{"event": "meeting.moved", "delivery\_id": "…", "created\_at": "…",
"project\_id": 12, "test": false,
"lead": {"person\_id": "…", "name": "…", "email": "…", "company\_name": "…"},
"meeting": {"id": "…", "start\_at": "…", "end\_at": "…", "old\_start\_at": "…",
"join\_url": "…", "campaign\_id": 34, "campaign\_name": "…"}}
```
Only leads that turn hot, and replies that arrive, after the webhook was added
are sent, each once per webhook; earlier ones are in the hot-leads feed and the
inbox. A delivery that fails on our
side or gets a 5xx / 408 / 429 is retried for at least 6 hours; any other 3xx
or 4xx is your endpoint's answer and is not retried (`last\_error` says why).
Webhooks need a plan with CRM push (Standard and up): otherwise `403`.

#### Request Body

Request body required

#### Responses

* ```
  201
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/webhooks

List webhooks

The webhooks of one project, oldest first, as \*\*Settings → Integrations\*\* shows them.

#### Parameters

* ```
  project_id
  ```

  (query, required): The project.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/webhooks/{webhook\_id}

Get a webhook

One webhook with its signing secret.

#### Parameters

* ```
  webhook_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such webhook in your organization.

### ``` DELETE ``` /public/api/v1/autogtm/webhooks/{webhook\_id}

Delete a webhook

Stop sending events to this URL and drop its secret. Zapier calls this when a zap is turned off.

#### Parameters

* ```
  webhook_id
  ```

  (path, required)

#### Responses

* ```
  204
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such webhook in your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/domain-suggestions

Suggest domains to order

Free `.com` names for the project's brand, ready to order, and what to order:
- `domains` — each was free at the registry just now and is in nobody's order.
The brand is the project's website; pass `brand` to build names from another
one, and the names you already have in `exclude` to get the next ones.
- `package` — one domain + 5 mailboxes: price a month and
emails a day at full speed.
- `plan` — how many domains the project's daily budget needs, how many its
orders already hold, and `domains\_to\_buy`.
Registry lookups are limited per organization per hour (`429` `domain\_lookup\_limit`,
with `Retry-After`).
`order\_url` opens the app's order form with the free names on it (up to
20; `null` with fewer than 2 free). Give it to a
person: they add the senders and the domains' legal owner, confirm the mailbox
addresses and pay the first month by card. Our team then buys the domains and
sets up the mailboxes; they warm up for 7 days, then send this
project's campaigns first.

#### Parameters

* ```
  project_id
  ```

  (path, required)
* ```
  brand
  ```

  (query, optional): Website or name to build names from; the project's website by default.
* ```
  count
  ```

  (query, optional): How many free names to return.
* ```
  exclude
  ```

  (query, optional): Comma-separated names to skip.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found, or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/domain-availability

Check domains

Check your own picks, comma-separated: each is `free`, `taken` (registered, or
in someone's order), `unknown` (the registry didn't answer, retry) or
`invalid` (not a second-level `.com` we can buy).
`order\_url` opens the app's order form with the free names on it (up to
20; `null` with fewer than 2 free). Give it to a
person: they add the senders and the domains' legal owner, confirm the mailbox
addresses and pay the first month by card. Our team then buys the domains and
sets up the mailboxes; they warm up for 7 days, then send this
project's campaigns first.

#### Parameters

* ```
  project_id
  ```

  (path, required)
* ```
  domains
  ```

  (query, required): Up to 20 comma-separated names.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found, or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/mailboxes

List the project's mailboxes

Which mailboxes and name the project's emails go out from — the app's \*\*Own domains and mailboxes\*\* page.
- `sender\_name` — the project's sender name; empty = Automatic (each mailbox sends under its own name).
- `data` — the mailboxes: `own` ones on domains ordered for this project, with the name each sends under and
its status (warming, sending, …), then the `shared` ones that sent the most for the project in the last
`shared.days` days. A shared mailbox is picked per lead at send time: the project has none of its own, so the
list shows only the ones that sent lately.
- `shared` — how many shared mailboxes and domains sent for the project in that window, and how many emails.
Own mailboxes send first; the shared ones send the rest. Free.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Unknown `project\_id` (or not your project).

### ``` GET ``` /public/api/v1/autogtm/projects/{project\_id}/autopilot

Get autopilot settings

Read the project's autopilot and auto-reply settings.
- `autopilot\_enabled` — the Explee autopilot agent. While ON it manages
campaigns and the per-campaign budget split (per-campaign budget edits return
409); turn it OFF to control budgets yourself.
- `auto\_reply\_enabled` / `auto\_reply\_delay\_minutes` — AI auto-reply behaviour.
- `reply\_cc\_emails` — project defaults added to CC on every manual or automatic reply.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` PATCH ``` /public/api/v1/autogtm/projects/{project\_id}/autopilot

Set autopilot settings

Update the project's autopilot / auto-reply settings. Send only the fields you
want to change — at least one is required.
Turning `autopilot\_enabled` \*\*off\*\* hands per-campaign budgets back to you
(`PATCH …/campaigns/{id}/budget` stops returning 409); turning it \*\*on\*\* makes
them agent-managed again.

#### Parameters

* ```
  project_id
  ```

  (path, required)

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : No fields to update.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Project not found or not owned by your organization.

### ``` GET ``` /public/api/v1/autogtm/billing

Outreach balance

Your outreach balance and today's spend — what the Billing tab of the app shows.
Free, read-only.
Check `send\_status` before you start or scale campaigns: anything but `ok` means
emails stop until a person tops up or adds a card on the billing page
(https://explee.com/app-auto-gtm/billing).
`daily\_budget\_usd` is a ceiling, not a promise to spend: spend stays lower on
days when fewer leads are ready.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/autogtm/billing/usage

Outreach spend by day

Outreach spend by UTC day for the last `days` days (today included) — the Usage
panel of the app's Billing tab. Free, read-only.
Spend is emails sent × your email price (paid LinkedIn touches count as emails).
Replies are free. The window total is also split by what paid for it: trial
credits, the plan's included emails, or money.

#### Parameters

* ```
  days
  ```

  (query, optional): Window length in UTC days, today included: 1-90.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Up to 250 reads per minute per API key per heavy endpoint, and 4 concurrent heavy reads across all keys of one organization. Attempts count toward the minute limit before admission. The per-key limit of 10000/hour also applies. Minute-limit refusals include Retry-After in seconds.
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/autogtm/billing/activity

Credits activity

Where your balance came from: top-ups, plan emails, trial and referral credits — the last 50 deposits, newest first, as the Credits activity list of the app shows them. Free, read-only.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/autogtm/billing/estimate

Estimate a daily budget

What a daily outreach budget buys — the forecast the app shows next to its
budget slider: emails a day at your organization's email price, and bands of
positive replies and meetings a month. For your own budget step in an
onboarding wizard. Free, read-only, changes nothing.
The bands are forecasts from the reply and meeting rates Explee sees across
campaigns; the real numbers depend on the offer, the audience and the copy.
`daily\_min\_usd` is the lowest budget a project takes; set the budget with
`PATCH /public/api/v1/autogtm/projects/{project\_id}/budget`.

#### Parameters

* ```
  daily_budget_usd
  ```

  (query, required): The daily budget to estimate (USD/day), up to 1000.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/me

Get API key owner

Who this API key is: the organization it belongs to, its plan, the credit
balance, what the key may reach (`key`), the rate limits and where the docs
are. A good first call to check a key works. Free.
## Response
```json
{
"organization": {"id": "4ca77b5d-…", "name": "Acme"},
"plan": "pro",
"balance": {"remain": 4200},
"key": {"project\_ids": null, "read\_only": false},
"rate\_limits": {
"requests\_per\_hour": 10000, "max\_concurrent\_requests": 150, "heavy\_read\_max\_concurrent\_requests": 4,
"free\_zone": {"per\_day": 750, "per\_minute": 25}, "timeout\_seconds": 90
},
"docs": {"reference": "https://api.explee.com/public/api/docs", "openapi": "…/openapi.json", "llms\_txt": "…/llms.txt"}
}
```

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/feedback

Send feedback

Send us freeform feedback about the API: request a feature, report a problem,
tell us data is missing or wrong — anything, in your own words.
The message lands directly with the Explee team. We read everything, though we
don't guarantee an individual reply. No credits are charged.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/api-keys

Create a project key

Issue a key limited to some projects of your organization — for example, one key per
client when each client is a project. The new key reaches only `project\_ids`: another
project answers it `403 project\_out\_of\_scope`, and organization-level endpoints (billing,
suppress lists, dedup, the Data API, creating projects, these key endpoints) answer
`403 project\_scoped\_key`. With `read\_only`, every write answers `403 read\_only\_key`.
The secret is in `key`, in this response only: store it. The key also shows on the
\*\*API keys\*\* page of the app. Up to 100 keys an hour per organization.
Call it with an organization-wide key with write access. A key limited to projects
answers `403 project\_scoped\_key`, a read-only key `403 read\_only\_key`.

#### Request Body

Request body required

#### Responses

* ```
  201
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : A project in `project\_ids` is not in your organization.

### ``` GET ``` /public/api/v1/api-keys

List API keys

The live keys of your organization, newest first: organization-wide ones
(`project\_ids: null`) and project keys. Secrets are not returned, only `key\_last4`.
Call it with an organization-wide key with write access. A key limited to projects
answers `403 project\_scoped\_key`, a read-only key `403 read\_only\_key`.

#### Parameters

* ```
  cursor
  ```

  (query, optional): The `next\_cursor` of your previous response.
* ```
  limit
  ```

  (query, optional): Page size.

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` DELETE ``` /public/api/v1/api-keys/{key\_id}

Revoke a project key

Revoke a project key: it stops working at once. Organization-wide keys can't be revoked
over the API (`403 org\_key\_not\_revocable`) — do that on the \*\*API keys\*\* page of the app.
Call it with an organization-wide key with write access. A key limited to projects
answers `403 project\_scoped\_key`, a read-only key `403 read\_only\_key`.

#### Parameters

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : No such live key in your organization.

### ``` GET ``` /public/api/v1/dedup/people

People Lists

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/dedup/people

Create People List

Create an immutable list of people you already own. Pass the person objects returned by people search or
find-and-enrich in `people`; they are matched by LinkedIn URL, normalized email, or first name + last name +
company domain. Existing integrations can keep using the legacy `linkedin\_urls` field.
Pass the returned id in `exclude\_lists` on people search — matched people are not returned and not charged.
Lists can't be modified: to grow your ledger, create a new list per batch and pass all ids;
consolidate periodically. URLs are normalized on write; unparseable values are skipped and reported.
\*\*Limits:\*\* 100,000 values per list; per search request: 100 lists, 500,000 values combined.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/dedup/people/{list\_id}

Get People List

Returns the list metadata and all stored values.

#### Parameters

* ```
  list_id
  ```

  (path, required): Dedup list id (returned on creation).

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Dedup list not found.

### ``` DELETE ``` /public/api/v1/dedup/people/{list\_id}

Delete People List

Removes the whole list. Excluded people will appear (and be charged) in search results again.

#### Parameters

* ```
  list_id
  ```

  (path, required): Dedup list id (returned on creation).

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Dedup list not found.

### ``` GET ``` /public/api/v1/dedup/companies

Companies Lists

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` POST ``` /public/api/v1/dedup/companies

Create Companies List

Create an immutable list of companies you already own (`domain` values from search results).
Pass the returned id in `exclude\_lists` on companies search — matched companies are not returned and not charged.
The same id works on people search, people-by-domains and find-and-enrich: everyone at a listed company is skipped
(exact domain match, subdomains are separate companies). People and companies lists can be mixed in one request.
Lists can't be modified: to grow your ledger, create a new list per batch and pass all ids;
consolidate periodically. Domains are normalized on write; unparseable values are skipped and reported.
\*\*Limits:\*\* 100,000 values per list; per search request: 100 lists, 500,000 values combined.

#### Request Body

Request body required

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.

### ``` GET ``` /public/api/v1/dedup/companies/{list\_id}

Get Companies List

Returns the list metadata and all stored values.

#### Parameters

* ```
  list_id
  ```

  (path, required): Dedup list id (returned on creation).

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Dedup list not found.

### ``` DELETE ``` /public/api/v1/dedup/companies/{list\_id}

Delete Companies List

Removes the whole list. Excluded companies will appear (and be charged) in search results again.

#### Parameters

* ```
  list_id
  ```

  (path, required): Dedup list id (returned on creation).

#### Responses

* ```
  200
  ```

  : Successful Response
* ```
  401
  ```

  : Invalid or missing API key. Include `X-API-Key` header.
* ```
  402
  ```

  : Insufficient credit balance. Every request needs a positive balance, including requests that fall entirely inside the free results zone. Top up your account.
* ```
  422
  ```

  : Validation error. Check request body and parameters.
* ```
  429
  ```

  : Rate limit exceeded (10000/hour), concurrent limit reached (150 per organization), or free preview quota exceeded (search requests entirely within the free results zone; the quota depends on your plan).
* ```
  500
  ```

  : Internal server error. Contact support if persists.
* ```
  504
  ```

  : Request timeout. Please try again later.
* ```
  404
  ```

  : Dedup list not found.
