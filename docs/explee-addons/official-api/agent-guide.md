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
